"""The only paths to order placement and cancellation are explicit user commands."""
import re

from pydantic import Field, ValidationError
from starlette.concurrency import run_in_threadpool

from ..models import Approval, Input
from . import choices, mealtime
from .mcp_client import Rejected, connect
from .planner import (NUMBER, Clarify, Plan, TemporarilyUnavailable, amount, constraints,
                      dessert_browse, generic_list, list_request, normalize, outage_search, plan_meal)
from .rules import BUDGET_CHANGE, discard_review, update_rules


class Message(Input):
    message: str = Field(min_length=1, max_length=600)
    review: Approval | None = None
    order_id: str | None = Field(None, pattern=r"^[0-9a-f]{32}$")
    choice_id: str | None = Field(None, pattern=r"^[0-9a-f]{32}$")


YES = {"yes", "yes please", "yes, please", "yes, place order", "confirm order", "haan", "हाँ", "हां"}
NO = {"no", "no thanks", "no, thanks", "don't order", "do not order", "nahi", "nahin", "नहीं", "नही"}
TRACK = {"track", "track order", "track my order", "where is my order", "order status"}
CANCEL = {"cancel order", "cancel my order"}
REVIEW = {"review", "review order", "preview", "preview order", "checkout", "place order", "place my order"}
REMOVE = {"remove it", "remove this", "remove that", "remove item", "remove"}
USUAL = {"my usual", "order my usual", "get my usual", "the usual", "order the usual",
         "order as usual", "as usual", "same as usual", "my usual order", "order my usual meal",
         "order my usual order", "repeat my usual order", "mera usual", "मेरा रेगुलर ऑर्डर"}
LATEST = {"order again", "reorder", "re-order", "repeat order", "repeat my order",
          "same as last time", "order the same again", "same order again",
          "mera pichla order repeat karo", "pichla order repeat karo", "last order repeat karo",
          "mera last order repeat karo", "मेरा पिछला ऑर्डर दोहराओ", "पिछला ऑर्डर दोहराओ"}
LAST_MEAL = re.compile(r"(?:(?:repeat|re-?order|order|get|bring back) |same as )"
                       r"(?:(?:my|the) )?(?:last|previous) (?:order|meal)(?: again)?")
QUESTION = "What dish or cuisine would you like?"


def repeat_kind(text):
    # Match the whole request. A qualifier such as "without dairy" must never
    # silently disappear when restoring a meal from history.
    command = text.removeprefix("please ").removesuffix(" please").rstrip(",")
    if command in USUAL:
        return "usual"
    if command == "repeat this order":
        return "specific"
    if command in LATEST or LAST_MEAL.fullmatch(command):
        return "latest"
    if re.search(r"\b(?:repeat|re-?order|(?:previous|last) (?:order|meal)|usual)\b", command):
        return "clarify"
    return None


def description(cart):
    return ", ".join(f"{d['quantity']} × {d['name']}" for d in cart["items"])


def reply(text, **fields):
    return {"reply": text, **fields}


def wording(text, english, hinglish, hindi):
    if re.search(r"[अ-ह]", text):
        return hindi
    if re.search(r"\b(bhai|chahiye|mujhe|khana|hai|teekha|tikha|dikhao|batao|nahi|andar|shakahari|moongfali|meetha|mitha|meethi|mithai)\b", text):
        return hinglish
    return english


async def preview(call, text):
    p = await call("preview_order")
    question = wording(text, "Should I place this order?", "Kya main ye order place kar doon?",
                       "क्या मैं यह ऑर्डर कर दूँ?")
    return reply(f"{cart_summary(p)}\n"
                 f"{p['address']} · {p['eta_minutes']} min. {question}",
                 review={"confirmation_id": p["confirmation_id"]})


async def order_command(call, msg, text):
    if text in YES:
        if not msg.review:
            return reply("I need to show you a current preview first. Say “review order” to see it.")
        data = msg.review.model_dump(exclude_none=True)
        order = await call("place_order", **data)
        if "extra_confirmation_id" in order:
            data["extra_confirmation_id"] = order["extra_confirmation_id"]
            return reply(f"₹{order['total']} is above ₹2,000. Nothing has been placed yet. "
                         "Please confirm a second time. Place this order?", review=data)
        return reply(f"Order placed for ₹{order['total']}. Your order is {order['order_id'][:8]}.", order=order)
    if not msg.order_id:
        return reply("I don't have an order to track in this chat yet.")
    tool = "track_order" if text in TRACK else "cancel_order"
    order = await call(tool, order_id=msg.order_id)
    status = order["status"].replace("_", " ").lower()
    return reply(f"Order {order['order_id'][:8]} · {status} · ₹{order['total']}.", order=order)


