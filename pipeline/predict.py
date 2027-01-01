#!/usr/bin/env python3
"""Can Claude judge a deck on sight? Before a new commander's deck plays its first game, Claude says how likely the list is to be
at or above the median precon. The games then say who was right (Dec 24, 2026).

  python3 pipeline/predict.py status    how many lists have a prediction, how many missed out, and what a prediction costs
  python3 pipeline/predict.py score     the predictions against the games so far, from OPENS on (see "Kept apart")
  python3 pipeline/predict.py fresh     whether the corrected chances hold on decks they weren't fitted on, once FRESH_LISTS are in

**Blind.** One Claude call per list (explore.py starts it right after the build, and waits for it before the next games start). It
sees the commander, the 99 cards with their printed text, and what the bar is. It has no tools and starts in a temporary folder,
and the prompt holds no result, rating, note, plan or lesson of ours. A deck that has already played gets none. Plain controls
don't either: they aren't our builds.

**Provable.** data/sims/predictions.jsonl has one line per call: when Claude answered, the list's id (it ends in a hash of the
list, so a rebuilt deck is a new list with its own prediction), the chance, a version (a hash of the prompt's wording and the
system prompt), a hash of the whole prompt sent, and the model that answered. The score compares that time with the start of the run
that held the list's first game. The lab also pushes the line before that run, unless a push fails, so the history of sims/daily
shows the order too: git log -S'<list id>' -- data/sims/predictions.jsonl data/sims/games.jsonl

**Kept apart.** Nothing here decides which commanders are picked, built, played or passed (the calls do count as the lab's Claude
use, like a build's). No other script reads the file (predict_check.py checks that), and nobody, the lab's session included,
should read the chances before Dec 31.

**A failed call costs nothing:** it is logged, and the build and the games go on. The list is asked about again at the end of the
build step and beside the next games, until it plays or has failed TRIES times. A list without a prediction in time is left out of
the score, which says how many there are.

How score works, written down before the first prediction:
- It takes every list whose prediction came before the run of its first game started, and that has at least strength.FLOOR games.
- The truth is never known for sure, only the games are. So a prediction is scored by how likely it made them: from the games
  comes how many times likelier they are if the list is at precon level than if it isn't (`odds`: strength.fit's chance against the
  chance it gives a new deck of ours). A prediction p made them p * odds + (1 - p) likely, up to a factor that is the same for every
  predictor. Scoring against the games' chance itself would be unfair to a good judge: with few games that chance still leans on
  the lab's own starting guess.
- Claude is better than a guess if it beats always saying one and the same chance, the one that fits these games best (so a guess
  that already knows how the week went), and the 90% range of the difference (redrawing the lists) stays above 0.
- Beside it: the same against the lab's own starting guess, and, on the lists the games have settled (strength.PROVEN or
  strength.GIVE_UP, a group that leaves out the close ones), right or wrong and how often Claude put the stronger of two higher.
It needs no Forge and no card data: the games, data/sims/rankings.json (which decks are precons) and the explore history.

**Corrected chances (Dec 31, 2026).** On the 571 December lists Claude put decks in the right order but said 69% on average where about
50% were at precon level. corrected() turns what it said into a chance that fits: 50% becomes 14%, 70% 47% and 80% 71%. It never
changes the order. Its two numbers come from all 571 lists, the undecided ones too, each weighed by how much its games say. On lists left out
of the fit, a group's chance was off by 1 to 3 points on average, which is within the noise, against 20 for what Claude said.

The fresh test, written down before the first January list:
- It takes the first FRESH_LISTS lists predicted from FRESH on that can play, whatever their results. Left out and counted: lists asked with
  another prompt or answered by another model than in December (the correction isn't about those), predicted too late, broken or
  holding a combo, and second builds of commanders the lab had given up on.
- It is judged on the games up to FRESH_DAYS days after the last of them reached strength.FLOOR games, so it says the same whenever it runs.
- They go into three equal groups by corrected chance. The correction holds if a group's average chance is within FRESH_GAP of the share
  its games show, on average over the three. In simulation that passes 96% of the time if the correction is right, about 70% if it is 7
  points too high, 12% if 14 points, and never with what Claude said: a pass rules out a big error, not a small one.
- Nothing is fitted again before that. January's decks are all built as a third of December's were ("today", split.py).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feedback  # noqa: E402
import openbuild  # noqa: E402
import sim  # noqa: E402
import strength  # noqa: E402
import usage  # noqa: E402

LOG = sim.SIMS / "predictions.jsonl"
MODEL = "opus"     # judging a whole list is harder than the builder's own calls, and it is one call a deck
WORKERS = 4        # calls at once
TIMEOUT = 180      # seconds for one call, and the longest finish() may take: the next games wait for it
TRIES = 6          # failed calls for one list before we leave it out
OPENS = "2026-12-31"  # nobody looks at the chances before this day
DRAWS = 1000       # for the range of the difference
CORRECTION = (-1.082, 1.178)  # corrected(): fitted on the 571 lists of Dec 25 to 31 (sims/daily at 9627deaa)
FRESH = "2027-01-01"  # lists predicted from here on test the correction. score() stops before them
FRESH_LISTS = 200  # how many it takes: about two weeks of new commanders
FRESH_DAYS = 3     # days of games after the last of them has strength.FLOOR
FITTED = "a38ce1e1"  # the version() that was asked in December
FRESH_GAP = 0.10   # how far off a group may be, on average, for the correction to hold
GROUP = 10         # lists in a group before the report says what share of them is at precon level

PROMPT = """You judge a Commander (EDH) deck on sight, before it has played a game.

