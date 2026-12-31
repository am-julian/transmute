#!/usr/bin/env python3
"""Playstyle tests (Dec 28, 2026): a commander whose deck already works gets three more, each a different way to play. Not
"the best version of this deck" but "we made that work". sim/PLAYSTYLES.md has the rules, written before any of these decks.

  python3 pipeline/stylelab.py status               what is built, what works so far, and what it waits for
  python3 pipeline/stylelab.py build [--now 1]      build the next decks, at most --now of them (scripts/daily-sim.sh, beside the games)
  python3 pipeline/stylelab.py turn                 whose turn the next games are: "playstyles" or "lab"
  python3 pipeline/stylelab.py play --games N [--hours H]   play them, then work out the results
  python3 pipeline/stylelab.py draw "<commander>"   the order in which playstyles are drawn for it (no Claude, no games)

For each commander: Claude picks two playstyles, and a third is drawn by a hash, so nobody chooses it. A plan that the working deck
already half fills is out before anything is built. A finished list has to share under a third of its nonland cards with the working one,
hold its plan's core, and be recognised by a fresh Claude that sees only the cards.

Everything is in data/sims/playstyles/: tests.json (what was tried, and why not), decks/, games.jsonl, logs/, results.json and report.md.
sim.py doesn't read that folder, so these decks never reach the ratings, the count of commanders or the site. Nothing here runs before the
start in sim/game-budget.json, or during its pauses.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import random
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import budget  # noqa: E402
import explore  # noqa: E402
import openbuild  # noqa: E402
import pods  # noqa: E402
import sim  # noqa: E402
import split  # noqa: E402
import strength  # noqa: E402
import usage  # noqa: E402

# ---------- the rules (sim/PLAYSTYLES.md says why) ----------
SET = "playstyles-1"     # part of every draw. Never change it to get other draws
STYLES = ["goad", "reanimator", "tokens", "counters", "lifegain", "aristocrats", "landfall", "artifacts", "voltron", "treasure", "blink",
          "spellslinger", "enchantress", "wheels", "mill", "extra-combat", "group-hug", "theft", "poison", "stompy", "dice"]
SLOTS = ("first", "second", "drawn")   # two that Claude picks, one drawn
DECIDED = ("counted", "given up", "broken")  # a deck that no longer plays
TRIES = 3                # playstyles tried for one slot before it stays empty
HOLDS = 1 / 2            # the working deck may hold less than this part of the cards a new plan asks for
SHARED = 1 / 3           # a new list shares less than this part of its nonland cards with the working one (Dec 28), and with its sisters
CORE = 0.8               # the part of the cards its plan asks for that a new list must hold
STARTS = 3               # commanders to try, when the first in line can't start (Claude's picks make no sense, say)
ASKED = 6                # playstyles Claude ranks for a commander: the first two that pass are built
SOON = 0.5               # hours before a pause in which nothing new starts, so its last games are in and pushed
MINUTES = 8              # no new try starts after this long: the next games wait for the one under way
REST = 3600              # seconds without builds after two failures in a row (a usage limit, or Claude is down)
FAILED_DAYS = 3          # days on which a playstyle's build failed while others worked, before it is left out for a commander
BROKEN_AT = 6            # games Forge failed on, and none finished: the deck no longer plays
KEEP_DAYS, KEEP_SHARE = 14, 0.01  # how long full game logs stay, and the part of them that stays for good (as in sim.prune)
MODEL = "sonnet"

DIR = sim.SIMS / "playstyles"


def path(name: str) -> Path:
    return DIR / name


def read(name: str, empty):
    p = path(name)
    return json.loads(p.read_text()) if p.exists() else empty


def write(name: str, data):
    path(name).parent.mkdir(parents=True, exist_ok=True)
    explore.write_whole(path(name), json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def tests() -> dict[str, dict]:
    """Commander -> its working deck, Claude's picks and what became of each slot."""
    return read("tests.json", {})


