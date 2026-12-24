import hashlib
import json
import secrets
import time
from uuid import uuid4

from fastapi import HTTPException
from .db import transaction
from .models import CartRules, Profile


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(password.get_secret_value().encode(), salt=bytes.fromhex(salt),
                         n=2**15, r=8, p=3, maxmem=64 * 1024**2)
    return salt + ":" + key.hex()


def new_session(db, uid):
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO sessions VALUES (?,?,?)", digest(token), uid, int(time.time()) + 86400)
    return {"token": token}


def register(profile: Profile, credentials=None):
    uid = uuid4().hex
    email = credentials.email.casefold() if credentials else None
    hashed = password_hash(credentials.password) if credentials else None
    with transaction(True) as db:
        row = db.execute("""INSERT INTO users(id,email,password_hash,profile) VALUES (?,?,?,?)
                            ON CONFLICT(email) DO NOTHING""",
                         uid, email, hashed, profile.model_dump_json())
        if not row.rowcount:
            raise HTTPException(409, "Account already exists")
        return new_session(db, uid)


def login(credentials):
    with transaction() as db:
        user = db.one("SELECT * FROM users WHERE email=?", credentials.email.casefold())
    saved = user["password_hash"] if user else "00" * 16 + ":" + "00" * 64
    candidate = password_hash(credentials.password, saved.split(":")[0])
    if not secrets.compare_digest(saved, candidate) or not user:
        raise HTTPException(401, "Invalid credentials")
    with transaction(True) as db:
        return new_session(db, user["id"])


def identity(db, header, lock=False):
    scheme, _, token = (header or "").partition(" ")
    if scheme.lower() != "bearer" or not token or len(token) > 128:
        raise HTTPException(401, "Bearer token required")
    query = """SELECT u.id, u.email, u.profile, u.revision FROM users u
               JOIN sessions s ON u.id=s.user_id WHERE s.digest=? AND s.expires>?"""
    if db.postgres and lock:
        query += " FOR UPDATE OF u"
    user = db.one(query, digest(token), int(time.time()))
    if not user:
        raise HTTPException(401, "Invalid or expired token")
    user["profile"] = json.loads(user["profile"])
    row = db.one("SELECT rules FROM cart_rules WHERE user_id=?", user["id"])
    user["rules"] = CartRules.model_validate_json(row["rules"]) if row else CartRules()
    return user


def update_profile(db, user, profile):
    db.execute("UPDATE users SET profile=?,revision=revision+1 WHERE id=?",
               profile.model_dump_json(), user["id"])
    db.execute("DELETE FROM previews WHERE user_id=?", user["id"])
    db.execute("DELETE FROM cart_rules WHERE user_id=?", user["id"])
    # A changed allergy, diet or city must never leave unsafe lines in a cart.
    db.execute("DELETE FROM cart_items WHERE user_id=?", user["id"])
    return profile
