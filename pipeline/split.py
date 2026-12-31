#!/usr/bin/env python3
"""Three ways to build, side by side (Dec 24, 2026).

Every new commander picked from START to END is built one of three ways, a third each:

  today  the builder as it is
  draw   more cards: the owner's reading of the losses (short of cards, not of mana). More card draw, first the kind that
         stays in play (a permanent that draws again, a creature that draws), less ramp, a lower curve
  big    big creatures: what the study of 490 games pointed at. More creatures at 5+ mana, room for them on the curve, and fewer
         cards that do nothing without a creature

Which one is a fixed rule (assign): the way that so far has the fewest commanders like this one (colours, playstyle, day). It never
looks at strength. A rebuild, or a build tried again another day, keeps its commander's way. Everything else is the same for all three:
the limits (openbuild.py), the combo check, the games, the count. The plain control decks don't change.

A way is a set of guidelines, not caps: a few shared lessons more or less, other role counts, one more thing the score looks for, and
other prices on the curve. A plan can set a lesson aside, and a card that is worth more than its price still gets in.

sim/SPLIT.md, written before the first of these decks played, says how the three are compared and when it stops.

  python3 pipeline/split.py status             how many each way has, and whether their lists really differ. No results
  python3 pipeline/split.py score --interim    from LOOK on: a first look. It decides nothing
  python3 pipeline/split.py score              from OPEN on: the comparison
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import sys
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import openbuild  # noqa: E402
import plan as plans  # noqa: E402
import sim  # noqa: E402
import strength  # noqa: E402

START, END = "2026-12-25", "2026-12-31"  # days (the lab's, UTC) on which newly picked commanders are split
LOOK, OPEN = "2026-12-28", "2026-12-31"  # results stay closed until LOOK (a first look) and OPEN (the comparison: games before that day)
GAMES = strength.FLOOR      # each deck counts with its first GAMES games: every list gets that many, however well it does
MIN_DECKS = 20     # decks a way needs for a verdict
Z = 2.24           # two comparisons with "today", 5% in all: 97.5% intervals
STAYS = {"draw-engine", "repeatable-pure-draw", "repeatable-draw", "repeatable-card-advantage", "repeatable-impulsive-draw"}


def _front(c) -> str:
    return c.type_line.split(" // ")[0]


def draws(c) -> bool:
    return not c.is_land and "draw" in c.roles


def stays(c) -> bool:
    """Card draw that stays in play: a creature that draws, or a permanent that draws again and again."""
    return draws(c) and ("Creature" in _front(c) or (not any(t in _front(c) for t in ("Instant", "Sorcery")) and bool(STAYS & (c.tags | c.rolled))))


def big(c) -> bool:
    """A creature that costs 5 or more to cast and can win a fight: 4 power or more, or power that isn't a fixed number."""
    return not c.is_land and "Creature" in _front(c) and plans.cast_cost(c) >= 5 and (c.power is None or c.power >= 4)