def games() -> list[dict]:
    p = path("games.jsonl")
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def built(t: dict) -> list[dict]:
    """A test's decks, the drawn one first: it is the one we least expect."""
    return [s | {"slot": k} for k in reversed(SLOTS) if (s := t["slots"].get(k)) and s.get("slug")]


def waits() -> str | None:
    """Why the playstyle tests aren't on, or None."""
    if not budget.started():
        return f"playstyle tests start at {budget.settings()['starts']}"
    if until := budget.paused():
        return f"playstyle tests are paused until {until}"
    if budget.hours_left() < SOON:
        return "playstyle tests pause soon"
    if budget.share("playstyles") <= 0 or budget.decks_a_day("playstyles", 0) <= 0:
        return "playstyles have no share of the games (sim/game-budget.json)"
    return None


# ---------- which commanders, which playstyles ----------

def order(commander: str) -> list[str]:
    """The playstyles in the order they are drawn for this commander: by a hash, so nobody picks and anyone can check."""
    return sorted(STYLES, key=lambda s: hashlib.sha256(f"{SET}|{commander}|{s}".encode()).hexdigest())


def candidates(h: dict, rows: list[dict], done: set[str]) -> list[dict]:
    """The commanders whose lab deck counts today, those that lead the most decks first. rows: strength.north_star's."""
    by = {v["id"]: v for v in h["decks"].values() if v.get("kind") == "ours" and v.get("rule") == openbuild.RULE and v.get("stage") != "archived"}
    out = [by[r["id"]] | {"chance": r["chance"]} for r in rows if r["status"] == "counted" and r["id"] in by and r["commander"] not in done]
    return sorted(out, key=lambda v: (v.get("list") != explore.LED, v.get("ordinal") or 10**9, v["commander"]))


def next_style(t: dict, slot: str) -> str | None:
    """The playstyle to try now for this slot, or None when it is filled, has had its tries, or failed today (Claude out of reach, say: then it
    waits for the next day, and the others go on). One that was tried for another slot of this commander isn't tried again."""
    s, failed = t["slots"].get(slot, {}), [e for e in t.get("errors", []) if e["day"] == today()]
    if any(e["slot"] == slot for e in failed):
        return None
    if s.get("slug") or len([x for x in s.get("tried", []) if x["why"]]) >= TRIES:
        return None
    used = {x["style"] for v in t["slots"].values() for x in v.get("tried", [])} | {e["style"] for e in failed}
    return next((x for x in (order(t["commander"]) if slot == "drawn" else t["picks"]) if x not in used), None)


def job(ts: dict[str, dict]) -> tuple[dict, str, str] | None:
    """(test, slot, playstyle) of the next deck to build among the commanders under way, in the order they were started."""
    for t in ts.values():
        for slot in SLOTS:
            if style := next_style(t, slot):
                return t, slot, style
    return None


# ---------- asking Claude ----------

PICK = """You know the Commander (EDH) format well. A player likes this commander and already owns a deck for it that works. They want to
play the same commander in a completely different way.

Commander: {name} ({ci})
{type}
{text}

The deck they have: {line}
What it does:
{steps}

Rank the {n} playstyles below that a player would be most excited to try with this commander instead. Each must be a really different
deck from the one they have: other cards, another way to win. Prefer ones this commander's own text can help with, even in an odd way.

{styles}

Return ONLY JSON: {{"picks": [{{"style": "<the word before the colon>", "why": "one short line"}}, ...]}}"""

READ = """You know the Commander (EDH) format well. Below are the nonland cards of one deck, without its commander. Which playstyle was it
built for? Judge by what most of the cards do together, not by a few staples that every deck runs.

Playstyles:
{styles}
typal: Built around one creature type.
other: None of these.

Cards (name | cost | type | power/toughness | text):
{cards}

Return ONLY JSON: {{"first": "<the word before the colon of the best answer>", "second": "<the next best>"}}"""


def style_list() -> str:
    import playstyle
    return "\n".join(f"{k}: {playstyle.CATALOG[k]['label']}. {playstyle.CATALOG[k]['fantasy']}" for k in STYLES)