def one_line(cart, text):
    items = cart["items"]
    if not items:
        raise Clarify("Your cart is empty. Which dish should I use?")
    # Match only the source of a named swap, never words in the replacement.
    source = re.match(r"^(?:please )?(?:swap|replace) (.+?) (?:for|with) ", text)
    if source and source[1] not in {"it", "this", "that", "this dish", "that dish"}:
        words = set(re.findall(r"\w+", source[1])) - {"the", "my", "a"}
        matches = [d for d in items if words and words <= set(re.findall(r"\w+", d["name"].casefold()))]
        if len(matches) != 1:
            raise Clarify("Which dish in your cart should I swap? Please use its full name.")
        return matches[0]
    if len(items) == 1:
        return items[0]
    matches = [d for d in items if any(w in text.split() for w in d["name"].lower().split() if len(w) > 3)]
    if len(matches) != 1:
        raise Clarify("Which dish in your cart should I change?")
    return matches[0]


def over_budget(total, budget):
    return reply(f"That would cost ₹{total}, above your ₹{budget} limit. I kept the cart unchanged. "
                 "Would you like a cheaper option?")


def cart_summary(cart):
    return f"{description(cart)} · {cart['restaurant']} · ₹{cart['total']}"


async def choose(call, cart, plan, text, header, emit, period=None):
    requested = list_request(text)
    limit = 3
    if requested:
        limit, plan.quantity = requested
        plan.action = "search"
    previous = one_line(cart, text) if plan.action == "swap" else None
    quantity = previous["quantity"] if previous else plan.quantity
    available = cart["budget"] - cart["total"]
    if previous:
        available += previous["price"] * previous["quantity"]
    if plan.action == "search" and not period:
        available = cart["budget"]
    if available < quantity:
        return reply("There's too little budget left. Would you like to remove an item?")
    max_spice = plan.max_spice
    if previous and ("less spicy" in text or "less hot" in text or "milder" in text):
        max_spice = min(max_spice, previous["spice_level"] - 1)
        plan.min_spice = 0
        if max_spice < 0:
            return reply("That dish is already at the lowest spice level. Would you like a different dish?")
    result = await call("search_restaurants", dish_query=plan.query, restaurant_name=plan.restaurant,
                        cuisine=plan.cuisine,
                        max_price=available // quantity, min_rating=plan.min_rating,
                        min_spice=plan.min_spice, max_spice=max_spice)
    remaining = [d for d in cart["items"] if d != previous]
    options = [(r, d) for r in result["restaurants"] for d in r["dishes"]
               if (not previous or d["id"] != previous["id"])
               and (not remaining or (plan.action == "search" and not period)
                    or r["id"] == remaining[0]["restaurant_id"])]
    if not options:
        if plan.cuisine.casefold() == "desserts" and result.get("unavailable_in"):
            city = result["unavailable_in"]
            cities = ", ".join(result["cuisine_cities"])
            return reply(wording(text,
                f"No desserts are available in {city} in this demo, regardless of budget. "
                f"To see sweets, use Edit to choose a different test city ({cities}). "
                f"Would you like other options in {city}?",
                f"Demo mein {city} ke liye koi mithai ki dukaan available nahi hai. Budget badhane ki zaroorat nahi hai. "
                f"Meetha dekhne ke liye Edit se test city badal sakte hain ({cities}). "
                f"{city} mein kuch aur dikhaun?",
                f"इस डेमो में {city} के लिए मिठाई की कोई दुकान उपलब्ध नहीं है। बजट बढ़ाने की ज़रूरत नहीं है। "
                f"मिठाई देखने के लिए Edit से इनमें से कोई शहर चुनें ({cities})। "
                f"क्या {city} में कुछ और दिखाऊँ?"), reason="desserts_unavailable_in_city")
        return reply(wording(text,
            "I couldn't find a match within your limits. I haven't added anything. Would you like to try a different dish?",
            "Aapki sharton ke hisaab se koi dish nahi mili. Koi aur dish try karein?",
            "आपकी शर्तों के हिसाब से कोई डिश नहीं मिली। कुछ और ढूँढूँ?"))
    options.sort(key=lambda pair: (-pair[1]["rating"], pair[1]["eta_minutes"], pair[1]["price"]))
    if plan.action == "search":
        if period:
            options.sort(key=lambda pair: mealtime.priority(period, pair[1]))
        if period or plan.cuisine.casefold() == "desserts":
            # Don't fill a shortlist with different sizes of the same dish.
            distinct = {}
            for pair in options:
                distinct.setdefault(pair[1]["name"].split(" (")[0], pair)
            options = list(distinct.values())
        top = options[:limit]
        lines = []
        if period:
            label = "shortest ETA first" if period == "Late night" else "menu picks"
            lines.append(f"{period} · IST · {label}")
            emit({"type": "delta", "text": lines[0] + "\n"})
        for i, (r, d) in enumerate(top, 1):
            line = (f"{i}. {quantity} × {d['name']} · {r['name']} · ★ {d['rating']:g} · "
                    f"₹{d['price'] * quantity} · {d['eta_minutes']} min")
            lines.append(line)
            emit({"type": "delta", "text": line + "\n"})
        # Only the final result may enable selection, after the revision check.
        key = await run_in_threadpool(choices.remember, header, cart["revision"],
                                      [d["id"] for r, d in top], quantity)
        question = wording(text, "Which dish would you like to order?", "Kaunsi dish chahiye?",
                           "आप कौन सी डिश लेना चाहेंगे?")
        return reply("\n".join([*lines, question]), choice_id=key, choice_count=len(top))
    restaurant, dish = options[0]
    # Re-read the menu before committing the chosen catalogue ID.
    menu = await call("get_menu", restaurant_id=restaurant["id"])
    if not any(d == dish for d in menu["dishes"]):
        raise Clarify("That menu changed. Would you like me to search again?")
    await call("add_to_cart", dish_id=dish["id"], quantity=quantity, expected_revision=cart["revision"],
               replace_dish_id=previous["id"] if previous else None)
    return await preview(call, text)


