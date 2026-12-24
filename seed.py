"""Verify the competition archive or extracted directory before importing JSON."""
import hashlib
import io
import sys
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

from backend.db import DATA, initialize
from verify_dataset import DIGESTS, EXTRACTED, read_v1

URL = "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip"
SHA256 = "c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f"


def seed(path=None):
    local = Path(path) if path else EXTRACTED
    if local.is_dir():
        files = read_v1(local)
    else:
        files = from_zip(path)
    DATA.mkdir(exist_ok=True)
    for name, raw in files.items():
        (DATA / f"{name}.json").write_bytes(raw)
    print(initialize())


def from_zip(path):
    if path:
        archive = Path(path).read_bytes()
    else:
        with urlopen(URL, timeout=30) as download:
            archive = download.read()
    if hashlib.sha256(archive).hexdigest() != SHA256:
        raise ValueError("Expected the original Twiggy Genie v1 competition archive")
    with ZipFile(io.BytesIO(archive)) as source:
        return {name: source.read(f"twiggy_genie_v1/{name}.json") for name in DIGESTS}


if __name__ == "__main__":
    seed(sys.argv[1] if len(sys.argv) > 1 else None)
