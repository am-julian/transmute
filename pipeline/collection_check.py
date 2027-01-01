#!/usr/bin/env python3
"""Checks that a real card list can't end up in git: the collection starts as a copy of the sample, one that's already
there is never overwritten, and git ignores it, half-saved copies of it, the decks built from it and
everything else you save. No card data needed.
Usage: python3 pipeline/collection_check.py"""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SHIPPED = {  # sha256, first 16; pipeline/demo_collection.py writes a new sample on purpose, then change it here
    "collections/demo.csv": "4247a3a5fca23998",
    "decks/anim-pakal-thousandth-moon.json": "59487c9a7188750f",
    "decks/anim-pakal-thousandth-moon.txt": "4c5fdea2e18bd249",
    "decks/the-scarab-god.json": "7a9e7d1712ed1709",
    "decks/the-scarab-god.txt": "e7bb3268db1bb6cc",
    "decks/zacama-primal-calamity.json": "a70b3877d3b0c1c2",
    "decks/zacama-primal-calamity.txt": "053dc8b6fc16c4ab",
}
PRIVATE = ["collection.csv", ".collection.csv.123.tmp", "collection.csv.restore-tmp", "collection.json", "collection--r1.json", "collections/r1.csv",
           "collections/.r1.csv.123.tmp", "collection-sources/r1/idle/a.txt", "demo_owned.csv", "decks/my-deck.json", "decks/my-deck.txt", "decks/r1/my-deck.json",
           "decks/history/my-deck.json", "decks/.my-deck.json.123.tmp", "bench/runs/a.json", "bench/latest.md", "plans/my-commander.json", "plans/old/a.json",
           "plans/a--imported.json", "lessons/goad.json", "evals/r1.json", "rounds/2026-12-31/owner.json", "human/a.txt", "ratings.jsonl", "feedback.jsonl", "waitlist.jsonl", "prefs.json", "unfinished.json",
           "sims/games.jsonl", "sims/notes/2027-01-01.md", "sims/lessons/first-groups/run.json",
           ".restore-undo/a.tar.gz", ".seed-backup/a", "anything-new.json"]
MARK = "# This is a private copy"  # a line in .gitignore. Such a copy may hold your own cards and the lab's games, so only the first checks count there
private = MARK in (ROOT / ".gitignore").read_text().splitlines()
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

# What git holds must be the samples as they shipped: with your own cards saved over one, this fails before you push.
for name, want in SHIPPED.items() if not private else ():
    f = ROOT / "data" / name
    check(f"data/{name} is as it shipped (to put it back: git checkout data/{name})", f.exists() and hashlib.sha256(f.read_bytes()).hexdigest()[:16], want)
if private:
    print("collection_check: a private copy, so what is in git wasn't checked")
elif (ROOT / ".git").exists():
    git = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True)  # noqa: E731
    for f in PRIVATE:
        check(f"git ignores data/{f}", git("check-ignore", "-q", "--no-index", f"data/{f}").returncode, 0)
    tracked = [f.removeprefix("data/") for f in git("ls-files", "data/collection*", "data/decks").stdout.split()]
    check("the samples are the only card lists and decks in git", sorted(tracked), sorted(SHIPPED))
    check("no simulated games in git", git("ls-files", "data/sims").stdout.split(), [])
    for f in git("ls-files", "data/plans").stdout.split():
        check(f"{f} holds none of your notes", json.loads((ROOT / f).read_text()).get("lessons") or [], [])
else:
    print("collection_check: not a git checkout, so what git ignores wasn't checked")

if fails:
    print("collection_check FAILED:\n  " + "\n  ".join(fails))
    sys.exit(1)
print("collection_check: ok")