async def turn(call, header, msg, emit):
    text = normalize(msg.message)
    if text in YES:
        return await order_command(call, msg, text)
    if msg.review:
        await run_in_threadpool(discard_review, header, msg.review.confirmation_id)
    if text in NO:
        return reply("I haven't placed an order. Your cart is still here.")
    if text in TRACK | CANCEL:
        return await order_command(call, msg, text)
    if re.search(r"\b(?:do not|don't|never|stop|cancel|ignore)\b", text):
        return reply("I didn't make a change. What would you like me to do?")

    cart = await call("view_cart")
    index = choices.ordinal(text)
    if index is not None:
        did, quantity = await run_in_threadpool(choices.resolve, header, msg.choice_id, cart["revision"], index)
        await call("add_to_cart", dish_id=did, quantity=quantity, expected_revision=cart["revision"])
        return await preview(call, text)
    repeat = repeat_kind(text)
    if repeat == "clarify":
        return reply("I left your cart unchanged. For a modified repeat, what dish and limits should I use?")
    if repeat:
        if repeat == "specific" and not msg.order_id:
            return reply("Which delivered order should I repeat? Select “Order again” in My orders.")
        # The browser also sends the last tracked ID for unrelated commands.
        # Only an explicit selection may target that ID.
        target = {"order_id": msg.order_id} if repeat == "specific" else {"selection": repeat}
        await call("repeat_order", **target, expected_revision=cart["revision"])
        return await preview(call, text)
    qty = re.fullmatch(rf"(?:make (?:it|that)|set quantity to|change (?:it|quantity) to) ({NUMBER})(?: please)?", text)
    change_budget = BUDGET_CHANGE.fullmatch(text)
    if text in REVIEW:
        return await preview(call, text)
    if text in {"cart", "show cart", "view cart", "show my cart"}:
        return reply(f"{description(cart)} · ₹{cart['total']}" if cart["items"] else "Your cart is empty.")
    if qty or text in REMOVE:
        item = one_line(cart, text)
        n = amount(qty[1]) if qty else 0
        total = cart["total"] + (n - item["quantity"]) * item["price"]
        if n and total > cart["budget"]:
            return over_budget(total, cart["budget"])
        updated = await call("add_to_cart", dish_id=item["id"], mode="set" if n else "remove",
                             quantity=n or 1, expected_revision=cart["revision"])
        if not updated["items"]:
            return reply("Removed. Your cart is empty.")
        return await preview(call, text)

    # Persist clear restrictions even when Gemini cannot answer this turn.
    explicit = constraints(text)
    if any(v is not None and v != [] for v in explicit.values()) and await run_in_threadpool(
            update_rules, header, cart["revision"], text, explicit):
        cart = await call("view_cart")
    if change_budget:
        return reply(f"Your limit for this order is ₹{cart['budget']}. What would you like to change?")
    source = None
    period = None
    if text in mealtime.REQUESTS:
        period = mealtime.current_period()
        plan = Plan(action="search")
        source = "mealtime"
    elif re.fullmatch(r"(?:please )?(?:swap|replace) (?:(?:[\w-]+ ){1,6})?(?:for|with) "
                      r"(?:something )?(?:less spicy|less hot|milder)(?: please)?", text):
        # The named item is the source, not a filter on the replacement.
        plan = Plan(action="swap")
        source = "catalogue"
    elif dessert_browse(text):
        plan = Plan(action="search", cuisine="Desserts")
        source = "catalogue"
    elif generic_list(text):
        # Ranking is deterministic and only needs the current user's MCP catalogue.
        plan = Plan(action="search")
        source = "catalogue"
    else:
        try:
            plan = await plan_meal(text, cart)
        except TemporarilyUnavailable:
            plan = outage_search(text)
            if plan is None:
                raise
            source = "catalogue_fallback"
    if await run_in_threadpool(update_rules, header, cart["revision"], text, explicit, plan):
        cart = await call("view_cart")
    if cart["issue"] and plan.action != "swap":
        return reply("An item in your cart conflicts with your new limits. Please remove or swap it before checkout.")
    if plan.action == "clarify":
        return reply(wording(text, QUESTION, "Aap kya khana chahenge?", "आप क्या खाना चाहेंगे?"))
    result = await choose(call, cart, plan, text, header, emit, period)
    if source:
        result["source"] = source
    return result