The question: how likely is this deck to be at least as strong as the median Commander precon?

- The yardstick is 50 preconstructed Commander decks sold by Wizards of the Coast from 2022 to 2026, as they come out of the box.
  The median precon is the one in the middle of those 50 by strength.
- Strength is how often a deck wins 4-player Commander games against a mix of those precons and other decks like the one below. A
  computer (the AI of Forge, an open-source rules engine) plays every seat, this deck's too. It plays cards one at a time on their
  merits, attacks and blocks sensibly, and doesn't plan long combos or politics.

Weigh what you'd weigh as an expert: mana and curve, ramp, card draw, removal, what the commander adds and how soon, how the cards
work together, how the deck wins, and how well it does without careful piloting. Judge the list as it is, not the commander's name.

Commander:
{commander}

The other cards (count, name | cost | type | power/toughness | text):
{cards}

"chance" is a whole number from 1 to 99: your chance in percent that this deck is at or above the median precon. Make it one you
would bet on: of the decks you give 70, about 70 in 100 should be. Use the whole range when the list calls for it.

Return only JSON, in this order: {{"for": "<its main strengths, one sentence>", "against": "<its main weaknesses, one sentence>", "chance": <1-99>}}"""


def version() -> str:
    """Changes with any change to the wording of what Claude is asked."""
    return hashlib.sha256(f"{feedback.SYSTEM}\n{PROMPT}".encode()).hexdigest()[:8]


def rows() -> list[dict]:
    return usage.read_lines(LOG, "at", "id", "version")


def said(rs: list[dict]) -> dict[str, dict]:
    """List id -> its prediction: the first one that worked."""
    out: dict[str, dict] = {}
    for r in sorted(rs, key=lambda r: r["at"]):
        if "chance" in r:
            out.setdefault(r["id"], r)
    return out


def history() -> list[dict]:
    """The explore builds under the current rule, without the plain controls."""
    decks = json.loads(sim.EXPLORE_HISTORY.read_text()).get("decks", {}) if sim.EXPLORE_HISTORY.exists() else {}
    return [v for v in decks.values() if v.get("rule") == openbuild.RULE and v.get("kind") == "ours"]


def due(builds: list[dict], rs: list[dict], played: set[str]) -> list[dict]:
    """The lists to ask about: ours, able to play, without a game, a prediction or TRIES failures."""
    have, failed = said(rs), [r["id"] for r in rs if "error" in r]
    return [v for v in builds if v["stage"] != "archived" and not v.get("combos") and v["id"] not in played and v["id"] not in have
            and failed.count(v["id"]) < TRIES]


# ---------- asking ----------

def line(c) -> str:
    num = lambda x: "*" if x is None else f"{x:g}"  # noqa: E731
    size = f"{num(c.power)}/{num(c.toughness)}" if "Creature" in c.type_line else "-"
    return f"{c.name} | {c.mana_cost or '-'} | {c.type_line} | {size} | {' '.join((c.text or '').split())}"


def prompt(cb, deck: dict) -> str:
    """The list and the printed cards. Nothing the builder says about them (roles, plan, reasons), so the judge isn't led."""
    def card(name: str):
        if not (c := cb.find(name)):
            raise RuntimeError(f"no card data for {name}")
        return c

    names = deck["commander"]["name"].split(" + ")
    rest = sorted((c["name"], c.get("qty") or 1) for c in deck["cards"] if c["name"] not in names)
    return PROMPT.format(commander="\n".join(line(card(n)) for n in names), cards="\n".join(f"{q} {line(card(n))}" for n, q in rest))


