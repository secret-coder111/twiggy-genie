"""Read-only checks for the v1 seed files, optional extracted copy and SQLite catalogue."""
import csv
import hashlib
import json
import os
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from backend.db import DATA, ROOT

EXTRACTED = ROOT / "twiggy_genie_v1"
# Fingerprints of the three JSON members from the SHA-256-verified seed archive.
DIGESTS = {
    "restaurants": "4b5456c2fc5d90e8f641a93bf0ed376503597e3eab25f3b7b5b1142235eaed08",
    "dishes": "c83e1dea36bc499cc46e5b01205694a7c3315d16720ab6caea08b3ed15b15c23",
    "intents": "9135aee90a94cc974c912253203610d96d07e3c94f9afa4b1b42bd012df0a2bc",
}


def read_v1(folder):
    files = {}
    for name, digest in DIGESTS.items():
        path = folder / f"{name}.json"
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"{path} differs from the competition v1 JSON")
        files[name] = raw
    return files


def verify_files():
    raw = read_v1(DATA)
    data = {key: json.loads(value) for key, value in raw.items()}
    if EXTRACTED.exists():
        if raw != read_v1(EXTRACTED):
            raise ValueError("Extracted JSON differs from the seed")
        for name in ("restaurants", "dishes"):
            with (EXTRACTED / f"{name}.csv").open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            expected = [{k: ";".join(v) if isinstance(v, list) else str(v)
                         for k, v in row.items()} for row in data[name]]
            if rows != expected:
                raise ValueError(f"{name}.csv differs from v1 JSON")
        print("twiggy_genie_v1 matches data/ byte for byte. Both CSVs match the JSON records.")
    else:
        print("Verified data/ against v1 hashes. Optional extracted folder absent.")
    counts = Counter(d["restaurant_id"] for d in data["dishes"])
    if counts != {r["id"]: 25 for r in data["restaurants"]}:
        raise ValueError("Expected 25 dishes per restaurant")
    return data


def verify_sqlite(path, data):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        for table in ("restaurants", "dishes"):
            rows = [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]
            expected = sorted(data[table], key=lambda row: row["id"])
            if len(rows) != len(expected):
                raise ValueError(f"Unexpected row count for {table}")
            for actual, source in zip(rows, expected):
                if table == "dishes":
                    actual["allergens"] = json.loads(actual["allergens"])
                # Free-form descriptions are intentionally discarded at ingestion.
                if actual != {k: v for k, v in source.items() if k != "description"}:
                    raise ValueError(f"SQLite catalogue mismatch at {source['id']}")
    print(f"{path.name} matches all retained fields and IDs.")


if __name__ == "__main__":
    records = verify_files()
    verify_sqlite(Path(os.getenv("TWIGGY_DB", ROOT / "twiggy.db")), records)
    print(f"{len(records['restaurants'])} restaurants, {len(records['dishes'])} dishes, "
          f"{len({r['city'] for r in records['restaurants']})} cities, {len(records['intents'])} intents.")
