"""Per-order preferences shared by the manual checkout, Genie and external MCP callers."""
import re

from ..auth import digest, identity
from ..db import transaction
from ..models import ALLERGENS, CartRules
from .planner import Clarify

BUDGET_CHANGE = re.compile(r"(?:increase |change |set |raise )?(?:my |the )?budget(?: to| is)?"
                           r"\s*(?:₹|rs\.?|inr)?\s*\d+(?:,\d{3})*(?: for this order)?")


def update_rules(header, revision, text, explicit, plan=None):
    with transaction(write=True) as db:
        user = identity(db, header, lock=True)
        if revision != user["revision"]:
            raise Clarify("Your cart changed. Could you review it and try that again?")
        old = user["rules"]
        diets = ["nonveg", "eggetarian", "veg", "jain"]
        choices = [d for d in (old.diet, explicit["diet"], plan and plan.diet) if d]
        excluded = set(old.allergens) | set(explicit["allergens"]) | set(plan.allergens if plan else [])
        if excluded - ALLERGENS:
            raise Clarify("I can't verify that allergen from the catalogue. Which other dish would you like?")
        # Only an explicit budget change can relax an earlier temporary cap.
        # No message or model output can raise the user's saved ceiling.
        raised = BUDGET_CHANGE.fullmatch(text)
        if raised and explicit["budget"] and explicit["budget"] > user["profile"]["budget"]:
            raise Clarify(f"Your saved budget is ₹{user['profile']['budget']}. Would you like a cheaper option?")

        def tightest(*values):
            return min((n for n in values if n is not None), default=None)

        rules = CartRules(diet=max(choices, key=diets.index) if choices else None,
                          allergens=sorted(excluded),
                          budget=tightest(None if raised else old.budget, explicit["budget"], plan and plan.budget),
                          max_eta=tightest(old.max_eta, explicit["max_eta"], plan and plan.max_eta))
        if rules != old:
            db.execute("""INSERT INTO cart_rules VALUES(?,?) ON CONFLICT(user_id)
                          DO UPDATE SET rules=excluded.rules""", user["id"], rules.model_dump_json())
            db.execute("UPDATE users SET revision=revision+1 WHERE id=?", user["id"])
            db.execute("DELETE FROM previews WHERE user_id=?", user["id"])
            return True
        return False


def discard_review(header, confirmation_id):
    with transaction(write=True) as db:
        user = identity(db, header, lock=True)
        db.execute("DELETE FROM previews WHERE user_id=? AND digest=?", user["id"], digest(confirmation_id))
