"""Stars from guests of the public demo, for a showcase deck or a deck they built from the sample collection.

One row a rating in data/public-ratings.jsonl: {ts, source, slug, score}. No text, and nothing about who gave it. They are
kept apart from data/ratings.jsonl on purpose: nothing here is ever read by ratings.py, a plan or a lesson. The site limits
how many an address may leave (src/lib/ratelimit.ts), and offsite.py sends them along, at most one comment an hour.
"""
from __future__ import annotations

import fcntl
import json
import time

import offsite
from common import DATA

LOG = DATA / "public-ratings.jsonl"
MAX_ROWS = 20_000


def rate_public(source: str, slug: str, score) -> dict:
    if isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 5:
        raise ValueError("Ratings run from 1 to 5.")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        text = f.read()
        if text.count("\n") >= MAX_ROWS:
            raise ValueError("Ratings are closed for now.")
        start = "\n" if text and not text.endswith("\n") else ""  # a line cut off by a crash
        f.write(start + json.dumps({"ts": time.time(), "source": source, "slug": slug, "score": score}) + "\n")
    offsite.nudge()
    return {"ok": True}