# What each way changes. plan.py and deckscore.py read these, through plan.WAY, only while a deck is built that way (using):
#   lessons / without  shared lessons more, and shared lessons left out
#   roles              shifts of the role counts, on top of the posture's (plan.role_targets)
#   want               one more thing the score fills, like a role: n cards that pass the test, with weight w
#   top_free           more or fewer cards at 5+ mana before each one costs score (plan.top_end)
#   ramp_free          (ramp cards, score lost per card past that). The builder sets no limit of its own: builds until Dec 25 held about 17
#   ramp_want          shift of the cheap ramp the mana score asks for (10, and more for an expensive commander)
#   curve              (the average mana value up to which the curve is fine, how much that weighs). The builder's own: 3.0 and 1
WAYS = {
    "today": {"label": "As today"},
    "draw": {
        "label": "More card draw",
        "lessons": [
            "Mana is only half of it: about 8 to 10 ramp cards are usually enough. Give the slots past that to card draw, first to draw that repeats every turn, so the deck keeps finding its key pieces. A big-mana deck can set this aside.",
            "Prefer card draw that stays in play over a one-time draw spell: a creature that draws, or a permanent that draws every turn. It keeps working, and a creature also attacks or blocks.",
            "Extra cards only help if they get cast: keep the curve low enough to play two cards a turn by the middle of the game, and count an expensive card only if it ends the game.",
        ],
        "roles": {"draw": 4, "ramp": -3},
        "want": {"key": "stays", "label": "Card draw that stays in play", "n": 8, "w": 1.2, "test": stays},
        "top_free": -2, "ramp_free": (10, 0.15), "ramp_want": -3, "curve": (2.3, 3),
    },
    "big": {
        "label": "Big creatures",
        "lessons": [
            "Turn mana into threats: a deck with 10 or more ramp cards usually wants 6 to 8 creatures that cost 5 or more and can win a fight or end the game alone, inside the curve its posture allows. Count them before adding cheap support. A fast, low-curve deck can set this aside.",
            "Cards that do nothing without a creature in play (equipment, auras, pump, protection, untap and copy tricks) don't make a board. About four is usually enough unless the commander or the plan is built on them; give the other slots to creatures or cards that work alone.",
        ],
        "without": ["Keep the curve low unless the posture is big mana or cheat, or the commander makes expensive cards cheaper (Ghalta): at most 8 nonland cards that cost 5 or more."],
        "want": {"key": "big", "label": "Big creatures", "n": 7, "w": 1.2, "test": big},
        "top_free": 7, "curve": (3.5, 1),
    },
}


# ---------- who gets which ----------

def on(day: str) -> bool:
    return START <= day <= END


def roster(h: dict) -> dict[str, dict]:
    """Commander -> {group, ci, theme, day it was first tried}, for everyone who has been given a way. Failed builds count too."""
    out: dict[str, dict] = {}
    for x in [*h.get("attempts", []), *h.get("decks", {}).values()]:
        if x.get("group") and x["commander"] not in out:
            out[x["commander"]] = {"group": x["group"], "ci": x.get("ci"), "theme": x.get("theme"), "day": x.get("date") or x.get("built")}
    return out


def assign(row: dict, given: dict[str, dict], day: str) -> str:
    """The way for a newly picked commander, or the one it already has: the one with the fewest commanders like it so far, counted
    over the same colours, the same number of colours, the same playstyle, the same day and all of them. Ties go by a hash of the
    name. Nothing here knows how strong anything is."""
    if row["commander"] in given:
        return given[row["commander"]]["group"]
    have: Counter = Counter()
    for v in given.values():
        ci, mine = v["ci"] or "", row.get("ci") or ""
        have[v["group"]] += 1 + (ci == mine) + (len(ci) == len(mine)) + (v["theme"] == row.get("theme")) + (v["day"] == day)
    return min(WAYS, key=lambda g: (have[g], hashlib.sha1(f"{row['commander']}|{g}".encode()).hexdigest()))


def hand_out(rows: list[dict], h: dict, day: str) -> list[dict]:
    """The picks, each new one with its way (`group`). On a day outside the split, and for a rebuild of a deck without a way, none."""
    given, out = roster(h), []
    old = {v["commander"] for v in h.get("decks", {}).values() if not v.get("group") and v.get("kind") == "ours" and v.get("rule") == openbuild.RULE}
    for row in rows:
        if row["commander"] in given or (on(day) and row["commander"] not in old):
            row = {**row, "group": assign(row, given, day)}
            given.setdefault(row["commander"], {"group": row["group"], "ci": row.get("ci"), "theme": row.get("theme"), "day": day})
        out.append(row)
    return out


# ---------- building one ----------

