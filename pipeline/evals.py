#!/usr/bin/env python3
"""Structured human eval of the saved decks.

Eval mode freezes the decks: while it's on, the deck page hides the score and turns off everything
that changes a deck (Replace, Add, Rebuild, Re-plan), and eval notes never become plan lessons.

Each deck is rated on half stars (0.5-5), one file per rater (data/evals/<rater>.json):
  owner   you, through the app (or your OWNER_ID)
  claude  the session that built the scorer (knows the scores), written from the command line
  agent   a fresh agent with no scores and no plan context, written from the command line
  <id>    a playgroup rater, through the app over Cloudflare Access (ids from data/raters.json)
Each rater sees only their own ratings, then Claude's, the blind agent's and the score once they've rated a deck.
Human raters never see each other's ratings, so their ratings stay independent.

Free decks:   plan (does the game plan make sense), cards (do the plan's cards work),
              function (does it run: curve, colors; goldfish it 3 times), fun.
              overall = the average of all four; calib = the average of the first three, which is
              what the score is fitted against (the score doesn't claim to measure fun).
Upgrades:     better (does it run better than the free deck), worth (was the money well spent),
              buy (would you buy these cards). overall = their average.

Playgroup rounds (round 6 on): one upgraded deck per commander, rated on five questions (PLAYGROUP below; overall is
its own rating, not an average), and each rater sees only the decks assigned to them. The owner sees every deck.
  python3 pipeline/evals.py assign '{"r1": ["slug-a", "slug-b"], ...}'   set the round (kept ratings survive)

Usage:
  python3 pipeline/evals.py start | stop | status | results
  python3 pipeline/evals.py rate claude <slug> '{"plan": 4, "cards": 3.5, ...}' "note"
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import random
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import offsite  # noqa: E402
from common import DATA, OWNER, slug, write_whole  # noqa: E402

DIR = DATA / "evals"
STATE = DIR / "state.json"
AI_RATERS = ("claude", "agent")  # the sealed ratings every human rater sees after rating
RATER_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
CRITERIA = {
    "free": [("plan", "Does the game plan make sense?"), ("cards", "Do the plan's cards actually work?"),
             ("function", "Does the deck function? (goldfish it 3 times)"), ("fun", "How fun is it to play?")],
    "upgrade": [("better", "Does it run better than the free deck?"), ("worth", "Was the money well spent?"),
                ("buy", "Would you buy these cards?")],
}
PLAYGROUP = [("plan", "Does the game plan make sense?"), ("cards", "Do the cards in the game plan make sense?"),
             ("function", "Does the deck function cohesively?"), ("upgrades", "Have we identified the right upgrades?"),
             ("overall", "Overall rating")]
CRITERIA["playgroup"] = PLAYGROUP
CALIB = {"free": ("plan", "cards", "function"), "upgrade": ("better", "worth", "buy"),
         "playgroup": ("plan", "cards", "function", "upgrades")}


@contextlib.contextmanager
def _one_at_a_time():
    """For what saves here: it reads a file, adds to it and writes it back, so two at once would lose one."""
    path = DATA / "cache" / "evals.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _read(p: Path, default):
    return json.loads(p.read_text()) if p.exists() else default


def frozen() -> set[str]:
    """The decks under eval while eval mode is on (empty otherwise)."""
    st = _read(STATE, {})
    return set(st.get("order", [])) if st.get("active") else set()


def round_commanders() -> set[str]:
    """The commanders of the decks under eval while eval mode is on (empty otherwise), as slugs. A deck's slug starts with
    its commander's, so a round deck whose file is gone still keeps its commander's other builds blind."""
    out = set()
    for name in frozen():
        out.add(name.split("--")[0])
        try:
            out.add(slug(_deck(name)["commander"]["name"]))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def in_round(commander: str | None, commanders: set[str] | None = None) -> bool:
    """Is this commander (by name) in the round? commanders: round_commanders(), when asking about many."""
    return bool(commander) and slug(commander) in (round_commanders() if commanders is None else commanders)


# What says how good a deck is, under whatever part of a reply holds it: the score and its parts, the points a card adds,
# the score before an upgrade, the owner's stars, and the estimated bracket (bracket.py).
SCORE_KEYS = {"score", "grade", "readiness", "raw", "ceiling", "weakest", "fill", "gain", "delta", "before", "baseline", "rating", "bracket"}
NO_PARTS = {"plan": None, "staples": None, "mana": None}


def without_scores(x):
    """A copy of a deck, a deck row or a readout with every score blank. The mana curve stays: it's the list, not a verdict."""
    if isinstance(x, list):
        return [without_scores(v) for v in x]
    if not isinstance(x, dict):
        return x
    out = {}
    for k, v in x.items():
        if k == "score" and isinstance(v, dict):
            out[k] = {"score": None, "grade": None, "parts": NO_PARTS, "weakest": None, "curve": v.get("curve")}
        elif k in SCORE_KEYS:
            out[k] = None
        elif k == "parts":
            out[k] = NO_PARTS
        elif k == "why" and "readiness" in x:  # a readout's: "Scores the deck built from your cards: plan 100, ..."
            out[k] = ""
        else:
            out[k] = without_scores(v)
    return out


