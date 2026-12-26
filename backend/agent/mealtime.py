"""Rank eligible menu results for explicit requests for ideas right now."""
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
REQUESTS = {"what should i eat now", "what should i eat right now", "suggest a meal for now",
            "suggest something for now", "abhi kya khaun", "abhi kya khau", "अभी क्या खाऊं", "अभी क्या खाऊँ"}


def current_period():
    return period_at(datetime.now(IST).hour)


def period_at(hour):
    if 5 <= hour < 11:
        return "Breakfast"
    if 11 <= hour < 16:
        return "Lunch"
    if 16 <= hour < 19:
        return "Evening snack"
    if 19 <= hour < 23:
        return "Dinner"
    return "Late night"


FAVOURITES = {
    "Breakfast": ("idli", "dosa", "upma", "medu vada", "paratha"),
    "Lunch": ("thali", "rice", "biryani", "bowl", "khichdi", "chole"),
    "Evening snack": ("chaat", "puri", "vada pav", "dabeli", "roll", "pav bhaji"),
    "Dinner": ("paneer", "dal makhani", "thali", "biryani", "chicken", "curry", "khichdi"),
}


def priority(period, dish):
    # The caller already ranked by rating, ETA and price. Stable sorting preserves ties.
    if period == "Late night":
        return dish["eta_minutes"]
    return 0 if any(word in dish["name"].casefold() for word in FAVOURITES[period]) else 1
