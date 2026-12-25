import json
import math

from fastapi import HTTPException
from .models import CENTRES, DESSERT_TERMS, Dish, Filters, Menu, Results


def travel_minutes(profile, restaurant):
    lat, lng = CENTRES[profile["city"]]
    if profile["lat"] is not None:
        lat, lng = profile["lat"], profile["lng"]
    a, b = math.radians(lat), math.radians(restaurant["lat"])
    delta = math.radians(restaurant["lng"] - lng)
    h = math.sin((a - b) / 2)**2 + math.cos(a) * math.cos(b) * math.sin(delta / 2)**2
    km = 2 * 6371 * math.asin(math.sqrt(min(h, 1)))
    return math.ceil(km * 60 / 20)


def matches(diet, item):
    kind = item.veg_type
    if diet == "jain":
        return kind == "veg" and item.jain_friendly
    if diet == "eggetarian":
        return kind in ("veg", "egg")
    if diet == "veg":
        return kind == "veg"
    return diet == "nonveg" and kind in ("veg", "egg", "nonveg")


def conflict(profile, item):
    if set(profile["allergens"]).intersection(item.allergens):
        return "ALLERGEN_CONFLICT"
    if not matches(profile["diet"], item):
        return "DIET_CONFLICT"
    return None


def order_conflict(rules, item):
    if set(rules.allergens).intersection(item.allergens):
        return "ALLERGEN_CONFLICT"
    if rules.diet and not matches(rules.diet, item):
        return "DIET_CONFLICT"
    if rules.max_eta and item.eta_minutes > rules.max_eta:
        return "ETA_CONFLICT"
    return None


def budget(user):
    saved = user["profile"]["budget"]
    return min(saved, user["rules"].budget or saved)


def restaurant(db, profile, rid):
    row = db.one("SELECT * FROM restaurants WHERE id=? AND city=?", rid, profile["city"])
    if not row:
        raise HTTPException(404, "Restaurant unavailable in your city")
    if not row["is_open"]:
        raise HTTPException(409, "RESTAURANT_CLOSED")
    return row


def dish(row, travel):
    values = dict(row)
    values["allergens"] = json.loads(values["allergens"])
    return Dish(**values, eta_minutes=values["prep_minutes"] + travel)


def get_menu(db, user, rid):
    profile = user["profile"]
    r = restaurant(db, profile, rid)
    travel = travel_minutes(profile, r)
    rows = db.execute("SELECT * FROM dishes WHERE restaurant_id=? ORDER BY id", rid)
    items = (dish(d, travel) for d in rows)
    return Menu(**r, dishes=[d for d in items if not conflict(profile, d)
                             and not order_conflict(user["rules"], d)])


def search(db, user, f: Filters):
    profile = user["profile"]
    # A category search must not return savoury food from a shop named "Sweet ...".
    if f.query.casefold() in DESSERT_TERMS:
        if f.cuisine and f.cuisine.casefold() != "desserts":
            return Results(restaurants=[])
        f = f.model_copy(update={"cuisine": "Desserts", "query": ""})
    results = []
    rows = db.execute("""SELECT * FROM restaurants WHERE city=? AND is_open=1
                       AND rating>=? ORDER BY rating DESC,id""", profile["city"], f.min_rating)
    for row in rows:
        if f.cuisine and f.cuisine.casefold() != row["cuisine"].casefold():
            continue
        if f.restaurant_name and f.restaurant_name.casefold() != row["name"].casefold():
            continue
        menu = get_menu(db, user, row["id"])
        options = []
        for d in menu.dishes:
            fields = [menu.name.casefold(), menu.cuisine.casefold(), d.name.casefold()]
            if not any(all(term in field for term in f.query.casefold().split()) for field in fields):
                continue
            if not all(term in d.name.casefold() for term in f.dish_query.casefold().split()):
                continue
            if f.diet and not matches(f.diet, d):
                continue
            if d.price > min(budget(user), f.max_price or budget(user)):
                continue
            if not f.min_spice <= d.spice_level <= f.max_spice:
                continue
            if f.max_eta and d.eta_minutes > f.max_eta:
                continue
            options.append(d)
        if options:
            menu.dishes = sorted(options, key=lambda d: (-d.rating, d.eta_minutes, d.price))[:3]
            results.append(menu)
    if not results and f.cuisine:
        # Check coverage separately from diet, price, ETA and restaurant filters.
        # Only city names are shared, never another city's orderable menu.
        cities = [r["city"] for r in db.execute(
            "SELECT DISTINCT city FROM restaurants WHERE is_open=1 AND LOWER(cuisine)=? ORDER BY city",
            f.cuisine.casefold())]
        if cities and profile["city"] not in cities:
            return Results(restaurants=[], unavailable_in=profile["city"], cuisine_cities=cities)
    return Results(restaurants=results)