def ask(text: str) -> dict:
    import feedback
    if os.environ.get("TRANSMUTE_NO_API") != "1":
        raise RuntimeError("only with the API turned off")
    return feedback.run_claude(text, model=MODEL, timeout=180)


def pick(cb, name: str, deck: dict) -> tuple[list[str], dict[str, str]]:
    """Claude's ranking of the playstyles for a commander, and its reasons."""
    cmd, plan = cb.find(name), deck.get("plan") or {}
    got = ask(PICK.format(name=cmd.name, ci=cmd.ci or "colorless", type=cmd.type_line, text=cmd.text, line=plan.get("line") or "", n=ASKED, styles=style_list(),
                          steps="\n".join(f"- {s['label']}: {s.get('why') or s.get('need') or ''}" for s in plan.get("steps", []))))
    import playstyle
    why, named = {}, {playstyle.CATALOG[k]["label"].lower(): k for k in STYLES} | {k: k for k in STYLES}
    for x in got.get("picks") or []:
        if isinstance(x, dict) and (style := named.get(str(x.get("style")).strip().lower())):
            why.setdefault(style, str(x.get("why") or "")[:200])
    if len(why) < 2:
        raise RuntimeError("Claude named fewer than two of the playstyles")
    return list(why)[:ASKED], why


def printed(c) -> str:
    size = f"{c.power if c.power is not None else '*'}/{c.toughness if c.toughness is not None else '*'}" if "Creature" in c.type_line else "-"
    return f"{c.name} | {c.mana_cost or '-'} | {c.type_line} | {size} | {' '.join((c.text or '').split())}"


def recognised(cb, deck: dict) -> list[str]:
    """What a fresh Claude takes the list for: its first and second guess. It sees neither the commander nor the plan."""
    cards = [c for d in deck["cards"] if d["name"] in nonland(deck) and (c := cb.find(d["name"]))]
    got = ask(READ.format(styles=style_list(), cards="\n".join(printed(c) for c in sorted(cards, key=lambda c: c.name))))
    out = [str(got.get(k) or "").strip().lower() for k in ("first", "second")]
    if out[0] not in (*STYLES, "typal", "other"):
        raise RuntimeError("no playstyle in the answer")
    return out


# ---------- is it another deck? ----------

def nonland(deck: dict) -> set[str]:
    """A list's nonland cards, without the commander."""
    front = lambda c: (c.get("type") or "").split(" // ")[0]  # noqa: E731
    return {c["name"] for c in deck["cards"] if not c.get("qty") and c.get("role") != "commander" and "Land" not in front(c)} - {deck["commander"]["name"]}


def share(a: dict, b: dict) -> float:
    """The part of list a's nonland cards that are in list b too."""
    mine = nonland(a)
    return len(mine & nonland(b)) / max(1, len(mine))


def holds(cb, plan: dict, deck: dict) -> float:
    """The part of the cards this plan asks for that a list already has: 1 when every step is full. plan: narrowed, as the builder reads it."""
    import plan as plans
    cards = [c for n in nonland(deck) if (c := cb.find(n))]
    want = sum(s["target"] for s in plan["steps"])
    return sum(min(s["target"], sum(plans.matches(s["match"], c) for c in cards)) for s in plan["steps"]) / max(1, want)


def core(deck: dict) -> float:
    """The part of the cards its own plan asks for that a finished list holds (plan.coverage, saved with the deck)."""
    steps = (deck.get("plan") or {}).get("steps") or []
    return sum(min(s["have"], s["target"]) for s in steps) / max(1, sum(s["target"] for s in steps))


