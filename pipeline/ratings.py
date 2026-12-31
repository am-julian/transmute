#!/usr/bin/env python3
"""Your 1-5 ratings of readouts and built decks, plus the lessons they leave behind.

Each rating is appended to data/ratings.jsonl with the readiness and basis it was given
at the time, so scoring changes can be checked against how you actually felt.

A note on a rating becomes a lesson, scoped so it only changes what it should:
  scope "commander"  this commander's plan (for this playstyle, if there is one)
  scope "playstyle"  every commander built for this playstyle (a goad note doesn't touch tokens)
  scope "all"        every deck: a rule of the game, not of one commander ("extra combats are not extra turns")
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import offsite  # noqa: E402
from common import DATA, SENT_AGAIN, append_row  # noqa: E402

LOG = DATA / "ratings.jsonl"
KINDS = {"readout", "deck"}


def rate(kind: str, commander: str, score: int, playstyle: str | None = None, mode: str | None = None,
         note: str | None = None, scope: str = "commander", readiness: int | None = None,
         basis: str | None = None, slug: str | None = None) -> dict:
    import plan as plans
    import playstyle as styles
    import swap
    import unfinished

    if kind not in KINDS:
        raise ValueError(f"kind must be one of {sorted(KINDS)}")
    score = int(score)
    if not 1 <= score <= 5:
        raise ValueError("Ratings run from 1 to 5.")
    note = (note or "").strip()[:400] or None
    lesson_to = None
    if note:
        if scope == "all":
            lesson_to = "all"
        elif scope == "playstyle" and playstyle:
            lesson_to = "playstyle"
        elif plans.load(commander, playstyle):
            lesson_to = "commander"
        else:
            lesson_to = None  # no plan yet to attach it to; it's still in the log
    entry = {"ts": time.time(), "kind": kind, "commander": commander, "playstyle": playstyle, "mode": mode,
             "score": score, "note": note, "scope": scope if note else None, "lesson_to": lesson_to,
             "readiness": readiness, "basis": basis}
    if slug:  # a commander can have many decks: a deck rating belongs to one of them
        entry["slug"] = slug
    lesson = {"to": lesson_to, "text": note, "commander": commander, "playstyle": playstyle} if lesson_to else None
    about = ("kind", "commander", "playstyle", "mode", "slug")
    with swap.lock():  # look and add in one turn: the first try may still be running
        was = next((r for r in reversed(all_ratings()) if all(r.get(k) == entry.get(k) for k in about)), None)
        if was and entry["ts"] - was["ts"] < SENT_AGAIN and {**was, "ts": 0} == {**entry, "ts": 0}:
            return was  # the same rating, sent again
        unfinished.save(LOG, json.dumps(entry, ensure_ascii=False), lesson)
    offsite.nudge()
    return entry


def all_ratings() -> list[dict]:
    if not LOG.exists():
        return []
    out = []
    for x in LOG.read_text(errors="replace").split("\n"):  # not splitlines: a note can hold U+2028
        try:
            out.append(json.loads(x))
        except ValueError:
            continue  # a blank line, or one a crash cut off (maybe inside a letter: hence errors="replace")
    return out


def key(kind, commander, playstyle=None, mode=None) -> str:
    return "|".join([kind, commander, playstyle or "", mode or ""])


def by_slug() -> dict[str, dict]:
    """Most recent deck rating per saved deck, by slug; ratings from before decks had slugs under "legacy|<key>"."""
    out = {}
    for r in all_ratings():
        if r["kind"] == "deck":
            out[r["slug"] if r.get("slug") else "legacy|" + key("deck", r["commander"], r.get("playstyle"), r.get("mode"))] = r
    return out


def deck_rating(d: dict, slug_: str, last: dict, slugs: dict) -> int | None:
    """One deck's rating: its own, else (for a commander's first deck) a rating from before decks had slugs."""
    import re

    got = slugs.get(slug_)
    # Only the first deck of each kind can have a rating from before slugs: not an upgrade at another budget
    # ("x--b250--finish") or a later import ("x--imported-2"), which are newer than those ratings.
    later = re.search(r"--b\d+(?:-\d+)?--finish$|--imported-\d+$", slug_)
    other_budget = d.get("deck_type") == "upgrade" and d.get("budget") not in (None, 100, 100.0)
    if not got and not later and not other_budget and (d.get("version") or 1) == 1:
        got = slugs.get("legacy|" + key("deck", d["commander"]["name"], d.get("playstyle"), d.get("build", "free")))
    return got["score"] if got else None


def latest() -> dict[str, dict]:
    """Most recent rating per (kind, commander, playstyle, mode)."""
    out = {}
    for r in all_ratings():
        out[key(r["kind"], r["commander"], r.get("playstyle"), r.get("mode") if r["kind"] == "deck" else None)] = r
    return out
