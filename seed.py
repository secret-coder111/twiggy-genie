"""Verify the competition archive, copy its three JSON files and seed the database."""
import hashlib
import io
import sys
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

from backend.db import DATA, initialize

URL = "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip"
SHA256 = "c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f"


def seed(path=None):
    if path:
        archive = Path(path).read_bytes()
    else:
        with urlopen(URL, timeout=30) as download:
            archive = download.read()
    if hashlib.sha256(archive).hexdigest() != SHA256:
        raise ValueError("Expected the original Twiggy Genie v1 competition archive")
    DATA.mkdir(exist_ok=True)
    with ZipFile(io.BytesIO(archive)) as source:
        for name in ("restaurants.json", "dishes.json", "intents.json"):
            (DATA / name).write_bytes(source.read("twiggy_genie_v1/" + name))
    print(initialize())


if __name__ == "__main__":
    seed(sys.argv[1] if len(sys.argv) > 1 else None)