def problem(cb, deck: dict, style: str, label: str, others: list[tuple[str, dict]]) -> tuple[str, dict]:
    """(what is wrong with a finished list, or "", and what was measured). others: (what it is, list), the working deck first."""
    import playstyle
    got = {"shared": round(share(deck, others[0][1]), 2), "core": round(core(deck), 2)}
    for what, other in others:
        if (x := share(deck, other)) >= SHARED:
            both = sorted(nonland(deck) & nonland(other))
            return (f"It shares {x:.0%} of its nonland cards with {what}, so it isn't a different deck yet. It has to stay under a third. In both: {', '.join(both)}.", got)
    if got["core"] < CORE:
        thin = [f"{s['label']} ({s['have']} of {s['target']})" for s in deck["plan"]["steps"] if s["have"] < s["target"]]
        return f"It holds only {got['core']:.0%} of the cards its plan asks for. Thin: {', '.join(thin)}.", got
    got["read_as"] = recognised(cb, deck)
    if style not in got["read_as"]:
        name = playstyle.CATALOG[got["read_as"][0]]["label"] if got["read_as"][0] in playstyle.CATALOG else got["read_as"][0]
        return f"Someone who saw only the cards took it for a {name} deck, not a {label} one.", got
    return "", got


# ---------- building ----------

def build_one(cb, t: dict, style: str, working: dict, sisters: list[tuple[str, dict]], log=print) -> tuple[dict | None, str, dict]:
    """One playstyle for one commander: (the deck or None, why not, what was measured). Raises when Claude or Commander Spellbook can't be reached."""
    import plan as plans
    import playstyle
    names, precons, name = sim.forge_names(), sim.precon_cards(), t["commander"]
    ps = playstyle.resolve(style, cb)
    others = [("the deck that works", working), *sisters]
    with split.using(t.get("way"), f"{SET}|{name}"):  # a folder of its own: no saved plan, the site's included, is used or changed
        every, _, _ = openbuild.open_base(cb, names, precons)
        cmd = every.find(name)
        gp = plans.get(every, cmd, ps=ps)
        if not gp:
            raise RuntimeError("no game plan (Claude couldn't be reached)")
        plan = plans.narrow(every, cmd.ci, gp)
        for what, other in others:
            if (x := holds(cb, plan, other)) >= HOLDS:
                return None, f"{what} already holds {x:.0%} of the cards this plan asks for", {"holds": round(x, 2)}
        why, got = "", {}
        for again in range(2):
            if again:  # one rebuild, from a plan that knows what was wrong
                log(f"playstyles: {name} as {ps['label']}: {why[:120]} Once more")
                new = plans.get(every, cmd, ps=ps, instruction=f"This has to be a {ps['label']} deck that is clearly not the deck the player already has. The last list wasn't right: {why}")
                if not new or new == gp:  # it gives the old plan back when Claude can't be reached
                    raise RuntimeError("no game plan (Claude couldn't be reached)")
            deck = openbuild.build(cb, name, names, precons, log, ps=ps)
            if not deck.get("valid"):
                why = f"no valid deck ({'; '.join(deck.get('errors') or [])[:150]})"
                continue
            if deck["combos"] is None:  # unchecked, it might be outside the precons' limits
                raise RuntimeError("Commander Spellbook couldn't be reached for the combo check")
            size = 1 + sum(int(c.get("qty") or 1) for c in deck["cards"] if c["name"] != deck["commander"]["name"])
            if deck["combos"] or (gone := explore.forge_missing(deck)) or size != 100:
                why = "it still holds a two-card combo" if deck["combos"] else f"Forge can't play it ({', '.join(gone)})" if gone else f"{size} cards"
                continue
            why, got = problem(cb, deck, style, ps["label"], others)
            if not why:
                return deck, "", got
    return None, re.sub(r" In both: .*", "", why), got


def as_seat(slug: str, deck: dict) -> dict:
    """A saved deck as pods.py and sim.play take it. Its id starts with "explore-", so strength.py reads it as one of ours."""
    name = deck["commander"]["name"]
    d = {"source": f"explore:{slug}", "commanders": [name], "missing": [], "within": True, "drawn": True, "combos": [],
         "main": [(int(c.get("qty") or 1), c["name"]) for c in deck["cards"] if c["name"] != name]}
    return d | {"id": sim.deck_id(d)}


