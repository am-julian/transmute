#!/usr/bin/env python3
"""Explore: build commanders we have never built and throw them into the simulated games. Strength is mostly the commander,
not the version of its list (Dec 24), so new commanders are the fastest way to more of them at precon level (strength.py).

  python3 pipeline/explore.py pick [--n 40]              today's picks, without building (also: --dry-run)
  python3 pipeline/explore.py build [--n 40] [--now 1]   build new commanders: at most N a day, and at most --now of them now
                                                         (more of both on a PUSH day)
  python3 pipeline/explore.py settle [--note]            move builds that have played their first games on, study the weak
                                                         ones, archive a broken one; with --note, write the note section
                                                         (on the day of the oldest move not yet in a note, so a batch that
                                                         runs past midnight, or restarts after it, keeps its day)
  python3 pipeline/explore.py status                     every explore build: stage, games, win rate

Picks: from the POOL commanders that lead the most decks (leaders.py: players who own a deck led by it, on Playgroup.gg), the FIRST before the rest, taken
by a fixed rule that spreads them over colours and playstyles and never looks at strength (pick). Until Dec 25, 2026 they came
from the 300 commanders whose cards are played most in any deck; `list` on each entry says which list it came from. So the count can't grow by picking easy ones, and the share that reaches
precon level says how many of them Transmute can build for. Skipped: a commander that breaks the limits itself, partner
pairs, and any that Forge can't play.

Builds (openbuild.py): the commander's Claude game plan (with the shared lessons), its posture, Claude's card-fit ratings,
then the site's own builder, with every card allowed under the precons' limits and no budget. From Dec 25 to 31, 2026 each is
built one of three ways (split.py, sim/SPLIT.md). Every CONTROL_EVERY-th
commander, up to CONTROLS, also gets a plain deck of the most played cards, to compare with. They are saved to
data/sims/explore/decks/, which only sim.py reads: the site never lists or opens them. Builds from before Dec 25 ($100 over
The owner's collection) count towards the north star too if they keep to the limits.

Stages (every game counts, whatever the stage; pods.py decides who plays):
  trial    until it has played TRIAL_GAMES
  field    after that. At STUDY_AT or under, it is "studied": Claude reads two of its losses (a compact extract of the
           logs) and says what the commander teaches (deck gap, AI misplay or commander quirk), at most STUDY_PER_DAY a day
  archived broken: Forge can't play it, or its games keep failing. It no longer plays
  retired  no longer used (until Dec 24 the field was capped, and builds past the cap stopped playing)

Files: data/sims/explore/history.json (picks, stages, studies, events), data/sims/explore/decks/<slug>.json.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import budget  # noqa: E402
import leaders  # noqa: E402
import openbuild  # noqa: E402
import pods  # noqa: E402
import predict  # noqa: E402
import sim  # noqa: E402
import split  # noqa: E402
import strength  # noqa: E402
import usage  # noqa: E402

# ---------- knobs ----------
N_DEFAULT = 40         # new commanders a day (SIM_EXPLORE) until 2027 starts; from then on the number in sim/game-budget.json (a_day)
PUSH = {"2026-12-25": (100, 5), "2026-12-26": (300, 5)}  # a day with more: how many that day, and beside one chunk of games (the owner,
                       # Dec 24: 100 once; Dec 25: 300 once, then 40 a day). What a push falls short of is built the next day (quota). The
                       # guardrail is off for those builds, and only those, if usage.LIFTED names the day too (owed). Days are UTC in the lab, like the games' "at"
BUILD_MINUTES = 20     # with --now, no build starts after this long, so the next chunk of games doesn't wait for builds
TRIAL_GAMES = pods.FLOOR  # the games pods.py gives every new list
STUDY_AT = 0.15        # win rate at or under this after the trial: Claude studies two of its losses
STUDY_PER_DAY = 4      # study calls a day at most
STUDY_GAMES = 2        # losses read per study
STUDY_TRIES = 3        # failed study calls for one build before it is marked "study failed" and left out
BROKEN_AT = 6          # failed games, and none finished: the build is archived
FAILED_DAYS = 3        # days on which a commander's build failed, before we give up on it
CLAUDE_REST = 3600     # seconds without builds after two in a row failed (a usage limit, or Claude is down)
POOL = 1000            # the commanders we pick from: the first 1,000 on the list (Dec 25; 500 until then) ...
FIRST = 500            # ... and these come first: the others open up once none of them is left
LED, PLAYED = "decks led", "card play"  # that list: who leads the most decks (leaders.py), or, failing that, the old one (EDHREC's card rank)
LIST_BY = "2026-12-25 13:00"  # UTC. Until then new commanders wait for the list, rather than come from the old one. Later than that
                       # the day's 100 wouldn't fit (5 beside a chunk, about 2 chunks an hour), so the old list has to do
HOLD = ""              # why new commanders wait, until LIST_BY at the latest. "": they don't (split.py, which they waited for, is in)
CONTROL_EVERY = 3      # every 3rd commander also gets a plain deck (openbuild.plain) ...
CONTROLS = 20          # ... until this many have one: enough to see a gap of about 6 points of win rate

# Proven improvements in how we build, oldest first: {"name", "from": the lab's day it goes live, after the split, "way": the one of split.WAYS
# that won, or None for a change in the builder or its lessons, "proof"}. They add up, but a second way takes the place of the first: from that day every new deck is built with it, and each
# commander we gave up on without it gets one rebuild (failed). What counts as proven, and why this is empty until the owner adds to it: sim/REBUILDS.md
IMPROVED: list[dict] = []
RETRIES = 10           # rebuilds of commanders we gave up on, a day, on top of the new ones: after every a_day / RETRIES new commanders, one

EXPLORE, DECKS, HISTORY = sim.EXPLORE, sim.EXPLORE_DECKS, sim.EXPLORE_HISTORY
NOTES = sim.SIMS / "notes"


def today() -> str:
    return time.strftime("%Y-%m-%d")  # local time, like the "at" sim.py writes on each game


def load() -> dict:
    h = json.loads(HISTORY.read_text()) if HISTORY.exists() else {}
    h.setdefault("decks", {})
    h.setdefault("attempts", [])
    h.setdefault("events", [])
    return h


def write_whole(path: Path, text: str):
    """Write a file in one step: a build runs beside the games, and sim.py must never read half a deck."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def save(h: dict):
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    write_whole(HISTORY, json.dumps(h, indent=1, ensure_ascii=False) + "\n")