def _deck(slug_: str) -> dict:
    return json.loads((DATA / "decks" / f"{Path(slug_).name}.json").read_text())


def _kind(d: dict, st: dict | None = None) -> str:
    if (st if st is not None else _read(STATE, {})).get("assign"):
        return "playgroup"
    return "upgrade" if d.get("build") == "finish" else "free"


@_one_at_a_time()
def assign(plan: dict) -> dict:
    """A playgroup round: {rater: [slugs]}. The order (what the owner sees, and what's frozen) is every assigned deck."""
    clean = {}
    for rater, slugs in plan.items():
        _check(rater)
        for s in slugs:
            _deck(s)  # every deck must exist
        clean[rater] = list(slugs)
    order = list(dict.fromkeys(s for slugs in clean.values() for s in slugs))
    st = _read(STATE, {})
    st.update({"assign": clean, "order": order, "kind": "playgroup"})
    DIR.mkdir(parents=True, exist_ok=True)
    write_whole(STATE, json.dumps(st, indent=1))
    return st


def results() -> dict:
    """Every rater's ratings on the round's decks, for the owner (command line)."""
    st = _read(STATE, {})
    out = {}
    for slug in st.get("order", []):
        kind = _kind(_deck(slug), st)
        out[slug] = {r: _summary(kind, got[slug]) for r in raters() if slug in (got := ratings(r))}
    return out


@_one_at_a_time()
def start(seed: int | None = None) -> dict:
    """Turn eval mode on. The order is shuffled once and kept: free decks first, then upgrades."""
    st = _read(STATE, {})
    if not st.get("order"):
        rng = random.Random(seed if seed is not None else time.time_ns())
        decks = [_deck(p.stem) for p in sorted((DATA / "decks").glob("*.json"))]
        free = [d["slug"] for d in decks if _kind(d) == "free"]
        up = [d["slug"] for d in decks if _kind(d) == "upgrade"]
        rng.shuffle(free)
        rng.shuffle(up)
        st = {"order": free + up, "started": time.time()}
    st["active"] = True
    DIR.mkdir(parents=True, exist_ok=True)
    write_whole(STATE, json.dumps(st, indent=1))
    return state()


@_one_at_a_time()
def stop() -> dict:
    st = _read(STATE, {})
    st["active"] = False
    write_whole(STATE, json.dumps(st, indent=1))
    return state()


def _check(rater: str) -> str:
    if not RATER_ID.fullmatch(rater or "") or rater == "state":
        raise ValueError("Unknown rater.")
    return rater


def ratings(rater: str) -> dict:
    return _read(DIR / f"{_check(rater)}.json", {})


def raters() -> list[str]:
    """Everyone with ratings in the current round."""
    return sorted(p.stem for p in DIR.glob("*.json") if p.stem != "state")