def today() -> str:
    return explore.today()


def resting(ts: dict) -> str | None:
    last = sorted((e for t in ts.values() for e in t.get("errors", [])), key=lambda e: e["at"])[-2:]
    good = max((t.get("last", 0) for t in ts.values()), default=0)
    if len(last) == 2 and last[0]["at"] > good and time.time() - last[1]["at"] < REST:
        return f"the last two tries failed ({last[1]['error'][:80]}); waiting an hour"
    return None


def begin(cb, ts: dict, log=print) -> dict | None:
    """Start the next commander: its working deck, today's way to build, and Claude's picks. None when every one that counts has had its turn."""
    h = explore.load()
    decks = {d["id"]: d for d in sim.pool()}
    rows = candidates(h, strength.north_star(sim.games(mc=True), decks)["rows"], set(ts))
    if not rows:
        return None
    for row in rows[:STARTS]:  # one that can't start now doesn't hold up the next
        try:
            deck = json.loads((sim.EXPLORE_DECKS / f"{row['slug']}.json").read_text())
            picks, why = pick(cb, row["commander"], deck)
            break
        except Exception as e:  # noqa: BLE001
            log(f"playstyles: {row['commander']} can't start now ({type(e).__name__}: {e})")
    else:
        raise RuntimeError("Claude couldn't be reached, most likely")
    live = explore.improved()  # a way to build that the owner has approved since the three were compared. Kept for all three decks
    return {"commander": row["commander"], "ci": row["ci"], "place": explore.place(row), "slug": row["slug"], "id": row["id"], "line": (deck.get("plan") or {}).get("line") or "",
            "chance": row["chance"], "started": today(), "way": (live or {}).get("now"), "picks": picks, "why": why, "slots": {}, "errors": []}


def made(ts: dict, day: str) -> int:
    return sum(s.get("built") == day for t in ts.values() for s in t["slots"].values())


def build(now: int = 1, log=print) -> list[str]:
    """Build up to `now` decks, within the day's number and the lab's limit on Claude. Every try is saved at once."""
    if why := waits():
        log(f"playstyles: {why}")
        return []
    ts, start, out, cb = tests(), time.time(), [], None
    n = budget.decks_a_day("playstyles", 0)
    while len(out) < now:
        why = f"{n} decks built today" if made(ts, today()) >= n else usage.paused() or resting(ts) or (out or cb) and time.time() - start > 60 * MINUTES and f"{MINUTES} minutes are up"
        if why:
            log(f"playstyles: no more builds now: {why}")
            break
        if cb is None:
            import cardbase
            cb = cardbase.load()
        try:
            if not (next_ := job(ts)):
                if not (t := begin(cb, ts, log)):
                    log("playstyles: every commander that counts has had its turn")
                    break
                ts[t["commander"]] = t
                write("tests.json", ts)
                continue
        except Exception as e:  # noqa: BLE001  (no picks now: the games go on, and it is tried again beside the next ones)
            log(f"playstyles: no new commander now ({type(e).__name__}: {e})")
            break
        t, slot, style = next_
        s = t["slots"].setdefault(slot, {"tried": []})
        log(f"playstyles: building {t['commander']} as {style} ({'drawn' if slot == 'drawn' else 'picked by Claude'})")
        sys.stdout.flush()
        try:
            working = json.loads((sim.EXPLORE_DECKS / f"{t['slug']}.json").read_text())
            sisters = [(f"its {x['label']} deck", read(f"decks/{x['slug']}.json", None)) for x in built(t)]
            deck, why, got = build_one(cb, t, style, working, sisters, log)
        except Exception as e:  # noqa: BLE001  (a failed try costs its place in the queue, not the games)
            t["errors"].append({"at": round(time.time()), "day": today(), "slot": slot, "style": style, "error": f"{type(e).__name__}: {e}"[:200]})
            worked_on = {x["day"] for v in ts.values() for y in v["slots"].values() for x in y["tried"]}  # days when Claude was there
            if len({x["day"] for x in t["errors"] if x["style"] == style} & worked_on) >= FAILED_DAYS:
                s["tried"].append({"style": style, "why": f"it failed on {FAILED_DAYS} days: {e}"[:200], "day": today()})
            write("tests.json", ts)
            log(f"playstyles: {t['commander']} as {style} failed: {e}")
            break
        t["last"] = round(time.time())
        s["tried"].append({"style": style, "why": why, "day": today(), **got})
        if deck:
            slug = f"{deck['slug']}--{hashlib.sha1(json.dumps(sorted(nonland(deck))).encode()).hexdigest()[:6]}"  # another list, another file: two shifts may build the same job
            write(f"decks/{slug}.json", {**deck, "slug": slug, "playstyle_test": {"slot": slot, "against": t["id"], **got}})
            s |= {"style": style, "label": deck["playstyle_label"], "slug": slug, "id": as_seat(slug, deck)["id"], "built": today(), **got}
            out.append(slug)
        log(f"playstyles: {t['commander']} as {style}: " + (f"built, {got['shared']:.0%} shared with the deck that works" if deck else f"out, {why}"))
        write("tests.json", ts)
    return out