def ask(cb, v: dict, timeout: float = TIMEOUT) -> dict:
    """One call. The row to log, whatever happens."""
    row = {"id": v["id"], "commander": v["commander"], "built": v["built"], "version": version()}
    usage.last.row = {}
    try:
        if os.environ.get("TRANSMUTE_NO_API") != "1":  # explore.py sets it
            raise RuntimeError("only with the API turned off")
        text = prompt(cb, json.loads((sim.EXPLORE_DECKS / f"{v['slug']}.json").read_text()))
        row["prompt"] = hashlib.sha256(text.encode()).hexdigest()
        got = feedback.run_claude(text, model=MODEL, timeout=timeout)
        chance = got.get("chance")
        if type(chance) is not int or not 1 <= chance <= 99:
            raise RuntimeError(f"no whole chance from 1 to 99 in the answer ({type(chance).__name__})")  # never the number: this is logged
        row |= {"chance": round(chance / 100, 3), "for": str(got.get("for") or "")[:300], "against": str(got.get("against") or "")[:300]}
    except Exception as e:  # noqa: BLE001  (the build and the games go on)
        row["error"] = f"{type(e).__name__}: {e}"[:200]
    call = usage.last.row
    return {"at": usage.now(), **row, "model": call.get("ran") or MODEL, **({"cost": call["cost"]} if call.get("cost") else {})}


BESIDE = ThreadPoolExecutor(1)  # one round at a time, so no list is asked about twice at once
now = {"until": math.inf, "asked": set()}  # this process: when the games may wait no longer, and the lists it has asked about


def new_lists(cb=None, log=print, again: bool = True):
    """Ask once about every list that is due (without `again`, only those this process hasn't asked about). Never raises: a
    prediction must not cost a build or a game."""
    try:
        todo = [v for v in due(history(), rows(), {s for g in sim.games() for s in g["seats"]}) if again or v["id"] not in now["asked"]]
        if todo and cb is None:
            import cardbase
            cb = cardbase.load()

        def one(v):
            left = min(TIMEOUT, now["until"] - time.time())
            if left < 20:  # too late for this step: it isn't a failure
                return None
            now["asked"].add(v["id"])
            return ask(cb, v, left)

        with ThreadPoolExecutor(WORKERS) as ex:
            for r in filter(None, ex.map(one, todo)):
                LOG.parent.mkdir(parents=True, exist_ok=True)
                with open(LOG, "a") as f:
                    f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
                # Without the chance: the lab's session reads this log.
                log(f"predict: {r['commander']}: " + (f"failed ({r['error'][:100]})" if "error" in r else "saved"))
    except (Exception, SystemExit) as e:  # noqa: BLE001
        log(f"predict: skipped ({type(e).__name__}: {e})")


def soon(cb=None, log=print):
    """Ask about the newest list beside whatever comes next, so builds don't wait for it."""
    BESIDE.submit(new_lists, cb, log, False)


def finish(log=print):
    """Wait for the predictions under way, then ask once more about any list without one, all within TIMEOUT seconds."""
    now["until"] = time.time() + TIMEOUT
    BESIDE.submit(new_lists, None, log).result()


# ---------- scoring ----------

def first_run(gs: list[dict]) -> dict[str, str]:
    """List id -> when the run with its first game started, written like a prediction's "at"."""
    out: dict[str, str] = {}
    for g in gs:
        r = g["run"]
        at = f"{r[:4]}-{r[4:6]}-{r[6:8]}T{r[9:11]}:{r[11:13]}:{r[13:15]}"
        for s in g["seats"]:
            out[s] = min(out.get(s, at), at)
    return out