ERRORS = {
    "CART_NOT_EMPTY": "Your cart already has items. Please empty it before repeating a meal.",
    "NO_LOCAL_DELIVERY": "I couldn't find a recent delivered meal in your current city. "
                         "Check My orders for the city or ask for a new meal here.",
    "NO_DELIVERED_MEAL": "I couldn't find a delivered meal to repeat. What would you like to try?",
    "RESTAURANT_CLOSED": "That restaurant is closed. Your cart is unchanged.",
    "unavailable in your city": "That restaurant doesn't serve your current city. Your cart is unchanged.",
    "INVALID_OR_EXPIRED_CONFIRMATION": "That preview expired or changed. Say “review order” for a fresh preview.",
    "EXTRA_CONFIRMATION_REQUIRED": "I need a fresh review for this high-value order. Say “review order”.",
    "EMPTY_CART": "Your cart is empty. Which dish would you like?",
    "Too late to cancel": "Preparation has already started, so I can't cancel that order.",
    "Order not found": "I couldn't find that order on your account.",
    "OVER_BUDGET": "That exceeds your current budget. Would you like a cheaper option?",
    "CART_CHANGED": "Your cart has changed. Please review it again.",
    "ONE_RESTAURANT_PER_CART": "That dish is from another restaurant. Your cart is unchanged.",
    "CONFLICT": "This cart conflicts with your preferences. Please remove or swap the conflicting item.",
}


async def run_turn(app, header, msg, emit):
    async with connect(app, header, emit) as invoke:
        async def call(name, **kwargs):
            data = await invoke(name, **kwargs)
            # Report the actual cart while the server prepares the checkout preview.
            if name in ("add_to_cart", "repeat_order") and data["items"]:
                emit({"type": "delta", "text": cart_summary(data)})
            return data

        try:
            return await turn(call, header, msg, emit)
        except Clarify as error:
            return reply(str(error))
        except ValidationError:
            return reply("Could you clarify the quantity, budget or delivery time?")
        except Rejected as error:
            text = normalize(msg.message)
            if repeat_kind(text) and "CONFLICT" in str(error):
                return reply("That meal doesn't match your current preferences. I left your cart unchanged.")
            return reply(next((v for k, v in ERRORS.items() if k in str(error)),
                              "I couldn't complete this request. Please check your cart and order status."))