# ---------- playing ----------

def seats() -> list[dict]:
    """Every deck that Forge can play."""
    out = read("results.json", {}).get("broken", [])
    return [as_seat(s["slug"], json.loads(path(f"decks/{s['slug']}.json").read_text())) for t in tests().values() for s in built(t) if s["id"] not in out]


def broken(out: list[str], lab: list[dict], mine: list[dict]) -> list[str]:
    """The decks that keep failing in Forge: `out`, and at most one more, the one with the most failures, since the decks at its tables failed
    with it (explore.broken). Failures count only from an hour in which some game ended: else it is Forge or the machine, not a deck."""
    p = path("errors.jsonl")
    done = {s for g in mine for s in g["seats"]}
    fine = {g.get("at", "")[:13] for g in [*lab, *mine]}
    n = Counter(s for x in (p.read_text().splitlines() if p.exists() else []) if x.strip() and (e := json.loads(x))["at"][:13] in fine for s in e["seats"])
    ids = [s["id"] for t in tests().values() for s in built(t) if s["id"] not in done and s["id"] not in out and n[s["id"]] >= BROKEN_AT]
    return [*out, *sorted(ids, key=lambda i: (-n[i], i))[:1]]


def unfinished() -> list[str]:
    """The decks that still need games, by the last results: read from files, so it costs nothing beside the games."""
    done = {k for k, v in read("results.json", {}).get("decks", {}).items() if v["status"] in DECIDED}
    return [s["id"] for t in tests().values() for s in built(t) if s["id"] not in done]


def turn() -> str:
    """Whose turn the next games are. The playstyles' part of this machine's games is their share against the lab's own (sim/game-budget.json)."""
    if waits() or not unfinished():
        return "lab"
    mine, lab = budget.share("playstyles"), budget.share("new_commanders") + budget.share("rebuilds")
    here = sum(g.get("at", "").startswith(today()) for g in games())
    there = sum(g.get("at", "").startswith(today()) for g in sim.games(mc=True))
    return "playstyles" if here < mine / (mine + lab) * (here + there + 1) else "lab"