def odds(truth: float, start: float) -> float:
    """How many times likelier a list's games are if it is at precon level than if it isn't: what they did to the odds."""
    truth = min(max(truth, 1e-6), 1 - 1e-6)
    return truth / (1 - truth) / (start / (1 - start))


def fits(p: float, o: float) -> float:
    """How well the chance p foretold games with these odds. The difference between two predictors is in log units."""
    return math.log(p * o + 1 - p)


def share(os_: list[float]) -> float:
    """The one chance that, said about every list, fits their games best: the share of them at precon level."""
    lo, hi = 0.001, 0.999
    for _ in range(20):  # the slope falls all the way, so halve towards where it is 0
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if sum((o - 1) / (mid * o + 1 - mid) for o in os_) > 0 else (lo, mid)
    return (lo + hi) / 2


def better(pairs: list[tuple[float, float]]) -> tuple[float, float, float]:
    """How much better (said, odds) pairs foretold the games than always saying their real share, per list, with its 90% range."""
    def gain(xs):
        same = share([o for _, o in xs])
        return sum(fits(p, o) - fits(same, o) for p, o in xs) / len(xs)

    rng = random.Random(0)
    draws = sorted(gain(rng.choices(pairs, k=len(pairs))) for _ in range(DRAWS))
    return gain(pairs), draws[round(0.05 * DRAWS)], draws[round(0.95 * DRAWS) - 1]


def order(strong: list[float], weak: list[float]) -> float | None:
    """How often Claude gave a strong list a higher chance than a weak one. A tie is half."""
    return sum((p > q) + (p == q) / 2 for p in strong for q in weak) / (len(strong) * len(weak)) if strong and weak else None


def corrected(p: float) -> float:
    """The chance that a list is at precon level when Claude says p."""
    a, b = CORRECTION
    return strength.phi(a + b * math.log(p / (1 - p)))


def level_share(lists: list[dict], start: tuple[float, float]) -> float:
    """The share of these lists at precon level, from their games alone. Adding up the lab's chances would lean on its starting guess (`start`:
    mean and spread) for a list with few games. So that guess is taken out of each list's strength again, and the group gets the mean
    and spread that fit best. A list still undecided counts too, for as much as its games say."""
    m0, s0 = start
    seen = []
    for x in lists:
        w = max(1 / x["sd"] ** 2 - 1 / s0 ** 2, 1e-3)  # what the games add
        seen.append(((x["edge"] / x["sd"] ** 2 - m0 / s0 ** 2) / w, 1 / w))
    best = max((sum(-math.log(v + t * t) - (y - m) ** 2 / (v + t * t) for y, v in seen), m / t)
               for m in [i / 20 for i in range(-50, 51)] for t in [i / 10 for i in range(1, 16)])
    return strength.phi(best[1])