def event(h: dict, slug: str, what: str, reason: str = ""):
    h["events"].append({"date": today(), "slug": slug, "event": what, "reason": reason})


# ---------- picking ----------

def to_rebuild(h: dict) -> dict[str, list]:
    """Commanders whose deck turned out to hold two-card combos after it was built, with those combos. Each gets one rebuild
    without them, valid or not."""
    found = sim.combos()
    made = Counter(a["commander"] for a in h["attempts"] if a.get("rule") == openbuild.RULE and not a.get("error"))
    return {v["commander"]: found[v["id"]] for v in h["decks"].values() if v.get("rule") == openbuild.RULE and v.get("kind") == "ours"
            and found.get(v["id"]) and made[v["commander"]] < 2}


def tried(h: dict) -> set[str]:
    """Commanders already built under the current rule, or not to try now: an invalid deck isn't tried again, and a build
    that failed waits for the next day (it may have been a usage limit), up to FAILED_DAYS days. See also to_rebuild."""
    failed = defaultdict(set)
    for a in h["attempts"]:
        if a.get("error") and a.get("rule") == openbuild.RULE:
            failed[a["commander"]].add(a["date"])
    return {a["commander"] for a in h["attempts"] if a.get("rule") == openbuild.RULE and not a.get("error")} - set(to_rebuild(h)) | {
        c for c, days in failed.items() if today() in days or len(days) >= FAILED_DAYS}


def pool(cb, led: dict | None = None) -> list[dict]:
    """Every commander we can pick from: the first POOL on the list `led` (leaders.get), or without it the POOL whose cards are
    played most. `ordinal` is its place there. Pairs, and what the limits or Forge rule out, leave their places empty."""
    names, precons = sim.forge_names(), sim.precon_cards()
    if led:
        cards = {c.name: c for c in cb.cards.values()}
        rows = [(cards.get(r["card"]), {"list": LED, "ordinal": r["place"], "players": r["players"]}) for r in led["commanders"] if r["place"] <= POOL]
    else:
        ranked = sorted((c for c in cb.cards.values() if c.can_command and c.rank), key=lambda c: c.rank)[:POOL]
        rows = [(c, {"list": PLAYED, "ordinal": i, "edhrec_rank": c.rank}) for i, c in enumerate(ranked, 1)]
    return [{"commander": c.name, "ci": c.ci or "", **row} for c, row in rows if c and not openbuild.limited(c, precons) and len(c.partners or []) < 2
            and (c.name.lower() in names or c.name.split(" // ")[0].lower() in names)]


def waiting() -> bool:
    """Whether new commanders still wait: for the list of who leads the most decks when there is none, or for what HOLD says."""
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime()) < LIST_BY


def improved() -> dict | None:
    """The latest proven improvement that is live today, with the way decks are built now: its own, or the last one that won before it.
    None while the split runs: it needs decks built as they were."""
    live = sorted((x for x in IMPROVED if x["from"] <= today()), key=lambda x: x["from"])
    if not live or split.on(today()):
        return None
    return {**live[-1], "now": next((x["way"] for x in reversed(live) if x["way"]), None)}


def failed(h: dict, log=print) -> list[dict]:
    """The commanders we gave up on that the latest improvement gives another try, as picks, the closest to the bar first. Each gets
    one per improvement, and none if it was already built that way in the split. The new
    list starts afresh, like any other."""
    if not (x := improved()):
        return []
    try:
        rows = strength.north_star(sim.games(mc=True), {d["id"]: d for d in sim.pool()})["rows"]
    except Exception as e:  # noqa: BLE001  (new commanders go on without it)
        log(f"explore: no rebuilds now ({type(e).__name__}: {e})")
        return []
    ours = [v for v in h["decks"].values() if v.get("rule") == openbuild.RULE and v.get("kind") == "ours"]
    errors = defaultdict(set)
    for a in h["attempts"]:
        if a.get("error") and a.get("retry") and a.get("improved") == x["name"]:
            errors[a["commander"]].add(a["date"])
    had = {a["commander"] for a in h["attempts"] if a.get("improved") == x["name"] and not a.get("error")} | {
        c for c, days in errors.items() if today() in days or len(days) >= FAILED_DAYS} | {v["commander"] for v in ours if x["way"] and v.get("group") == x["way"]}
    out = []
    for r in sorted((r for r in rows if r["status"] == "given up" and r["commander"] not in had), key=lambda r: -r["edge"]):
        lists = [v for v in ours if v["commander"] == r["commander"]]
        if lists:
            out.append({**{k: lists[0][k] for k in ("commander", "ci", "theme", "edhrec_rank", "list", "ordinal", "players") if k in lists[0]},
                        "retry": 1 + max(v.get("retry") or 0 for v in lists)})
    return out