def play(n: int, hours: float | None, parallel: int, timeout: int = 900) -> int | None:
    """n games between these decks: up to three a table and at least one precon, seated by pods.py like the lab's own, so a deck stops once it
    is 90% sure to be at precon level, or under 10% after 15 games. Returns how many ended,
    or None when there were games to play and none did. scripts/daily-sim.sh gives the lab the next few turns when there were none."""
    if why := waits():
        print(f"playstyles: {why}")
        return 0
    sim.check_forge_build()
    build_id, ai = sim.forge_build_id(), sim.ai_version()
    classes = sim.compile_harness()
    hints = sim.patch_ai() + sorted(f.stem for f in sim.AI_CLASSES.rglob("*.java"))
    mine, lab, before = seats(), sim.pool(), games()
    field = [d for d in lab if strength.is_precon(d) and not d["missing"] and d["size"] == 100]
    if not mine:
        print("playstyles: no deck to play yet")
        return 0
    hours = min(hours or 1e6, budget.hours_left() - SOON / 2)
    run = "styles-" + time.strftime("%Y%m%d-%H%M%S")
    rng = random.Random(run)
    tables = pods.sample_pods([*mine, *field], n, 4, [], [*sim.games(mc=True), *before], rng, 1, [*lab, *mine])
    tables = [p for p in tables if any(d in mine for d in p)]
    if not tables:  # the lab's latest games settled the last ones
        report(lab)
        return 0
    logs, work = path("logs") / run, sim.CACHE / "runs" / run
    logs.mkdir(parents=True)
    work.mkdir(parents=True, exist_ok=True)
    path("cards").mkdir(exist_ok=True)
    meta, queues = {}, [[] for _ in range(parallel)]
    for i, pod in enumerate(tables):
        gid = f"{run}-{i % parallel}-{i // parallel:03d}"
        seed, log = rng.randrange(1, 2**31), logs / f"{gid}.log.gz"
        meta[gid] = {"id": gid, "run": run, "seed": seed, "seats": [d["id"] for d in pod], "log": str(log.relative_to(sim.ROOT)), "mc": True, "order": "seats",
                     "forge": build_id, "ai": ai, "ai_hints": hints}
        queues[i % parallel].append("|".join([gid, str(seed), str(log), *[str(sim.write_dck(d, work / "decks")) for d in pod]]))
    raw = path("cards") / f"{run}.jsonl"
    sim.play([q for q in queues if q], meta, work, classes, timeout, True, hours, path("games.jsonl"), path("errors.jsonl"), raw)
    if raw.exists():
        with open(raw, "rb") as fi, gzip.open(f"{raw}.gz", "wb") as fo:
            fo.write(fi.read())
        raw.unlink()
    prune()
    report(lab)  # with the decks built meanwhile
    return len(games()) - len(before) or None


def prune():
    """Old logs thin to a sample, like the lab's own (sim.prune): a part of them stays, and those a daily note cites. Every game's result does."""
    notes = "".join(f.read_text() for f in (sim.SIMS / "notes").glob("*.md"))
    cut = time.strftime("%Y%m%d", time.gmtime(time.time() - KEEP_DAYS * 86400))
    for d in path("logs").glob("styles-*"):
        if d.name.split("-")[1] < cut:
            for f in d.glob("*.log.gz"):
                gid = f.name.removesuffix(".log.gz")
                if gid not in notes and not sim.kept(gid, KEEP_SHARE):
                    f.unlink()
            if not any(d.iterdir()):
                d.rmdir()


# ---------- what works ----------

def expected(edge: float) -> int:
    """How often a deck this strong would win against three middle precons, in percent. A fair share is 25."""
    return round(100 * math.exp(edge) / (math.exp(edge) + 3))


def results(ts: dict, lab: list[dict], mine: list[dict], out_of: list[str] = ()) -> dict:
    """Every playstyle deck beside the deck that works, judged like any other of ours (strength.py): from all games at once, the lab's too."""
    st = strength.of_field([*sim.games(mc=True), *games()], {d["id"]: d for d in [*lab, *mine]})
    out = {}
    for t in ts.values():
        for s in built(t):
            if s["id"] not in st:
                continue
            v = st[s["id"]] | {"checked": True}
            out[s["id"]] = {"commander": t["commander"], "style": s["style"], "label": s["label"], "slot": s["slot"], "status": "broken" if s["id"] in out_of else strength.status([v]), "chance": round(v["chance"], 3),
                            "games": v["games"], "wins": v["wins"], "expected": expected(v["edge"]), "shared": s["shared"],
                            "working": expected(st[t["id"]]["edge"]) if t["id"] in st else None}
    return {"at": usage.now(), "decks": out, "broken": list(out_of)}


