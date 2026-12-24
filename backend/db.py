import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


class Database:
    """One connection per transaction. All query parameters are bound separately."""
    def __init__(self, conn, postgres):
        self.conn = conn
        self.postgres = postgres

    def sql(self, query):
        return query.replace("?", "%s") if self.postgres else query

    def execute(self, query, *params):
        return self.conn.execute(self.sql(query), params)

    def one(self, query, *params):
        row = self.execute(query, *params).fetchone()
        return dict(row) if row else None

    def many(self, query, rows):
        self.conn.cursor().executemany(self.sql(query), rows)


@contextmanager
def transaction(write=False):
    url = os.getenv("DATABASE_URL")
    if url:
        import psycopg
        from psycopg.rows import dict_row
        conn = psycopg.connect(url, row_factory=dict_row)
    else:
        # FastAPI may run the dependency, handler and cleanup on different pool
        # threads. One transaction still owns this connection and uses it serially.
        conn = sqlite3.connect(os.getenv("TWIGGY_DB", ROOT / "twiggy.db"),
                               timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield Database(conn, bool(url))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize():
    with transaction(write=True) as db:
        for stmt in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if stmt.strip():
                db.execute(stmt)
        if not db.one("SELECT id FROM restaurants LIMIT 1"):
            if not (DATA / "restaurants.json").exists():
                raise RuntimeError("Run python seed.py first")
            restaurants = json.loads((DATA / "restaurants.json").read_bytes())
            dishes = json.loads((DATA / "dishes.json").read_bytes())
            # Discard free-form restaurant descriptions at ingestion.
            db.many("INSERT INTO restaurants VALUES (?,?,?,?,?,?,?,?,?,?)", [
                (r["id"], r["name"], r["city"], r["cuisine"], r["lat"], r["lng"],
                 r["rating"], int(r["is_open"]), r["open_hours"], r["price_band"])
                for r in restaurants
            ])
            db.many("INSERT INTO dishes VALUES (?,?,?,?,?,?,?,?,?,?)", [
                (d["id"], d["restaurant_id"], d["name"], d["veg_type"],
                 int(d["jain_friendly"]), d["spice_level"], json.dumps(d["allergens"]),
                 d["price"], d["prep_minutes"], d["rating"]) for d in dishes
            ])
        result = counts(db)
        if result != {"restaurants": 120, "dishes": 3000, "cities": 6}:
            raise RuntimeError("Catalogue incomplete")
        return result


def counts(db):
    return db.one("""SELECT COUNT(*) AS restaurants, COUNT(DISTINCT city) AS cities,
                     (SELECT COUNT(*) FROM dishes) AS dishes FROM restaurants""")
