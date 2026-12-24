"""One short-lived recommendation list per session. No transcript or model output is stored."""
import json
import re
import time
from uuid import uuid4

from ..auth import digest, identity
from ..db import transaction
from .planner import Clarify


def ordinal(text):
    match = re.fullmatch(r"(?:(?:add|order|choose|select) )?(?:the )?(?:option )?"
                         r"(1|2|3|first|second|third|pehla|dusra|teesra)(?: one| wala)?", text)
    if match:
        return ("1", "2", "3", "first", "second", "third", "pehla", "dusra", "teesra").index(match[1]) % 3
    return None


def remember(header, revision, dish_ids, quantity):
    key = uuid4().hex
    with transaction(write=True) as db:
        user = identity(db, header, lock=True)
        if user["revision"] != revision:
            raise Clarify("Your cart changed. Could you search again?")
        session = digest(header.split(" ", 1)[1])
        db.execute("DELETE FROM chat_choices WHERE session_digest=?", session)
        db.execute("INSERT INTO chat_choices VALUES(?,?,?,?,?,?)", session, key, revision,
                   int(time.time()) + 300, json.dumps(dish_ids), quantity)
    return key


def resolve(header, key, revision, index):
    with transaction() as db:
        row = db.one("""SELECT dish_ids, quantity FROM chat_choices
                        WHERE session_digest=? AND list_id=? AND revision=? AND expires>?""",
                     digest(header.split(" ", 1)[1]), key, revision, int(time.time()))
    if not row or index >= len(ids := json.loads(row["dish_ids"])):
        raise Clarify("I need a current list of options. What would you like me to search for?")
    return ids[index], row["quantity"]