def holds(lists: list[dict], start: tuple[float, float]) -> tuple[list[tuple[int, float, float, float]], float]:
    """Three equal groups by corrected chance: (lists, said, corrected, the games' share) of each, and the average gap of the last two."""
    xs = sorted(lists, key=lambda x: (x["said"], x["id"]))
    n = len(xs)
    parts = [xs[n * i // 3:n * (i + 1) // 3] for i in range(3)]
    mean = lambda v: sum(v) / len(v)  # noqa: E731
    out = [(len(g), mean([x["said"] for x in g]), mean([corrected(x["said"]) for x in g]), level_share(g, start)) for g in parts]
    return out, mean([abs(c - t) for _, _, c, t in out])


def compare(rs: list[dict], builds: list[dict], gs: list[dict], precons: set[str], ours: set[str] = frozenset()) -> dict:
    """The lists that count for the score, and the ones left out, by reason. Only games with the strong AI, like the count."""
    have, first = said(rs), first_run(gs)
    gs = [g for g in gs if g.get("mc")]
    mine = {s for g in gs for s in g["seats"] if s.startswith("explore-")} | set(have) | set(ours)
    st = strength.fit(gs, mine | {"(new)"}, precons, also=[*have, "(new)"])
    late = {k for k, r in have.items() if k in first and first[k] <= r["at"]}
    few = {k for k in have if k not in late and st[k]["games"] < strength.FLOOR}
    new = st["(new)"]["chance"]
    return {"new": new, "start": (st["(new)"]["edge"], st["(new)"]["sd"]), "late": sorted(late), "few": sorted(few), "none": [v["id"] for v in missed(rs, builds, first)],
            "lists": [{**have[k], "said": have[k]["chance"], "truth": st[k]["chance"], "odds": odds(st[k]["chance"], new), "games": st[k]["games"],
                       "edge": st[k]["edge"], "sd": st[k]["sd"]}
                      for k in have if k not in late | few]}


def missed(rs: list[dict], builds: list[dict], first: dict[str, str]) -> list[dict]:
    """The lists without a prediction that should have had one: able to play, and no game before the predictions began."""
    since = min((r["at"] for r in rs), default="9999")
    return [v for v in builds if v["built"] >= since[:10] and v["stage"] != "archived" and not v.get("combos") and v["id"] not in said(rs)
            and first.get(v["id"], "9999") > since]


def report(c: dict) -> list[str]:
    xs, pairs = c["lists"], [(x["said"], x["odds"]) for x in c["lists"]]
    out = [f"{len(xs)} lists scored. Left out: {len(c['few'])} with under {strength.FLOOR} games, {len(c['late'])} predicted too late, "
           f"{len(c['none'])} built since the first prediction without one."]
    if len(xs) < 2:
        return [*out, "Too few to compare."]
    rate = share([o for _, o in pairs])
    gain, low, high = better(pairs)
    lab = sum(fits(p, o) - fits(c["new"], o) for p, o in pairs) / len(xs)
    out += [f"At precon level, by the games: about {rate:.0%} of them. Claude said {sum(p for p, _ in pairs) / len(xs):.0%} on average.", "",
            f"Claude's chances made each list's games {math.exp(gain):.2f} times as likely as always saying {rate:.0%} would (90% range "
            f"{math.exp(low):.2f} to {math.exp(high):.2f}; 1 is no better): "
            + ("Claude can judge a deck on sight better than a guess." if low > 0 else "not shown to be better than a guess."),
            f"Against always saying {c['new']:.0%}, the lab's own starting guess: {math.exp(lab):.2f} times."]
    strong = [x["said"] for x in xs if x["truth"] >= strength.PROVEN]
    weak = [x["said"] for x in xs if x["truth"] < strength.GIVE_UP]
    if n := len(strong) + len(weak):
        out.append(f"Settled by the games: {n}, {len(strong)} at precon level. Claude leaned the right way on {sum(p >= 0.5 for p in strong) + sum(p < 0.5 for p in weak)}; "
                   f"always saying the commoner answer gets {max(len(strong), len(weak))}.")
    if (o := order(strong, weak)) is not None:
        out.append(f"Of a settled strong list and a settled weak one, Claude put the strong one higher {o:.0%} of the time (50% is a coin flip).")
    out += ["", "What Claude said, and the share at precon level by the games:"]
    for lo, hi in ((0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1)):
        if part := [(p, o) for p, o in pairs if lo <= p < hi]:
            says = f"games about {share([o for _, o in part]):.0%}" if len(part) >= GROUP else "too few to say"
            out.append(f"  {lo:.0%} to {hi:.0%}: {len(part)} lists, said {sum(p for p, _ in part) / len(part):.0%}, {says}")
    return out


def judged(rs: list[dict], gs: list[dict]) -> dict:
    """compare() on the lab's own files."""
    d = json.loads(sim.RANKINGS.read_text())
    of = lambda *kinds: {x["id"] for x in d["decks"] if x["kind"] in kinds}  # noqa: E731
    return compare(rs, history(), gs, of("precon"), of("ours", "previous", "explore"))


def fresh_lists(rs: list[dict], builds: list[dict], gs: list[dict], combos: dict) -> tuple[list[dict], Counter]:
    """The lists the fresh test takes, and why the others from January were left out. Never by how they did."""
    model = Counter(r.get("model") for r in rs if r["at"] < FRESH and r["version"] == FITTED and "chance" in r).most_common(1)
    of, first, out, why = {v["id"]: v for v in builds}, first_run(gs), [], Counter()
    for k, r in said([r for r in rs if r["at"] >= FRESH]).items():
        v = of.get(k)
        if r["version"] != FITTED or not model or r.get("model") != model[0][0]:
            why["asked another way or answered by another model"] += 1
        elif k in first and first[k] <= r["at"]:
            why["predicted too late"] += 1
        elif not v or v["stage"] == "archived" or v.get("combos") or combos.get(k):
            why["can't play"] += 1
        elif v.get("retry"):
            why["second builds"] += 1
        else:
            out.append(r)
    return out[:FRESH_LISTS], why


def cut_off(ids: set[str], gs: list[dict]) -> str | None:
    """Until when games count: FRESH_DAYS after the last of these lists had strength.FLOOR of them. None if that is still to come."""
    left, last = {k: strength.FLOOR for k in ids}, None
    for g in sorted(gs, key=lambda g: g["at"]):
        for s in g["seats"]:
            if left.get(s):
                left[s] -= 1
                last = g["at"] if not left[s] else last
    if any(left.values()) or not last:
        return None
    end = (datetime.fromisoformat(last) + timedelta(days=FRESH_DAYS)).isoformat(timespec="seconds")
    return end if usage.now() >= end else None


def fresh():
    gs = [g for g in sim.games() if g.get("mc")]
    rs, why = fresh_lists(rows(), history(), gs, sim.combos())
    others = f"Left out: {', '.join(f'{n} {w}' for w, n in why.items()) or 'none'}."
    end = cut_off({r["id"] for r in rs}, gs) if len(rs) == FRESH_LISTS else None
    if not end:
        raise SystemExit(f"{len(rs)} of {FRESH_LISTS} lists so far. {others} The test opens {FRESH_DAYS} days after the last of them has {strength.FLOOR} games.")
    c = judged(rs, [g for g in gs if g["at"] <= end])
    parts, gap = holds(c["lists"], c["start"])
    print(f"The first {len(c['lists'])} lists from {FRESH} on, by their games up to {end}. {others}")
    for n, p, q, t in parts:
        print(f"  {n} lists: Claude said {p:.0%}, corrected {q:.0%}, games about {t:.0%}")
    print(f"Average gap {100 * gap:.0f} points (at most {100 * FRESH_GAP:.0f}): the correction " + ("holds." if gap <= FRESH_GAP else "doesn't hold."))


def score():
    if usage.now() < OPENS:
        raise SystemExit(f"The predictions stay closed until {OPENS}, so that nothing the lab does can lean on them.")
    c = judged([r for r in rows() if r["at"] < FRESH], sim.games())  # the lists after that are for fresh()
    c["none"] = [v["id"] for v in history() if v["id"] in c["none"] and v["built"] < FRESH]
    print("\n".join(report(c)))
    asked = sorted({(x["version"], x["model"]) for x in c["lists"]})
    for v, m in asked if len(asked) > 1 else []:  # the prompt or the model changed on the way
        print(f"\n== Only prompt {v}, answered by {m}")
        print("\n".join(report({**c, "lists": [x for x in c["lists"] if (x["version"], x["model"]) == (v, m)]})))
    print("\nList by list (said, games say, games played):")
    for x in sorted(c["lists"], key=lambda x: -x["said"]):
        print(f"  {x['said']:4.0%} {x['truth']:4.0%} {x['games']:4d}  {x['commander']}")


def status():
    """Counts and cost only, never a chance."""
    rs = rows()
    have, first = said(rs), first_run(sim.games())
    late = sum(k in first and first[k] <= r["at"] for k, r in have.items())
    cost = [r["cost"] for r in rs if "cost" in r]
    print(f"{len(have)} lists predicted ({late} too late to count), {sum('error' in r for r in rs)} failed calls.")
    if cost:
        print(f"A call uses ${sum(cost) / len(cost):.3f} of Claude at list prices on average, ${sum(cost):.2f} so far. Nothing is paid: the plan covers it.")
    if none := missed(rs, history(), first):
        print(f"Without a prediction: {', '.join(v['commander'] for v in none)}")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("status", "score", "fresh"):
        raise SystemExit(__doc__)
    {"status": status, "score": score, "fresh": fresh}[sys.argv[1]]()