def _summary(kind: str, r: dict) -> dict:
    vals = [r["scores"][k] for k, _ in CRITERIA[kind] if r["scores"].get(k) is not None]
    calib = [r["scores"][k] for k in CALIB[kind] if r["scores"].get(k) is not None]
    if kind == "playgroup":  # overall is the rater's own call, not an average
        vals = [r["scores"]["overall"]] if r["scores"].get("overall") is not None else []
    return {**r, "overall": round(sum(vals) / len(vals), 2) if vals else None,
            "calib": round(sum(calib) / len(calib), 2) if calib else None}


@_one_at_a_time()
def submit(rater: str, slug: str, scores: dict, note: str | None = None) -> dict:
    _check(rater)
    st = _read(STATE, {})
    if rater not in (OWNER, *AI_RATERS) and st.get("assign") and slug not in st["assign"].get(rater, []):
        raise ValueError("That deck isn't one of yours this round.")
    kind = _kind(_deck(slug), st)
    clean = {}
    for k, _ in CRITERIA[kind]:
        v = scores.get(k)
        if v is None:
            raise ValueError(f"Missing a rating for {k}.")
        v = float(v)
        if not (0.5 <= v <= 5 and (v * 2).is_integer()):
            raise ValueError("Ratings run from 0.5 to 5 in half stars.")
        clean[k] = v
    all_r = ratings(rater)
    all_r[slug] = {"scores": clean, "note": (note or "").strip()[:20000] or None, "ts": time.time(), "kind": kind,
                   "round": st.get("round")}
    DIR.mkdir(parents=True, exist_ok=True)
    write_whole(DIR / f"{rater}.json", json.dumps(all_r, indent=1, ensure_ascii=False))
    offsite.nudge()
    return state(rater)


def state(rater: str = OWNER) -> dict:
    """What the app shows a rater: the order, their ratings, and the sealed ones (plus the score) only where they've rated."""
    st = _read(STATE, {})
    mine = ratings(rater)
    others = {r: ratings(r) for r in AI_RATERS if r != rater}
    rows = []
    assigned = st.get("assign")
    mine_order = st.get("order", []) if rater == OWNER or not assigned else assigned.get(rater, [])
    for slug in mine_order:
        p = DATA / "decks" / f"{slug}.json"
        if not p.exists():
            continue
        d = json.loads(p.read_text())
        kind = _kind(d, st)
        row = {"slug": slug, "kind": kind, "commander": d["commander"]["name"], "image": d["commander"].get("image"),
               "playstyle_label": d.get("playstyle_label"), "mine": _summary(kind, mine[slug]) if slug in mine else None}
        if slug in mine:  # revealed only after you've rated it
            row["others"] = {r: _summary(kind, o[slug]) for r, o in others.items() if slug in o}
            row["score"] = (d.get("score") or {}).get("score")
            row["free_score"] = (d.get("baseline") or {}).get("score")
        rows.append(row)
    return {"active": bool(st.get("active")), "criteria": {k: [{"key": a, "label": b} for a, b in v] for k, v in CRITERIA.items()},
            "decks": rows, "sealed": {r: len(o) for r, o in others.items()}, "rater": rater, "owner": rater == OWNER}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "start":
        out = start()
    elif cmd == "stop":
        out = stop()
    elif cmd == "assign":
        out = assign(json.loads(sys.argv[2]))
    elif cmd == "results":
        out = results()
    elif cmd == "rate":
        out = submit(sys.argv[2], sys.argv[3], json.loads(sys.argv[4]), sys.argv[5] if len(sys.argv) > 5 else None)
        out = {"ok": True, "rated": len(ratings(sys.argv[2]))}  # don't echo the sealed ratings back
    else:
        out = {k: v for k, v in state().items() if k != "decks"} | {"order": [r["slug"] for r in state()["decks"]],
                                                                    "rated": {r: len(ratings(r)) for r in raters()}}
    print(json.dumps(out, indent=1))