@contextmanager
def using(group: str | None, fresh: str = ""):
    """Build the decks inside this block the given way (None with `fresh`: as today). `fresh` names an improvement (explore.IMPROVED): a
    folder of its own, so no plan or rating from before it is used. Its plans and card ratings are made and kept in a folder of their own, for all
    three ways, so no saved plan (the site's) is used or changed. None: nothing changes."""
    if not group and not fresh:
        yield
        return
    import cardfit
    way = WAYS[group or "today"]
    own = sim.CACHE / "split" / (f"improved-{hashlib.sha1(f'{fresh}|{group}'.encode()).hexdigest()[:8]}" if fresh else group)
    (own / "plans").mkdir(parents=True, exist_ok=True)
    lessons = [x for x in plans.shared_lessons() if x not in way.get("without", [])] + way.get("lessons", [])
    (own / "lessons.json").write_text(json.dumps({"lessons": lessons}, ensure_ascii=False))
    keep = plans.PLANS, plans.SHARED, cardfit.DIR, plans.WAY
    plans.PLANS, plans.SHARED, cardfit.DIR, plans.WAY = own / "plans", own / "lessons.json", own / "cardfit", way
    try:
        yield
    finally:
        plans.PLANS, plans.SHARED, cardfit.DIR, plans.WAY = keep


SHAPE = {"draw": "Card draw", "stays": "Draw that stays", "ramp": "Ramp", "mv": "Average mana value", "top": "Cards at 5+ mana", "big": "Big creatures"}


def shape(cb, deck: dict) -> dict:
    """What a list is made of, to see whether the three ways really build different decks."""
    cards = [c for d in deck["cards"] if d.get("role") != "commander" and not d.get("qty") and (c := cb.cards.get(d.get("oid"))) and not c.is_land]
    cost = [plans.cast_cost(c) for c in cards]
    return {"draw": sum(map(draws, cards)), "stays": sum(map(stays, cards)), "ramp": sum("ramp" in c.roles for c in cards),
            "mv": round(sum(cost) / max(1, len(cost)), 2), "top": sum(x >= 5 for x in cost), "big": sum(map(big, cards))}


# ---------- what came of it ----------

def entries(h: dict) -> dict[str, list[dict]]:
    return {g: [v for v in h["decks"].values() if v.get("group") == g and v.get("kind") == "ours"] for g in WAYS}


def section(h: dict) -> list[str]:
    """For the report: how many each way has and what their lists are made of. Never how they do (sim/SPLIT.md)."""
    by = entries(h)
    if not any(by.values()):
        return []
    lines = ["### Three ways to build", "",
             f"New commanders from {START} to {END} are built one of three ways (`sim/SPLIT.md`). Medians per list; how they do stays closed until {OPEN}.", "",
             "| Way | Lists | " + " | ".join(SHAPE.values()) + " |", "|---|---|" + "---|" * len(SHAPE)]
    for g, vs in by.items():
        shapes = [v["shape"] for v in vs if v.get("shape")]
        lines.append(f"| {WAYS[g]['label']} | {len(vs)} | " + " | ".join(f"{statistics.median(s[k] for s in shapes):g}" if shapes else "-" for k in SHAPE) + " |")
    return lines + [""]


def results(h: dict, games: list[dict], combos: dict[str, list], before: str) -> tuple[dict[str, list[float]], Counter, dict[str, list[dict]]]:
    """Each deck's win share over its first GAMES games before the day `before`, by way; the decks left out, by way and why; and the
    shapes of the decks that count. One deck is one number: a deck with more games doesn't weigh more."""
    ids = {v["id"]: (g, v) for g, vs in entries(h).items() for v in vs}
    won: dict[str, list[int]] = {i: [] for i in ids}
    for x in sorted((x for x in games if x.get("at", "")[:10] < before), key=lambda x: x.get("at", "")):
        for seat, s in enumerate(x["seats"]):
            if s in won and len(won[s]) < GAMES:
                won[s].append(x["winner"] == seat)
    out, left, shapes = {g: [] for g in WAYS}, Counter(), {g: [] for g in WAYS}
    for i, (g, v) in ids.items():
        why = ("can't play" if v["stage"] == "archived" else "holds a two-card combo" if combos.get(i) or v.get("combos") else
               f"under {GAMES} games" if len(won[i]) < GAMES else None)
        if why:
            left[(g, why)] += 1
        else:
            out[g].append(sum(won[i]) / GAMES)
            shapes[g].append(v.get("shape") or {})
    made = {v["commander"] for vs in entries(h).values() for v in vs}
    for c, v in roster(h).items():
        if c not in made:
            left[(v["group"], "never built")] += 1
    return out, left, shapes


