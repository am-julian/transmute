#!/usr/bin/env python3
"""Checks that a real card list can't end up in git: the collection starts as a copy of the sample, one that's already
there is never overwritten, and git ignores it. No card data needed.
Usage: python3 pipeline/collection_check.py"""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = "data/collections/demo.csv"
fails = []


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


with tempfile.TemporaryDirectory() as tmp:
    data = Path(tmp)
    (data / "collections").mkdir()
    (data / "collections/demo.csv").write_text("Name\nSol Ring\n")
    cardbase.DATA, cardbase.COLLECTION, cardbase.COLLECTION_ID = data, data / "collection.csv", None
    check("the first run copies the sample", cardbase.seed_collection(), True)
    check("the copy is the sample", cardbase.COLLECTION.read_text(), "Name\nSol Ring\n")
    cardbase.COLLECTION.write_text("Name\nMy own card\n")
    check("a second run copies nothing", cardbase.seed_collection(), False)
    check("your own list stays as it is", cardbase.COLLECTION.read_text(), "Name\nMy own card\n")
    cardbase.COLLECTION, cardbase.COLLECTION_ID = data / "collections/r1.csv", "r1"
    check("another collection is never filled in", (cardbase.seed_collection(), cardbase.COLLECTION.exists()), (False, False))

check("the sample is in the repo", (ROOT / SAMPLE).exists(), True)
if (ROOT / ".git").exists():
    git = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True)  # noqa: E731
    for f in ("data/collection.csv", "data/collection.json", "data/collections/r1.csv", "data/collection--r1.json"):
        check(f"git ignores {f}", git("check-ignore", "-q", "--no-index", f).returncode, 0)
    tracked = [f for f in git("ls-files", "data").stdout.split() if f.startswith("data/collection")]
    check("the sample is the only collection in git", tracked, [SAMPLE])
else:
    print("collection_check: not a git checkout, so what git ignores wasn't checked")

if fails:
    print("collection_check FAILED:\n  " + "\n  ".join(fails))
    sys.exit(1)
print("collection_check: ok")