def a_day(n: int = N_DEFAULT) -> int:
    """How many new commanders a day: n, as asked. But the lab's usual number, which it always asks for, is the one in sim/game-budget.json from
    the start named there."""
    return budget.decks_a_day("new_commanders", n) if n == N_DEFAULT else n


def retries(h: dict) -> int:
    """How many rebuilds have had their turn today. One that failed too: were the next build a rebuild again, a few that keep failing
    would hold up the new commanders."""
    return sum(1 for a in h["attempts"] if a["date"] == today() and a.get("retry"))


def pick(n: int, h: dict | None = None, cb=None, log=print, new: int | None = None) -> list[dict]:
    """The next n builds: new commanders (pick_new), at most `new` of them, and among them, while an improvement is live, up to RETRIES a
    day that we had given up on (failed)."""
    h, x = h or load(), improved()
    new = n if new is None else new
    if not x:
        return pick_new(min(n, new), h, cb, log)
    turn, before, left = max(1, a_day() // RETRIES) + 1, made(h, today()) + retries(h), max(0, RETRIES - retries(h))
    due = [i for i in range(n) if (before + i) % turn == turn - 1][:left]
    given_up = failed(h, log) if due else []
    again = given_up[:len(due)]
    out = pick_new(min(n - len(again), new), h, cb, log)
    for i, row in zip(due, again):
        out.insert(i, row)
    if (short := min(n - len(out), left - len(again))) > 0:  # no new commander left today: the rebuilds don't wait for their turn
        out += (given_up or failed(h, log))[len(again):len(again) + short]
    return [row if row.get("group") else {**row, "improved": x["name"], "way": x["now"]} for row in out]


def pick_new(n: int, h: dict, cb=None, log=print) -> list[dict]:
    """The next n commanders: from the FIRST places while any are left, then from the rest. Each is from the colours and the playstyle built least so far (Dec 24: breadth helps us
    learn the format), and ties go by a hash of the name. Nothing here looks at strength, so nobody can pick easy ones. A
    commander that needs its rebuild goes first: it was already picked, so it needs no list. From Dec 25 to 31 each new one also
    gets one of three ways to be built (`group`, split.py)."""
    import cardbase
    from shells import candidate_themes

    cb = cb or cardbase.load()
    done, again = tried(h), to_rebuild(h)
    first = {v["commander"]: {k: v[k] for k in ("commander", "ci", "theme", "edhrec_rank", "list", "ordinal", "players", "group") if k in v}
             for v in h["decks"].values() if v["commander"] in again and v["commander"] not in done}
    led = leaders.get(cb, POOL, log)
    if not led:
        log(f"explore: no list of the commanders that lead the most decks ({(leaders.failed() or {}).get('why', 'not asked yet')}): "
            + (f"no new ones until there is one, or until {LIST_BY} UTC" if waiting() else "picking from the old list, by card play"))
    elif HOLD and waiting():
        log(f"explore: no new commanders yet: {HOLD}. They wait until {LIST_BY} UTC at the latest")
    left = list(first.values())
    if (led and not HOLD) or not waiting():
        by_name = {c.name: c for c in cb.cards.values()}
        left += [{**row, "theme": candidate_themes(cb, by_name[row["commander"]])[0] or "none"} for row in pool(cb, led)
                 if row["commander"] not in done and row["commander"] not in first]
        if len(left) < n:
            log(f"explore: only {len(left)} commanders are left to build")
    built = [v for v in h["decks"].values() if v.get("kind") == "ours" and v.get("rule") == openbuild.RULE and not v.get("retry")]
    colours, themes = Counter(v["ci"] for v in built), Counter(v.get("theme") for v in built)
    out = []
    while left and len(out) < n:
        row = min(left, key=lambda r: (r["commander"] not in again, r["ordinal"] > FIRST, colours[r["ci"]] + themes[r.get("theme")], hashlib.sha1(r["commander"].encode()).hexdigest()))
        left.remove(row)
        colours[row["ci"]] += 1
        themes[row.get("theme")] += 1
        out.append(row)
    return split.hand_out(out, h, today())


def place(row: dict) -> str:
    """Where a commander stood on the list it was picked from. Entries without `list` are from before Dec 25: the old list."""
    return f"#{row['ordinal']} by {row.get('list', PLAYED)}"


# ---------- building ----------

def forge_missing(deck: dict) -> list[str]:
    names = sim.forge_names()
    cards = [deck["commander"]["name"]] + [c["name"] for c in deck["cards"]]
    return sorted({n for n in cards if n.lower() not in names and n.split(" // ")[0].lower() not in names})


def write_deck(deck: dict, row: dict) -> Path:
    DECKS.mkdir(parents=True, exist_ok=True)
    deck = {**deck, "explore": True, "explore_pick": row}
    path = DECKS / f"{deck['slug']}.json"
    write_whole(path, json.dumps(deck, indent=1, ensure_ascii=False))
    (DECKS / f"{deck['slug']}.txt").write_text(deck.get("moxfield") or "")
    return path


def same(deck: dict, slug: str) -> bool:
    """Whether a deck holds the same cards as a saved one."""
    path, cards = DECKS / f"{slug}.json", lambda d: sorted(c["name"] for c in d["cards"])
    return path.exists() and cards(json.loads(path.read_text())) == cards(deck)


def add(h: dict, deck: dict, row: dict, log=print) -> str:
    """Save a built deck and its history entry. One that Forge can't play is archived at once."""
    path = write_deck(deck, row)
    d = sim._built(path)
    d["source"] = f"explore:{path.stem}"
    entry = {**row, "slug": deck["slug"], "id": sim.deck_id(d), "built": today(), "stage": "trial", "target": TRIAL_GAMES,
             "rule": deck["rule"], "kind": deck["kind"], "price": deck["price"], "combos": deck["combos"]}
    h["decks"][deck["slug"]] = entry
    if deck["combos"] is not None:
        save_combos({entry["id"]: deck["combos"]})
    event(h, deck["slug"], "built", f"{row['commander']}{' (plain control)' if deck['kind'] == 'plain' else ''}, ${deck['price']:,.0f}")
    missing, size = forge_missing(deck), sum(q for q, _ in d["main"]) + len(d["commanders"])
    if missing or size != 100:
        why = f"can't play in Forge ({', '.join(missing)})" if missing else f"{size} cards"
        entry.update(stage="archived", reason=why)
        event(h, deck["slug"], "archived", why)
    save(h)
    log(f"explore: built {deck['slug']} ({entry['id']}), ${deck['price']:,.0f}")
    return deck["slug"]


def save_combos(found: dict[str, list]):
    write_whole(sim.COMBOS, json.dumps(dict(sorted((sim.combos() | found).items())), indent=0, ensure_ascii=False) + "\n")


def check_combos(log=print):
    """Look for two-card combos in every list of ours that could play and hasn't been checked. sim.pool leaves out one that
    holds any. If Commander Spellbook can't be reached, the lists play meanwhile, but none of them counts (strength.status)."""
    failed = 0
    for d in sim.pool():
        if not d["within"] or d["combos"] is not None or failed == 2:  # two in a row: the site is down, not one list at fault
            continue
        got = openbuild.two_card_combos([n for _, n in d["main"]], " + ".join(d["commanders"]))
        if got is None:
            failed += 1
            continue
        failed = 0
        save_combos({d["id"]: got})
        if got:
            log(f"explore: {d['id']} holds two-card combos, so it no longer plays or counts: {'; '.join(' + '.join(c) for c in got)}")


def made(h: dict, day: str) -> int:
    """How many new commanders were built on a day (failed builds don't count, invalid decks do, rebuilds of ones we gave up on don't)."""
    return sum(1 for a in h["attempts"] if a["date"] == day and not a.get("error") and not a.get("retry") and a.get("rule") == openbuild.RULE)


def yesterday() -> str:
    return str(date.fromisoformat(today()) - timedelta(days=1))


def short(h: dict) -> int:
    """How many commanders yesterday's push fell short of."""
    before = yesterday()
    return max(0, PUSH[before][0] - made(h, before)) if before in PUSH and today() not in PUSH else 0


def owed(h: dict) -> bool:
    """Whether the next build still belongs to yesterday's push, on a day without the guardrail: then it is off for this one too."""
    return yesterday() in usage.LIFTED and made(h, today()) < short(h)


def quota(n: int, now: int | None = None, h: dict | None = None) -> tuple[int, int | None]:
    """How many commanders today and in this call: as asked, or more on a PUSH day. The day after one, what it fell short of
    comes on top, at the push's pace. 0 stays 0: builds are off."""
    more = PUSH.get(today())
    if not more and h and (left := short(h)):
        more = (n + left, PUSH[yesterday()][1])
    if not n or not more:
        return n, now
    return max(n, more[0]), now and max(now, more[1])


def resting(h: dict) -> str | None:
    """Why no build now, after two in a row failed: Claude is out of reach or a limit is used up, most likely. Or None."""
    last = h["attempts"][-2:]
    if len(last) == 2 and all(a.get("error") for a in last) and time.time() - last[-1].get("at", 0) < CLAUDE_REST:
        return f"the last two builds failed ({last[-1]['error'][:80]}); waiting an hour before the next"
    return None


def build(n: int, now: int | None = None, log=print, after=None) -> list[str]:
    """Build new commanders: up to n a day (a restart doesn't start over), and at most `now` of them in this call (quota), one
    after the other. `after` (cards, log) is called for each saved deck of ours. Returns the slugs built."""
    import cardbase

    h = load()
    n, now = quota(a_day(n), now, h)
    start, day = time.time(), today()
    done_today = made(h, day)
    again = max(0, RETRIES - retries(h)) if n and improved() else 0
    if done_today >= n and not again:
        log(f"explore: {done_today} build(s) already made today (limit {n})")
        return []
    if not owed(h) and (why := usage.paused()):
        log(f"explore: no more builds today: {why}")
        return []
    if why := resting(h):
        log(f"explore: {why}")
        return []
    cb = cardbase.load()
    built = []
    precons = sim.precon_cards()
    for i, row in enumerate(pick(min(max(0, n - done_today) + again, now or n + again), h, cb, log, max(0, n - done_today))):
        late = now and time.time() - start > 60 * BUILD_MINUTES
        if i and (why := (not owed(h) and usage.paused()) or resting(h) or (late and f"{BUILD_MINUTES} minutes are up")
                    or (now and today() != day and "a new day has begun")):
            log(f"explore: no more builds beside these games: {why}")
            break
        t0 = time.time()
        log(f"explore: building {row['commander']}{' again' if row.get('retry') else ''} ({place(row)}{', ' + split.WAYS[row['group']]['label'].lower() if row.get('group') else ''})")
        sys.stdout.flush()
        note = {"date": today(), "commander": row["commander"], "rule": openbuild.RULE, **({k: row.get(k) for k in ("group", "ci", "theme")} if row.get("group") else {}),
                **{k: row[k] for k in ("improved", "retry") if row.get(k)}}
        try:
            with split.using(row.get("group") or row.get("way"), row.get("improved") or ""):
                deck = openbuild.build(cb, row["commander"], sim.forge_names(), precons, log, avoid=to_rebuild(h).get(row["commander"], []))
            if row.get("retry"):  # a file and an entry of its own: the old list keeps its games
                deck["slug"] += f"--again{row['retry']}"
                if any(same(deck, v["slug"]) for v in h["decks"].values() if v["commander"] == row["commander"]):
                    deck |= {"valid": False, "errors": ["the same cards as before"]}  # it has had its try
            if row.get("group"):
                row = {**row, "shape": split.shape(cb, deck)}
        except Exception as e:  # noqa: BLE001  (a failed build costs the day's slot, not the batch)
            h["attempts"].append({**note, "ok": False, "error": str(e)[:300], "at": round(time.time())})
            save(h)
            log(f"explore: {row['commander']} failed: {e}")
            continue
        h["attempts"].append({**note, "ok": bool(deck.get("valid")), "slug": deck["slug"], "minutes": round((time.time() - t0) / 60, 1)})
        if not deck.get("valid"):
            save(h)
            log(f"explore: {row['commander']} didn't make a valid deck: {'; '.join(deck.get('errors') or [])}")
            continue
        built.append(add(h, deck, row, log))  # saved, and it plays from the next chunk on: what must come before its first game goes here
        if after:
            after(cb, log)
        pairs = [v for v in h["decks"].values() if v.get("kind") == "plain" and v.get("rule") == openbuild.RULE]
        mine = [v for v in h["decks"].values() if v.get("kind") == "ours" and v.get("rule") == openbuild.RULE]
        if not row.get("retry") and len(pairs) < CONTROLS and len(mine) % CONTROL_EVERY == 1:
            try:
                control = openbuild.plain(cb, row["commander"], sim.forge_names(), precons)
                if control.get("valid"):
                    add(h, control, {k: v for k, v in row.items() if k not in ("group", "shape")}, log)  # the plain decks aren't split
            except Exception as e:  # noqa: BLE001
                log(f"explore: no plain deck for {row['commander']}: {e}")
    return built


# ---------- games and stages ----------

def tally(h: dict, day: str | None = None) -> dict[str, dict]:
    """Per explore build: strong-AI games, wins, games today (or from the day `day` on), and its losses (game, winner,
    rounds)."""
    ids = {v["id"]: k for k, v in h["decks"].items()}
    out = {k: {"games": 0, "wins": 0, "today": 0, "won": [], "lost": []} for k in h["decks"]}
    t = today()
    for g in sim.games(mc=True):
        for i, s in enumerate(g["seats"]):
            if s in ids:
                o = out[ids[s]]
                o["games"] += 1
                o["today"] += g.get("at", "")[:10] >= day if day else g.get("at", "").startswith(t)
                if g["winner"] == i:
                    o["wins"] += 1
                    o["won"].append(g["id"])
                elif g["winner"] >= 0:
                    o["lost"].append(g)
    return out


def pct(w: int, n: int) -> str:
    return f"{100 * w / n:.0f}%" if n else "-"


def field_ratings(h: dict) -> dict[str, dict]:
    """Glicko ratings of every deck (sim.py's, from all strong-AI games)."""
    decks = {d["id"]: d for d in sim.pool()}
    return sim.ratings(sim.games(mc=True), {k: d["tags"] for k, d in decks.items()})


def broken(h: dict, tl: dict[str, dict]) -> str | None:
    """The build that keeps failing in Forge: BROKEN_AT failed games and none finished. One at a time, the one with the most
    failures: the decks that shared its pods failed with it, and play on without it. A run in which no game finished says
    something is wrong with Forge or the machine, not with a deck, so its failures don't count."""
    path = sim.SIMS / "errors.jsonl"
    fine = {g["run"] for g in sim.games(mc=True)}
    errors = Counter(s for x in (path.read_text().splitlines() if path.exists() else []) if x.strip() and (e := json.loads(x))["run"] in fine
                     for s in e["seats"])
    bad = [k for k, v in h["decks"].items() if v["stage"] in ("trial", "field") and not tl[k]["games"] and errors[v["id"]] >= BROKEN_AT]
    return max(bad, key=lambda k: (errors[h["decks"][k]["id"]], h["decks"][k]["built"], k), default=None)


def settle(h: dict | None = None, study_fn=None, log=print) -> list[str]:
    """Builds that have played their first games move on (studied if weak), and a broken one is archived. Safe to repeat."""
    h = h or load()
    tl = tally(h)
    said = []

    def move(k, stage, reason, **kw):
        h["decks"][k].update({"stage": stage, "reason": reason, "decided": today(), **kw})
        event(h, k, stage, reason)
        said.append(f"{stage.capitalize()} {h['decks'][k]['commander']}: {reason}")

    for k, v in sorted(h["decks"].items(), key=lambda kv: (kv[1]["built"], kv[0])):
        n, w = tl[k]["games"], tl[k]["wins"]
        if v["stage"] == "trial" and n >= max(1, v["target"]):
            low = n > 0 and w / n <= STUDY_AT and v.get("kind") != "plain"
            move(k, "field", f"{w} wins in {n} games ({pct(w, n)})" + (f", at or under {STUDY_AT:.0%}: to study" if low else ""),
                 **({"study": {"status": "pending"}} if low else {}))
    if bad := broken(h, tl):
        move(bad, "archived", f"{BROKEN_AT} or more games failed in Forge, and none finished")
    save(h)
    for s in said:
        log(f"explore: {s}")
    study_due(h, tl, study_fn, log)
    return said


# ---------- studying weak builds ----------

def _short(line: str, players: dict[str, str]) -> str:
    for p, name in players.items():
        line = line.replace(p, name)
    return re.sub(r" \(\d+\)", "", line)


def extract(g: dict, seat: int, max_lines: int = 90) -> str:
    """A compact account of one game from the studied deck's seat: each of its turns (lands, hand, board and life),
    what it cast, activated or triggered in each turn (repeats folded), the attacks on it, and the last events before
    it lost. The log holds Forge's turn snapshots first, then its event log ("LOG ..."), so the two are merged by turn."""
    path = sim.ROOT / g["log"]
    if not path.exists():
        return ""
    L = gzip.open(path, "rt", encoding="utf-8", errors="ignore").read().splitlines()
    tag = {f"P{i}-{s}": ("US" if i == seat else f"opp{i}") for i, s in enumerate(g["seats"])}
    me = f"P{seat}-{g['seats'][seat]}"
    n = len(g["seats"])
    snaps: dict[int, list[str]] = defaultdict(list)
    for i, l in enumerate(L):
        m = re.match(r"T(\d+) (START|END)\s+(P\d-\S+) \| lands (\d+) \| hand: (.*)$", l)
        if not m or m.group(3) != me:
            continue
        t = int(m.group(1))
        if m.group(2) == "START":
            hand = [x for x in m.group(5).split(", ") if x.strip()]
            snaps[t].append(f"R{(t - 1) // n + 1} our turn: {m.group(4)} lands, {len(hand)} cards: {', '.join(hand)[:160]}")
        elif i + 1 < len(L) and L[i + 1].strip().startswith("board:"):
            snaps[t].append(f"   end of turn, board/life: {L[i + 1].strip()[6:].strip()[:220]}")
    events: dict[int, list[str]] = defaultdict(list)
    last, cur = [], 0
    for l in L:
        if not l.startswith("LOG "):
            continue
        x = l[4:]
        if m := re.match(r"Turn: Turn (\d+)", x):
            cur = int(m.group(1))
            continue
        ev = None
        if x.startswith(f"Add To Stack: {me} "):
            ev = _short(x[len("Add To Stack: "):], tag)
        elif x.startswith("Combat:") and "to attack " + me in x:
            ev = "attacked: " + _short(x[len("Combat: "):], tag)
        elif x.startswith("Game Outcome:") and me in x:
            ev = "END: " + _short(x[len("Game Outcome: "):], tag)
        if ev:
            ev = ev[:200]
            if events[cur] and events[cur][-1][0] == ev:
                events[cur][-1][1] += 1
            else:
                events[cur].append([ev, 1])
        if me in x and x.startswith(("Life:", "Damage:")):
            last.append(_short(x, tag)[:200])
    out = []
    for t in sorted(set(snaps) | set(events)):
        out += snaps.get(t, [])
        evs = [e if k == 1 else f"{e} (x{k})" for e, k in events.get(t, [])]
        if evs:
            out.append(f"   turn {t} (R{(t - 1) // n + 1}): " + "; ".join(evs))
    if len(out) > max_lines:
        out = out[:max_lines - 10] + ["   ..."] + out[-10:]
    return "\n".join(out + ["Last life and damage events for US:"] + [f"   {e}" for e in last[-10:]])


def pick_losses(losses: list[dict], rt: dict[str, dict], k: int = STUDY_GAMES) -> list[dict]:
    """Losses that teach most: long games (it had time to play its plan) won by decks that aren't powerhouses."""
    def score(g):
        w = (rt or {}).get(g["seats"][g["winner"]], {}).get("rating", sim.START)
        return (g.get("rounds") or sim.rounds(g)) - (w - sim.START) / 25
    have = [g for g in losses if (sim.ROOT / g["log"]).exists()]
    return sorted(have, key=score, reverse=True)[:k]


STUDY_PROMPT = """You study simulated 4-player Commander games (Forge's AI plays every seat) to learn how commanders play.
This deck, built automatically around {commander}, won {wins} of {games} games ({rate}); a fair share is 25%.

Commander: {commander} ({type_line})
{text}
Deck plan: {plan}

Below are {n} of its losses, from its own seat ("US"; opponents are opp0..opp3), turn by turn.

{logs}

In at most 5 short lines, say what this commander teaches us about the game. Sort the main reason it loses into one of:
"deck gap" (the list lacks something: removal, early plays, card draw, a way to win), "AI misplay" (Forge's AI plays a
card or the commander badly; name the card and what it should do), or "commander quirk" (the commander itself is
weak or awkward in a 4-player game, and why). Name cards and rounds.
Return only JSON: {{"kind": "deck gap" | "AI misplay" | "commander quirk", "lesson": "<the 5 lines>"}}"""


def study_one(h: dict, k: str, tl: dict, rt: dict) -> dict:
    """One headless Claude call (feedback.run_claude) over a compact extract of two losses."""
    import cardbase
    from feedback import run_claude

    v = h["decks"][k]
    games = pick_losses(tl[k]["lost"], rt)
    if not games:
        raise RuntimeError("no logged losses to read")
    extracts = []
    for g in games:
        seat = g["seats"].index(v["id"])
        win = g["seats"][g["winner"]]
        extracts.append(f"### Game {g['id']} (round {g.get('rounds') or sim.rounds(g)}, won by opp{g['winner']}: {win})\n"
                        + extract(g, seat))
    cmd = cardbase.load().find(v["commander"])
    deck = json.loads((DECKS / f"{k}.json").read_text()) if (DECKS / f"{k}.json").exists() else {}
    plan = (deck.get("plan") or {}).get("summary") or deck.get("theme_label") or "general"
    n, w = tl[k]["games"], tl[k]["wins"]
    out = run_claude(STUDY_PROMPT.format(commander=v["commander"], wins=w, games=n, rate=pct(w, n),
                                         type_line=cmd.type_line if cmd else "", text=(cmd.text if cmd else ""),
                                         plan=plan, n=len(games), logs="\n\n".join(extracts)),
                     model="sonnet", timeout=240)
    return {"status": "done", "date": today(), "kind": str(out.get("kind") or "?")[:20],
            "lesson": str(out.get("lesson") or "").strip()[:900], "games": [g["id"] for g in games]}


def study_due(h: dict, tl: dict | None = None, study_fn=None, log=print):
    """Study the weak builds still waiting, at most STUDY_PER_DAY calls a day; a failed call is skipped quietly and
    tried again another day."""
    pending = [k for k, v in sorted(h["decks"].items(), key=lambda kv: kv[1]["built"])
               if (v.get("study") or {}).get("status") == "pending"]
    tries = h.setdefault("study_tries", [])
    left = STUDY_PER_DAY - sum(1 for t in tries if t["date"] == today())
    if not pending or left <= 0:
        return
    tl = tl or tally(h)
    rt = None if study_fn else field_ratings(h)
    for k in pending[:left]:
        tries.append({"date": today(), "slug": k})
        st = h["decks"][k]["study"]
        try:
            h["decks"][k]["study"] = (study_fn or study_one)(h, k, tl, rt)
            event(h, k, "studied", h["decks"][k]["study"]["kind"])
            log(f"explore: studied {h['decks'][k]['commander']} ({h['decks'][k]['study']['kind']})")
        except Exception as e:  # noqa: BLE001  (studying is a bonus: skip quietly)
            st["tries"] = st.get("tries", 0) + 1
            st["error"] = str(e)[:160]
            if st["tries"] >= STUDY_TRIES:  # one that can't succeed mustn't hold up the newer ones
                st["status"] = "failed"
                event(h, k, "study failed", st["error"])
            log(f"explore: study of {h['decks'][k]['commander']} skipped ({st['error'][:120]}; try {st['tries']})")
        save(h)


# ---------- reporting ----------

def rows(h: dict, r: dict | None = None, keys: list[str] | None = None) -> list[str]:
    tl = tally(h)
    out = ["| Commander | Place on its list | Colours | Price | Built | Stage | Games | Win % | Rating |", "|---|---|---|---|---|---|---|---|---|"]
    for k, v in sorted(h["decks"].items(), key=lambda kv: (kv[1]["built"], kv[0]), reverse=True):
        if keys is not None and k not in keys:
            continue
        t, rt = tl[k], (r or {}).get(v["id"])
        rating = f"{rt['rating']:.0f} ± {2 * rt['rd']:.0f}" if rt else "-"
        price = f"${v['price']:,.0f}" if "price" in v else "$100 build"
        out.append(f"| {v['commander']}{' (plain control)' if v.get('kind') == 'plain' else ' (rebuilt)' if v.get('retry') else ''} `{v['id']}` | {place(v)} | "
                   f"{v['ci'] or 'C'} | {price} | {v['built']} | "
                   f"{v['stage']} | {t['games']} | {pct(t['wins'], t['games'])} | {rating} |")
    return out


def studies(h: dict, keys) -> list[str]:
    out = []
    for k in keys:
        s = h["decks"][k].get("study") or {}
        if s.get("status") == "done":
            out += [f"**{h['decks'][k]['commander']}** ({s['kind']}; games " + ", ".join(f"`{g}`" for g in s["games"]) + "):",
                    "", s["lesson"], ""]
    return out


def source() -> list[str]:
    """Where the picks come from, with the credit the list's license asks for, or why there is no list."""
    if got := leaders.load():
        held = [f"**No new commanders yet: {HOLD}.** They wait until {LIST_BY} UTC at the latest; rebuilds and games go on.", ""] if HOLD and waiting() else []
        return [*held, f"Picked from the {POOL:,} commanders that lead the most decks, the first {FIRST} before the others: {got['counts']}, by [{got['source']}]({got['link']}) ({got['license']}), as of {got['asked']}. "
                f"Those marked \"{PLAYED}\" came from the list before it: the commanders whose cards are played most in any deck (EDHREC's rank)."]
    why = (leaders.failed() or {}).get("why", "not asked for yet")
    return [f"**No list of the commanders that lead the most decks yet** ({why}). " + (f"New commanders wait for it until {LIST_BY} UTC; the games go on." if waiting()
            else "New commanders come from the old list meanwhile, by card play.")]


def in_note(x: dict, day: str) -> bool:
    """Whether an event or build attempt belongs in the note for `day`: listed there already, or in no note yet and
    dated `day` or later (a batch that ran past midnight, or restarted after it)."""
    return x.get("noted") == day if x.get("noted") else x["date"] >= day


def section(r: dict | None = None, day: str | None = None, thin: bool = False, h: dict | None = None) -> list[str]:
    """The Explore section: for the daily note (day: what was tried and decided that day, and later moves no note
    has listed yet) or latest.md (all builds)."""
    h = h or load()
    if not h["decks"] and not h["attempts"]:
        return []
    lines = ["## Explore", "",
             f"New commanders built by `pipeline/explore.py`, from any card under the precons' limits: {TRIAL_GAMES} strong-AI games each, then more for the ones that "
             f"could still prove to be at precon level. At {STUDY_AT:.0%} or under, Claude reads two losses and says what the "
             "commander teaches. Every game counts. Explore builds are never listed on the site.", "", *source(), ""]
    if day:
        tl = tally(h, day if day != today() else None)
        tried = [k for k, v in h["decks"].items() if v["built"] == day or tl[k]["today"]]
        if tried:
            lines += rows(h, r, tried)
            ex = [(h["decks"][k]["commander"], tl[k]["won"][-1]) for k in tried if tl[k]["won"]]
            if ex:
                lines += ["", "A win each (`python3 pipeline/sim.py show <id>`): "
                          + "; ".join(f"{c} `{g}`" for c, g in ex) + "."]
        fails = [a for a in h["attempts"] if in_note(a, day) and not a.get("ok")]
        if fails:
            lines += [""] + [f"- Build failed: {a['commander']} ({a.get('error') or 'invalid deck'})" for a in fails]
        decided = [e for e in h["events"] if in_note(e, day) and e["event"] in ("field", "retired", "archived", "study failed")]
        if decided:
            lines += ["", "Moves:", ""]
            lines += [f"- {e['event'].capitalize()} {h['decks'][e['slug']]['commander']}: {e['reason']}" for e in decided]
        studied = [e["slug"] for e in h["events"] if in_note(e, day) and e["event"] == "studied"]
        if studied:
            lines += ["", "### What the weak ones teach", ""] + studies(h, studied)
        if not tried and not fails and not decided and not studied:
            lines.append("Nothing new today.")
    else:
        lines += [*split.section(h), *rows(h, r)]
        done = [k for k, v in sorted(h["decks"].items(), key=lambda kv: kv[1]["built"], reverse=True)
                if (v.get("study") or {}).get("status") == "done"][:8]
        if done:
            lines += ["", "### What the weak ones teach (latest)", ""] + studies(h, done)
    lines += ["", f"Explore builds: {len(h['decks'])}, {sum(v['stage'] == 'trial' for v in h['decks'].values())} still in their "
              f"first {TRIAL_GAMES} games."]
    return lines


NOTE_LOOKBACK = 2  # days: older moves that no note listed (from before notes were tracked) aren't picked up


def write_note(day: str | None = None):
    """Put the Explore section in the day's note (data/sims/notes/<day>.md), replacing an earlier one. Without a day,
    the note is that of the oldest move or build no note has listed yet (from the last NOTE_LOOKBACK days), else
    today's: a batch that runs past midnight, or restarts after it, keeps its own day. Each move listed is marked
    with its note's day, so the next day's note doesn't list it again."""
    h = load()
    floor = time.strftime("%Y-%m-%d", time.localtime(time.time() - NOTE_LOOKBACK * 86400))
    pending = [x for x in h["events"] + h["attempts"] if not x.get("noted") and x["date"] >= floor]
    day = day or min([x["date"] for x in pending] + [today()])
    games = sim.games(mc=True)
    decks = {d["id"]: d for d in sim.pool()}
    r = sim.ratings(games, {k: d["tags"] for k, d in decks.items()})
    thin = sim.ladder(games, decks, r)[1]
    lines = section(r, day, thin, h)
    if not lines:
        return
    for x in pending:
        if in_note(x, day):
            x["noted"] = day
    save(h)
    sec = "\n".join(lines) + "\n"
    NOTES.mkdir(parents=True, exist_ok=True)
    path = NOTES / f"{day}.md"
    text = path.read_text() if path.exists() else f"# Simulated games: {day}\n"
    text = re.sub(r"\n## Explore\n.*?(?=\n## |\Z)", "", text, flags=re.S).rstrip("\n")
    path.write_text(text + "\n\n" + sec)
    print(sec)


def status():
    h = load()
    print("\n".join(rows(h)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="same as `pick`: show today's picks without building")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("pick")
    p.add_argument("--n", type=int, default=N_DEFAULT)
    b = sub.add_parser("build")
    b.add_argument("--n", type=int, default=N_DEFAULT)
    b.add_argument("--now", type=int, help="at most this many in this call")
    s = sub.add_parser("settle")
    s.add_argument("--note", action="store_true")
    sub.add_parser("status")
    a = ap.parse_args()
    os.environ["TRANSMUTE_NO_API"] = "1"  # builds and studies ask Claude through the CLI, never the API (Dec 24)
    if a.dry_run or a.cmd == "pick":
        h = load()
        n, _ = quota(a_day(getattr(a, "n", N_DEFAULT)), h=h)
        left = max(0, n - made(h, today()))
        again = max(0, RETRIES - retries(h)) if n and improved() else 0
        print(f"Today's picks ({left} of {n} left to build today{f', and up to {again} rebuilds' if again else ''}):")
        for r in pick(left + again, h, new=left):
            print(f"  {r['commander']:<40} {r['ci'] or 'C':<6} {place(r)}{' (again)' if r.get('retry') else ''}")
    elif a.cmd == "build":
        check_combos()  # first and always, so lists built while Commander Spellbook was out of reach still get their check
        try:
            build(a.n, a.now, after=predict.soon)  # Claude's blind guess at each new deck's strength, beside the next build
        finally:
            predict.finish()  # wait for the last guesses: these decks play next. They decide nothing
    elif a.cmd == "settle":
        settle()
        if a.note:
            write_note()
    elif a.cmd == "status":
        status()
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
