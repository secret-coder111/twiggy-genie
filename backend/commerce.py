"""Shared by REST and MCP. Every mutation runs under a user lock in one transaction."""
import json
import secrets
import time
from collections import Counter
from uuid import uuid4

from fastapi import HTTPException
from .auth import digest
from .catalogue import budget, conflict, dish, order_conflict, restaurant, travel_minutes
from .models import Cart, CartEdit, Challenge, Line, Order, Preview

STAGES = [(90, "DELIVERED"), (50, "OUT_FOR_DELIVERY"), (25, "PREPARING"),
          (10, "ACCEPTED"), (0, "PLACED")]


def cart(db, user, *, enforce=False):
    profile = user["profile"]
    lines = []
    source = None
    rows = db.execute("""SELECT d.*,c.quantity FROM cart_items c JOIN dishes d ON d.id=c.dish_id
                         WHERE user_id=? ORDER BY d.id""", user["id"])
    for row in rows:
        if not source:
            source = restaurant(db, profile, row["restaurant_id"])
        if source["id"] != row["restaurant_id"]:
            raise HTTPException(409, "ONE_RESTAURANT_PER_CART")
        item = dish(row, travel_minutes(profile, source))
        failure = conflict(profile, item)
        if failure:
            raise HTTPException(409, failure)
        lines.append(Line(**item.model_dump(), quantity=row["quantity"]))
    total = sum(d.price * d.quantity for d in lines)
    # A new request may exclude an existing line. Keep it visible for removal,
    # but block additions, previews and checkout until the conflict is resolved.
    limit = budget(user)
    issue = next((reason for d in lines if (reason := order_conflict(user["rules"], d))), None)
    if enforce and issue:
        raise HTTPException(409, issue)
    if total > limit:
        if enforce:
            raise HTTPException(409, {"code": "OVER_BUDGET", "total": total, "budget": limit})
        issue = issue or "OVER_BUDGET"
    return Cart(items=lines, restaurant=source and source["name"], total=total,
                eta_minutes=max((d.eta_minutes for d in lines), default=0),
                budget=limit, revision=user["revision"], rules=user["rules"], issue=issue)


def edit(db, user, data):
    uid, did = user["id"], data.dish_id
    if data.expected_revision is not None and data.expected_revision != user["revision"]:
        raise HTTPException(409, "CART_CHANGED")
    if data.replace_dish_id:
        if data.mode != "add" or data.replace_dish_id == did:
            raise HTTPException(409, "INVALID_SWAP")
        removed = db.execute("DELETE FROM cart_items WHERE user_id=? AND dish_id=?", uid, data.replace_dish_id)
        if not removed.rowcount:
            raise HTTPException(409, "CART_CHANGED")
    row = db.one("SELECT quantity FROM cart_items WHERE user_id=? AND dish_id=?", uid, did)
    if data.mode == "remove":
        if not row:
            raise HTTPException(404, "Dish not in cart")
        db.execute("DELETE FROM cart_items WHERE user_id=? AND dish_id=?", uid, did)
    else:
        raw = db.one("SELECT * FROM dishes WHERE id=?", did)
        if not raw:
            raise HTTPException(404, "Unknown dish")
        restaurant(db, user["profile"], raw["restaurant_id"])
        reason = conflict(user["profile"], dish(raw, 0))
        if reason:
            raise HTTPException(409, reason)
        qty = data.quantity + (row["quantity"] if row and data.mode == "add" else 0)
        if qty > 50:
            raise HTTPException(409, "Quantity exceeds 50")
        db.execute("""INSERT INTO cart_items VALUES(?,?,?) ON CONFLICT(user_id,dish_id)
                      DO UPDATE SET quantity=excluded.quantity""", uid, did, qty)
    db.execute("UPDATE users SET revision=revision+1 WHERE id=?", uid)
    db.execute("DELETE FROM previews WHERE user_id=?", uid)
    # A rejected total or restaurant mix rolls the entire transaction back.
    return cart(db, dict(user, revision=user["revision"] + 1), enforce=data.mode != "remove")


def snapshot(db, user):
    state = cart(db, user, enforce=True)
    if not state.items:
        raise HTTPException(409, "EMPTY_CART")
    p = user["profile"]
    return dict(state.model_dump(), address=p["address"] or p["city"] + " centre")


def preview(db, user):
    data = snapshot(db, user)
    key = secrets.token_urlsafe(32)
    expires = int(time.time()) + 300
    db.execute("DELETE FROM previews WHERE user_id=?", user["id"])
    db.execute("INSERT INTO previews VALUES(?,?,?,?,?,NULL)", digest(key), user["id"],
               user["revision"], json.dumps(data), expires)
    return Preview(**data, confirmation_id=key, expires_at=expires,
                   requires_extra_confirmation=data["total"] > 2000)