def same_lists(shapes: dict[str, list[dict]]) -> dict[str, str]:
    """The ways whose decks don't differ from today's in what the way is about (sim/SPLIT.md), and why: they get no verdict."""
    mid = lambda g, k: statistics.median(x) if (x := [s[k] for s in shapes[g] if k in s]) else None  # noqa: E731
    out = {}
    for g, more, less in (("draw", "draw", "ramp"), ("big", "big", None)):
        a, b = mid("today", more), mid(g, more)
        if a is None or b is None:
            out[g] = "nobody measured what its lists hold"
        elif b <= a:
            out[g] = f"its lists hold no more {SHAPE[more].lower()} than today's"
        elif less and mid(g, less) >= mid("today", less):
            out[g] = f"its lists hold no less {SHAPE[less].lower()} than today's"
    return out


def compare(a: list[float], b: list[float]) -> tuple[float, float, float]:
    """(b less a, low, high), in win share, with the deck as the unit (Welch's interval)."""
    gap = statistics.mean(b) - statistics.mean(a)
    se = math.sqrt(statistics.variance(a) / len(a) + statistics.variance(b) / len(b))
    return gap, gap - Z * se, gap + Z * se


def verdict(shares: dict[str, list[float]], shapes: dict[str, list[dict]], interim: bool = False) -> list[str]:
    out, same = [], same_lists(shapes)
    for g, xs in shares.items():
        out.append(f"{WAYS[g]['label']}: {len(xs)} decks, " + (f"{100 * statistics.mean(xs):.1f}% of games won" if xs else "no result"))
    base = shares["today"]
    for g in ("draw", "big"):
        if min(len(base), len(shares[g])) < MIN_DECKS:
            out.append(f"{WAYS[g]['label']} against today: too few decks to say ({MIN_DECKS} each are needed).")
            continue
        if g in same:
            out.append(f"{WAYS[g]['label']} against today: no verdict, this wasn't a test of it: {same[g]}.")
            continue
        gap, lo, hi = compare(base, shares[g])
        said = "it wins more" if lo > 0 else "it wins less" if hi < 0 else "can't tell them apart"
        out.append(f"{WAYS[g]['label']} against today: {100 * gap:+.1f} points ({100 * lo:+.1f} to {100 * hi:+.1f}): "
                   + ("a first look, which decides nothing." if interim else f"{said}."))
    if min(len(shares["draw"]), len(shares["big"])) >= MIN_DECKS and not interim:
        gap, lo, hi = compare(shares["draw"], shares["big"])
        out.append(f"For information, big creatures against more card draw: {100 * gap:+.1f} points ({100 * lo:+.1f} to {100 * hi:+.1f}).")
    return out


def main():
    import explore
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    s = sub.add_parser("score")
    s.add_argument("--interim", action="store_true")
    a = ap.parse_args()
    h, day = explore.load(), time.strftime("%Y-%m-%d", time.gmtime())
    print("\n".join(section(h)) or "No deck has been built one of the three ways yet.")
    if a.cmd == "status":
        return
    if day < (LOOK if a.interim else OPEN):
        sys.exit(f"The results stay closed until {LOOK if a.interim else OPEN} (sim/SPLIT.md).")
    before = LOOK if a.interim else OPEN
    games = [g for g in sim.games(mc=True) if g.get("at", "")[:10] < before]
    shares, left, shapes = results(h, games, sim.combos(), before)
    print("\n".join(verdict(shares, shapes, a.interim)))
    for (g, why), n in sorted(left.items()):
        print(f"Left out, {WAYS[g]['label'].lower()}: {n} ({why})")
    try:  # the only part that needs Forge and the card data
        new = strength.north_star(games, {d["id"]: d for d in sim.pool()})["new"]
        for g, vs in entries(h).items():
            print(f"For information, {WAYS[g]['label'].lower()}: {sum(new.get(v['commander']) == 'counted' for v in vs)} of {len(vs)} commanders reach the bar so far")
    except (Exception, SystemExit) as e:  # noqa: BLE001
        print(f"How many reach the bar needs Forge and the card data (sim.py setup, npm run index), and can't be shown here: {e}")


if __name__ == "__main__":
    main()
