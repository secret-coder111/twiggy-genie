"""Shared by REST and MCP. Every mutation runs under a user lock in one transaction."""
import json
import secrets
import time
from uuid import uuid4

from fastapi import HTTPException
from .auth import digest
from .catalogue import conflict, dish, restaurant, travel_minutes
from .models import Cart, Challenge, Line, Order, Preview

STAGES = [(90, "DELIVERED"), (50, "OUT_FOR_DELIVERY"), (25, "PREPARING"),
          (10, "ACCEPTED"), (0, "PLACED")]


def cart(db, user):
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
    if total > profile["budget"]:
        raise HTTPException(409, {"code": "OVER_BUDGET", "total": total, "budget": profile["budget"]})
    return Cart(items=lines, restaurant=source and source["name"], total=total,
                eta_minutes=max((d.eta_minutes for d in lines), default=0),
                budget=profile["budget"], revision=user["revision"])


def edit(db, user, data):
    uid, did = user["id"], data.dish_id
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
    return cart(db, dict(user, revision=user["revision"] + 1))


def snapshot(db, user):
    state = cart(db, user)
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
    db.execute("UPDATE users SET revision=revision+1 WHERE id=?", uid)
    return Order(**data, order_id=oid, status="PLACED", placed_at=now)


def track(db, user, oid, cancel=False):
    row = db.one("SELECT * FROM orders WHERE user_id=? AND id=?", user["id"], oid)
    if not row:
        raise HTTPException(404, "Order not found")
    now = int(time.time())
    elapsed = max(0, now - row["placed"])
    status = next(stage for seconds, stage in STAGES if elapsed >= seconds)
    if row["cancelled"] is not None:
        status = "CANCELLED"
    elif cancel:
        if status not in ("PLACED", "ACCEPTED"):
            raise HTTPException(409, "Too late to cancel")
        db.execute("UPDATE orders SET cancelled=? WHERE id=? AND user_id=?", now, oid, user["id"])
        status = "CANCELLED"
    return Order(**json.loads(row["snapshot"]), order_id=oid, status=status, placed_at=row["placed"])