def place(db, user, approval):
    uid = user["id"]
    key = digest(approval.confirmation_id)
    row = db.one("SELECT * FROM previews WHERE digest=? AND user_id=?", key, uid)
    now = int(time.time())
    if not row or row["expires"] <= now or row["revision"] != user["revision"]:
        raise HTTPException(409, "INVALID_OR_EXPIRED_CONFIRMATION")
    data = snapshot(db, user)
    if data != json.loads(row["snapshot"]):
        raise HTTPException(409, "PREVIEW_CHANGED")
    if data["total"] > 2000:
        if not row["challenge"]:
            challenge = secrets.token_urlsafe(32)
            db.execute("UPDATE previews SET challenge=? WHERE digest=?", digest(challenge), key)
            return Challenge(extra_confirmation_id=challenge, total=data["total"],
                             message="Ask again for this total. No order has been placed.")
        if not secrets.compare_digest(row["challenge"], digest(approval.extra_confirmation_id or "")):
            raise HTTPException(409, "EXTRA_CONFIRMATION_REQUIRED")
    oid = uuid4().hex
    db.execute("INSERT INTO orders VALUES(?,?,?,?,NULL,?)", oid, uid, row["snapshot"], now, key)
    db.execute("DELETE FROM previews WHERE user_id=?", uid)
    db.execute("DELETE FROM cart_items WHERE user_id=?", uid)
    db.execute("DELETE FROM cart_rules WHERE user_id=?", uid)
    db.execute("UPDATE users SET revision=revision+1 WHERE id=?", uid)
    return Order(**data, order_id=oid, status="PLACED", placed_at=now)


def status_at(row, now):
    if row["cancelled"] is not None:
        return "CANCELLED"
    elapsed = max(0, now - row["placed"])
    return next(stage for seconds, stage in STAGES if elapsed >= seconds)


def recent(db, user):
    return db.execute("""SELECT id, snapshot, placed, cancelled FROM orders
                         WHERE user_id=? ORDER BY placed DESC, id DESC LIMIT 20""", user["id"])


def history(db, user):
    now = int(time.time())
    orders = []
    meals = {}
    rows = [(row, json.loads(row["snapshot"])) for row in recent(db, user)]
    # Existing snapshots store the restaurant ID on every line. Each cart belongs
    # to one restaurant. Never infer its service city from a free-text address.
    ids = {data["items"][0]["restaurant_id"] for _, data in rows}
    cities = {}
    if ids:
        placeholders = ",".join("?" for _ in ids)
        cities = {r["id"]: r["city"] for r in db.execute(
            f"SELECT id, city FROM restaurants WHERE id IN ({placeholders})", *ids)}
    for row, data in rows:
        city = cities.get(data["items"][0]["restaurant_id"])
        status = status_at(row, now)
        items = [{"name": line["name"], "quantity": line["quantity"]} for line in data["items"]]
        orders.append(dict(order_id=row["id"], placed_at=row["placed"], status=status,
                           city=city, restaurant=data["restaurant"], total=data["total"], items=items))
        if status == "DELIVERED" and city == user["profile"]["city"]:
            meals[row["id"]] = tuple(sorted((d["id"], d["quantity"]) for d in data["items"]))
    # The first occurrence wins ties, so equal counts favour the latest meal.
    counts = Counter(meals.values())
    usual = max(meals, key=lambda oid: counts[meals[oid]], default=None)
    return {"orders": orders, "usual_id": usual, "latest_delivered_id": next(iter(meals), None)}


def repeat_order(db, user, order_id, expected_revision, selection="usual"):
    """Copy only delivered dish IDs and quantities, atomically, at today's prices."""
    uid = user["id"]
    if expected_revision is not None and user["revision"] != expected_revision:
        raise HTTPException(409, "CART_CHANGED")
    if db.one("SELECT dish_id FROM cart_items WHERE user_id=? LIMIT 1", uid):
        raise HTTPException(409, "CART_NOT_EMPTY")
    if order_id is not None and selection != "usual":
        raise HTTPException(400, "Choose either a specific order or the latest delivery")
    if order_id is None:
        past = history(db, user)
        order_id = past["latest_delivered_id" if selection == "latest" else "usual_id"]
        if not order_id:
            if any(o["status"] == "DELIVERED" for o in past["orders"]):
                raise HTTPException(409, "NO_LOCAL_DELIVERY")
            raise HTTPException(404, "NO_DELIVERED_MEAL")
    row = db.one("SELECT snapshot,placed,cancelled FROM orders WHERE user_id=? AND id=?", uid, order_id)
    if not row or status_at(row, int(time.time())) != "DELIVERED":
        raise HTTPException(404, "NO_DELIVERED_MEAL")
    for line in json.loads(row["snapshot"])["items"]:
        # edit checks the current profile, city, restaurant, price and temporary rules.
        # A failure on any line rolls back the entire transaction, including revisions.
        state = edit(db, user, CartEdit(dish_id=line["id"], quantity=line["quantity"]))
        user = dict(user, revision=state.revision)
    return state


def track(db, user, oid, cancel=False):
    row = db.one("SELECT * FROM orders WHERE user_id=? AND id=?", user["id"], oid)
    if not row:
        raise HTTPException(404, "Order not found")
    now = int(time.time())
    status = status_at(row, now)
    if cancel and status != "CANCELLED":
        if status not in ("PLACED", "ACCEPTED"):
            raise HTTPException(409, "Too late to cancel")
        db.execute("UPDATE orders SET cancelled=? WHERE id=? AND user_id=?", now, oid, user["id"])
        status = "CANCELLED"
    return Order(**json.loads(row["snapshot"]), order_id=oid, status=status, placed_at=row["placed"])