def worked(r: dict) -> list[dict]:
    """The playstyles at precon level, the ones nobody chose first."""
    return sorted((v for v in r.get("decks", {}).values() if v["status"] == "counted"), key=lambda v: (v["slot"] != "drawn", -v["expected"]))


def says(v: dict) -> str:
    odd = ", drawn at random" if v["slot"] == "drawn" else ""
    beside = f" The deck we already had: about {v['working']}%." if v["working"] is not None else ""
    return f"{v['commander'].split(' // ')[0]} as {v['label']}{odd}: wins about {v['expected']}% against precons.{beside}"


def summary(r: dict) -> str:
    n = {k: sum(v["status"] == k for v in r["decks"].values()) for k in DECIDED}
    return (f"{n['counted']} playstyles at precon level, of {n['counted'] + n['given up']} decided. {len(r['decks']) - sum(n.values())} are still playing. "
            "25% is a fair share of wins.")


def report(lab: list[dict] | None = None) -> dict:
    ts, lab = tests(), lab if lab is not None else sim.pool()
    out = broken(read("results.json", {}).get("broken", []), sim.games(mc=True), games())
    every = [as_seat(s["slug"], json.loads(path(f"decks/{s['slug']}.json").read_text())) for t in ts.values() for s in built(t)]
    r = results(ts, lab, every, out)
    write("results.json", r)
    lines = ["# Playstyles: did we make it work?", "", summary(r), "", "Not in the ratings and not in the count of commanders. Wins are what Forge's AI would do against three middle precons (sim/PLAYSTYLES.md).", ""]
    for t in ts.values():
        lines += [f"## {t['commander']}", "", f"The deck that works: {t['line']}", "", "| Playstyle | Chosen by | At precon level | Games | Wins about | Shared with the deck that works |", "|---|---|---|---|---|---|"]
        for s in built(t):
            if not (v := r["decks"].get(s["id"])):
                continue
            says_ = {"counted": "**yes**", "given up": "no", "broken": "Forge can't play it", "waiting": "not played yet"}.get(v["status"], f"{v['chance']:.0%} so far")
            lines.append(f"| {v['label']} | {'the draw' if v['slot'] == 'drawn' else 'Claude'} | {says_} | {v['games']} | {v['expected']}% | {v['shared']:.0%} |")
        out = [f"{x['style']} ({x['why']})" for s in t["slots"].values() for x in s.get("tried", []) if x["why"]]
        lines += ["", *([f"Tried and left out: {'; '.join(out)}.", ""] if out else [])]
    explore.write_whole(path("report.md"), "\n".join(lines) + "\n")
    return r


def status():
    ts, r = tests(), read("results.json", {"decks": {}})
    if why := waits():
        print(f"Waiting: {why}.")
    print(f"{len(ts)} commanders started, {sum(len(built(t)) for t in ts.values())} decks built ({made(ts, today())} today, at most {budget.decks_a_day('playstyles', 0)} a day), {len(games())} games.")
    if r["decks"]:
        print(summary(r))
    for v in worked(r):
        print("  " + says(v))
    if why := usage.paused() or resting(ts):
        print(f"No builds now: {why}.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("turn")
    sub.add_parser("build").add_argument("--now", type=int, default=1)
    p = sub.add_parser("play")
    p.add_argument("--games", type=int, default=20)
    p.add_argument("--hours", type=float)
    p.add_argument("--parallel", type=int, default=sim.default_parallel())
    sub.add_parser("draw").add_argument("commander")
    a = ap.parse_args()
    os.environ["TRANSMUTE_NO_API"] = "1"  # Claude through the CLI, on the plan, never the API (Dec 24)
    if a.cmd == "status":
        status()
    elif a.cmd == "turn":
        print(turn())
    elif a.cmd == "build":
        build(a.now)
    elif a.cmd == "play":
        raise SystemExit(not play(a.games, a.hours, a.parallel))
    elif a.cmd == "draw":
        print(", ".join(order(a.commander)))


if __name__ == "__main__":
    main()
