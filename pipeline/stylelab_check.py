"""Offline checks for the playstyle tests (stylelab.py) and the 2027 game budget (budget.py): the clock before and after the start, the
draws, the checks on a deck, a whole round with made-up decks and games, a pause, and what may never touch the count of commanders.
No Claude calls, no card data, no Forge."""
import inspect
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import budget  # noqa: E402
import cardbase  # noqa: E402
import cardfit  # noqa: E402
import explore  # noqa: E402
import openbuild  # noqa: E402
import plan as plans  # noqa: E402
import playstyle  # noqa: E402
import recap  # noqa: E402
import shells  # noqa: E402
import shift  # noqa: E402
import sim  # noqa: E402
import split  # noqa: E402
import strength  # noqa: E402
import stylelab as sl  # noqa: E402
import usage  # noqa: E402

fails = []
ROOT = Path(__file__).resolve().parent.parent
REAL_BUILD = openbuild.build
file = json.loads(budget.FILE.read_text())
START = budget.instant(file["starts"])
BEFORE, AFTER = START - 1, START
quiet = lambda *a, **k: None  # noqa: E731


def check(what, ok):
    if not ok:
        fails.append(what)
        print("FAIL", what)


@contextmanager
def swap(where, **new):
    """Other values for a module's names, inside this block only."""
    old = {k: getattr(where, k) for k in new}
    for k, v in new.items():
        setattr(where, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(where, k, v)


@contextmanager
def clock(at):
    """The time everywhere, as a UTC machine like the lab's reads it."""
    real = time.strftime
    with swap(time, time=lambda: at, strftime=lambda f, t=None: real(f, time.gmtime(at) if t is None else t)):
        yield


def card(name, kind="Creature", tags=()):
    return cardbase.Card(oid=name, name=name, ci="G", type_line=kind, mana_cost="", cmc=2.0, text="", rank=100, usd=1.0, image=None, set="", number="", layout="normal",
                         is_land="Land" in kind, mdfc_land=False, basic=False, can_command=False, game_changer=False, tags=frozenset(tags), rolled=frozenset(tags), roles=(),
                         power=2, toughness=2)


# ---------- the clock and the budget ----------

check("it starts at 05:00 UTC", datetime.fromtimestamp(START, timezone.utc).isoformat() == "2027-01-01T05:00:00+00:00")
for at, want in ((BEFORE, (False, False)), (AFTER, (True, False)), (START + 34 * 3600 - 1, (True, False)), (START + 34 * 3600, (True, True)), (START + 34.5 * 3600, (True, False))):
    with clock(at):
        check("the start, and a pause", (budget.started(), bool(budget.paused())) == want)
check("the shares make one", abs(sum(file["share"].values()) - 1) < 1e-9 and set(file["share"]) == {"lessons", "playstyles", "new_commanders", "rebuilds"})
check("the lessons keep their share and the games a day", file["games_a_day"] == 3400 and file["share"]["lessons"] == 0.55)
with clock(BEFORE):
    check("before: 40 new commanders a day, or what the shift asks for", (explore.a_day(), explore.a_day(7), explore.a_day(0)) == (40, 7, 0))
    check("before: no playstyle tests, and the log says why", "start at 2027-01-01" in (sl.waits() or "") and sl.turn() == "lab" and sl.build(log=quiet) == [])
    check("before: rebuilds would take the turns they have today", explore.quota(explore.a_day(40), 1, {"attempts": []}) == (40, 1))
with clock(AFTER):
    check("after: 15 a day, from the file, and 0 still turns builds off", (explore.a_day(40), explore.a_day(), explore.a_day(0)) == (15, 15, 0))
    check("a number someone asks for by hand is kept", explore.a_day(5) == 5)
    check("after: playstyle tests are on", sl.waits() is None)
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "b.json"
        f.write_text(json.dumps({**file, "decks_a_day": {"new_commanders": 25, "playstyles": 0}}))
        with swap(budget, FILE=f):
            check("one setting changes the number of new commanders", explore.a_day(40) == 25)
            check("and 0 playstyle decks turn the tests off", "no share" in sl.waits() and sl.turn() == "lab")

with clock(START + 33.6 * 3600):
    check("nothing new starts in the half hour before a pause", "soon" in sl.waits() and sl.turn() == "lab" and sl.build(log=quiet) == [] and round(budget.hours_left(), 1) == 0.4)
with clock(START + 40 * 3600):
    check("and without one ahead, nothing is cut short", budget.hours_left() > 1e5)
with swap(sl, ask=lambda text: {"picks": [{"style": " Blink "}, {"style": playstyle.CATALOG["stompy"]["label"]}, {"style": "Nonsense"}]}):
    check("Claude may write a playstyle as it likes", sl.pick(SimpleNamespace(find=lambda n: SimpleNamespace(name=n, ci="", type_line="", text="")), "X", {})[0] == ["blink", "stompy"])

# explore.build itself: how many it asks for today, given how many it has made. The day is UTC, so a shift that runs over the start changes at once.
asked = []


def ask_for(at, made):
    asked.clear()
    with clock(at), swap(explore, load=lambda: {"decks": {}, "events": [], "attempts": [{"commander": f"C{i}", "date": explore.today(), "rule": openbuild.RULE, "ok": True} for i in range(made)]},
                         pick=lambda n, h, cb, log, new: asked.append((n, new)) or []), swap(usage, paused=lambda: None), \
            swap(cardbase, load=lambda: None), swap(sim, precon_cards=lambda: {}):
        explore.build(40, 1, quiet)
    return asked[0] if asked else None


check("before: builds as today", ask_for(BEFORE, 0) == (1, 40) and ask_for(BEFORE, 39) == (1, 1) and ask_for(BEFORE, 40) is None)
check("after: 15, counting those made since midnight UTC", ask_for(AFTER, 0) == (1, 15) and ask_for(AFTER, 14) == (1, 1) and ask_for(AFTER, 15) is None)
with swap(explore, IMPROVED=[{"name": "x", "from": "2027-01-01", "way": "draw", "proof": ""}], pick_new=lambda n, h, cb=None, log=None: [{"commander": f"N{i}"} for i in range(n)],
          failed=lambda h, log=None: [{"commander": f"F{i}", "retry": 1} for i in range(10)]):
    with clock(AFTER):
        check("after: rebuilds still get their 10 a day beside 15 new ones", sum("retry" in r for r in explore.pick(25, {"attempts": []}, new=15)) == 10)
    with clock(datetime(2027, 1, 1, 1, tzinfo=timezone.utc).timestamp()):
        check("before: one in five", [i for i, r in enumerate(explore.pick(50, {"attempts": []}, new=40)) if "retry" in r] == list(range(4, 50, 5)))

# ---------- the builder: nothing changes without a playstyle ----------

calls = []
base = SimpleNamespace(find=lambda n: SimpleNamespace(name=n, ci="G", rank=1))
with swap(openbuild, open_base=lambda *a: (base, base, []), two_card_combos=lambda *a: [], finish_up=lambda d, c, k: d), \
        swap(plans, get=lambda cb, cmd, **k: calls.append(("plan", k)) or {"posture": "midrange"}, ensure_posture=lambda c, g, ps=None: calls.append(("posture", ps)) or g, narrow=lambda cb, ci, g: g), \
        swap(cardfit, rate=lambda cb, cmd, g, p, key=None, **k: calls.append(("rate", key)) or {}, candidates=lambda *a: []), \
        swap(shells, with_fit=lambda *a, **k: {}, build_for=lambda n, **k: calls.append(("build", k["playstyle"])) or {"cards": [], "slug": n}):
    REAL_BUILD(None, "X", set(), {})
    check("without a playstyle the builder asks for none", calls == [("plan", {"ps": None}), ("posture", None), ("rate", None), ("build", None)])
    calls.clear()
    REAL_BUILD(None, "X", set(), {}, ps={"key": "wheels"})
    check("with one, every step gets it", [c[1] for c in calls] == [{"ps": {"key": "wheels"}}, {"key": "wheels"}, "wheels", {"key": "wheels"}])

# ---------- who gets which ----------

check("the playstyles are the site's", sorted(sl.STYLES) == sorted(playstyle.CATALOG))
check("a draw never changes", sl.order("The Ur-Dragon")[:4] == ["counters", "treasure", "poison", "enchantress"] and sl.order("Pantlaza, Sun-Favored")[0] == "wheels"
      and all(sorted(sl.order(f"C{i}")) == sorted(sl.STYLES) for i in range(5)))
firsts = {sl.order(f"C{i}")[0] for i in range(300)}
check("and spreads over all of them", len(firsts) == len(sl.STYLES))
t = {"commander": "The Ur-Dragon", "picks": ["treasure", "blink", "goad"], "slots": {}}
check("Claude's picks in its order", sl.next_style(t, "first") == "treasure")
t["errors"] = [{"slot": "first", "style": "treasure", "day": sl.today()}]
check("a slot whose build failed today waits for tomorrow", sl.next_style(t, "first") is None and sl.next_style(t, "second") == "blink")
t["errors"] = []
t["slots"] = {"first": {"slug": "a", "tried": [{"style": "treasure", "why": ""}]}, "second": {"tried": [{"style": "blink", "why": "too close"}]}}
check("a slot that is filled is done; one that isn't takes the next", sl.next_style(t, "first") is None and sl.next_style(t, "second") == "goad")
t["slots"]["drawn"] = {"tried": [{"style": "counters", "why": "too close"}]}
check("the draw skips what was tried for another slot", sl.next_style(t, "drawn") == "poison")
t["slots"]["drawn"]["tried"] += [{"style": s, "why": "too close"} for s in ("poison", "enchantress")]
check("three tries, then a slot stays empty", sl.next_style(t, "drawn") is None)
h = {"decks": {n: {"id": n, "commander": n, "kind": "ours", "rule": openbuild.RULE, "stage": "field", "list": lst, "ordinal": o} for n, lst, o in
               [("late", explore.LED, 90), ("old", explore.PLAYED, 1), ("first", explore.LED, 2), ("weak", explore.LED, 1), ("done", explore.LED, 3)]}}
ranked = [{"id": n, "commander": n, "chance": .95, "status": "playing" if n == "weak" else "counted"} for n in h["decks"]]
check("only commanders that count, the ones that lead the most decks first", [r["commander"] for r in sl.candidates(h, ranked, {"done"})] == ["first", "late", "old"])

# ---------- is it another deck? ----------

every = {c.name: c for c in [card(f"{k}{i}", "Land" if k == "Land" else "Creature", (k,)) for k in (*sl.STYLES, "own", "staple", "Land") for i in range(80)]}
cb = SimpleNamespace(cards=every, find=lambda n: every.get(n) or (SimpleNamespace(name=n, ci="G", type_line="Legendary Creature", text="") if n in COMMANDERS else None))
COMMANDERS = [f"Hero {i}" for i in range(4)]


def deck(name, parts, plan_tag=None, target=30):
    """A made-up list of 62 nonland cards (tag -> how many) and 37 lands."""
    cards = [{"name": f"{k}{i}", "type": "Creature", "role": "theme"} for k, n in parts.items() for i in range(n)]
    cards += [{"name": f"Land{i}", "type": "Land", "role": "land"} for i in range(99 - len(cards))]
    have = sum(c["name"].startswith(plan_tag or "own") for c in cards)
    return {"commander": {"name": name}, "cards": cards, "valid": True, "combos": [], "slug": f"{re.sub('[^a-z0-9]+', '-', name.lower())}{f'--{plan_tag}' if plan_tag else ''}",
            "playstyle_label": plan_tag and playstyle.CATALOG[plan_tag]["label"], "plan": {"line": "A plan.", "steps": [{"label": "Core", "have": have, "target": target}]}}


a, b = deck("Hero 0", {"own": 40, "staple": 22}), deck("Hero 0", {"wheels": 40, "staple": 20}, "wheels")
check("shared: nonland cards only", sl.share(b, a) == 20 / 60 and len(sl.nonland(a)) == 62)
with swap(sl, recognised=lambda cb, d: ["blink", "wheels"]):
    check("exactly a third is too much", sl.problem(cb, b, "wheels", "Wheels", [("the deck that works", a)])[0].startswith("It shares 33%"))
    b = deck("Hero 0", {"wheels": 42, "staple": 20}, "wheels")
    check("just under it passes, recognised second", sl.problem(cb, b, "wheels", "Wheels", [("the deck that works", a)]) == ("", {"shared": 0.32, "core": 1.0, "read_as": ["blink", "wheels"]}))
    check("too close to a sister is out too", "its Blink deck" in sl.problem(cb, b, "wheels", "Wheels", [("the deck that works", a), ("its Blink deck", b)])[0])
    check("a thin core is out", "only 60%" in sl.problem(cb, deck("Hero 0", {"wheels": 18, "goad": 44}, "wheels"), "wheels", "Wheels", [("the deck that works", a)])[0])
with swap(sl, recognised=lambda cb, d: ["typal", "goad"]):
    check("and so is one that nobody would recognise", "took it for a typal deck, not a Wheels one" in sl.problem(cb, b, "wheels", "Wheels", [("the deck that works", a)])[0])
seen = []
with swap(sl, ask=lambda text: seen.append(text) or {"first": "Wheels", "second": "x"}):
    check("the reader answers with a playstyle", sl.recognised(cb, b) == ["wheels", "x"])
check("and sees neither the commander, the lands nor the plan", "Hero" not in seen[0] and "Land0" not in seen[0] and "A plan." not in seen[0] and "wheels3 |" in seen[0])
want = {"steps": [{"match": {"tags": ["own"]}, "target": 20}, {"match": {"tags": ["wheels"]}, "target": 20}]}
check("a plan the working deck half fills", sl.holds(cb, want, a) == 0.5 and sl.holds(cb, {"steps": want["steps"][1:]}, a) == 0)

# ---------- a whole round, with made-up decks and games ----------

rng = random.Random(7)
POWER = {}
order, tried = [], []


def fake_plan(cb, cmd, ps=None, instruction=None, **k):
    order.append((cmd.name, ps["key"], plans.WAY, bool(instruction)))
    if down:
        return None
    return {"ps": ps["key"], "again": bool(instruction) or (cmd.name, ps["key"]) in tried, "steps": [{"label": "Core", "match": {"tags": ["own" if ps["key"] == same_as.get(cmd.name) else ps["key"]]}, "target": 30}]}


def fake_build(cb, name, names, precons, log, ps=None, **k):
    again = order[-1][3]
    if ps["key"] == close.get(name) and not again:  # too close at first, right after the rebuild
        return deck(name, {"own": 30, ps["key"]: 32}, ps["key"])
    return deck(name, {ps["key"]: 45, "staple": 17}, ps["key"])


def fake_ask(text):
    if "Rank the" in text:
        return {"picks": [{"style": s, "why": "fun"} for s in ("Made up", "treasure", "blink", "goad", "mill", "dice", "theft")]}
    top = max(sl.STYLES, key=lambda s: text.count(f"\n{s}"))
    return {"first": top, "second": "other"}


def fake_play(queues, meta, work, classes, timeout, mc, hours, games_file, errors_file, cards_file):
    todo = [q.split("|")[0] for q in sum(queues, [])]
    for gid in todo[:cut or None]:
        g = meta[gid]
        edge = [2.718 ** POWER.get(s.split("@")[0], 0.0) for s in g["seats"]]
        with open(games_file, "a") as f:
            f.write(json.dumps({**g, "winner": rng.choices(range(4), edge)[0], "at": usage.now(), "rounds": 9}) + "\n")
    return todo[cut:] if cut else []


def none_ended():
    """A run whose games all fail, with one more deck to test."""
    deck_ = {**json.loads(next((sl.DIR / "decks").iterdir()).read_text())}
    with swap(sim, play=lambda *a: []), swap(sl, seats=lambda: [sl.as_seat("new", deck_ | {"commander": {"name": "New"}})], report=quiet), clock(AFTER + 90 * 3600):
        return sl.play(20, None, 4)


down, cut, same_as, close = False, 0, {}, {}
with tempfile.TemporaryDirectory() as tmp:
    sims = Path(tmp) / "sims"
    (sims / "explore" / "decks").mkdir(parents=True)
    hist = {"decks": {}, "attempts": [], "events": []}
    lab_games, field = [], []
    for i in range(50):
        d = {"source": f"forge:p{i}", "id": f"Precon {i}@1", "commanders": [f"P{i}"], "missing": [], "main": [], "size": 100, "tags": []}
        field.append(d)
    for i, name in enumerate(COMMANDERS):
        d = deck(name, {"own": 40, "staple": 22})
        (sims / "explore" / "decks" / f"{d['slug']}.json").write_text(json.dumps(d))
        s = sl.as_seat(d["slug"], d) | {"size": 100, "tags": [], "checked": True, "price": 1}
        hist["decks"][d["slug"]] = {"slug": d["slug"], "id": s["id"], "commander": name, "ci": "G", "kind": "ours", "rule": openbuild.RULE, "stage": "field", "list": explore.LED, "ordinal": i + 1}
        field.append(s)
    (sims / "explore" / "history.json").write_text(json.dumps(hist))
    prec = [d["id"] for d in field if strength.is_precon(d)]
    for n in range(600):  # the four working decks are strong, but for the last
        ours = field[50 + n % 4]["id"]
        seats = rng.sample(prec, 3) + [ours]
        lab_games.append({"id": f"g{n}", "run": "r", "mc": True, "seats": seats, "winner": rng.choices(range(4), [1, 1, 1, 0.3 if n % 4 == 3 else 4])[0], "at": "2026-12-31T10:00:00", "order": "seats"})
    paused = [None]
    with swap(sl, DIR=sims / "playstyles", ask=fake_ask), \
            swap(sim, SIMS=sims, CACHE=Path(tmp) / "cache", ROOT=Path(tmp), EXPLORE_DECKS=sims / "explore" / "decks", pool=lambda: field, games=lambda mc=None: lab_games, forge_names=lambda: {n.lower() for n in [*every, *COMMANDERS]},
                 precon_cards=lambda: {}, check_forge_build=quiet, forge_build_id=lambda: "f", ai_version=lambda: "a", compile_harness=lambda: Path(tmp), patch_ai=lambda: [],
                 AI_CLASSES=Path(tmp), write_dck=lambda d, *a: Path(tmp) / f"{d['id'][:9]}.dck", play=fake_play), \
            swap(explore, HISTORY=sims / "explore" / "history.json"), swap(cardbase, load=lambda: cb), swap(usage, paused=lambda: paused[0]), \
            swap(plans, get=fake_plan, narrow=lambda cb, ci, g: g), swap(openbuild, build=fake_build, open_base=lambda *a: (cb, cb, [])), \
            swap(playstyle, resolve=lambda s, cb: {"key": s, "label": playstyle.CATALOG[s]["label"]}):
        with clock(BEFORE):
            check("before the start nothing is written", sl.build(3, quiet) == [] and sl.play(20, None, 2) == 0 and not sl.DIR.exists())
        with clock(AFTER):
            check("a working day: 15 decks", len(sum((sl.build(1, quiet) for _ in range(20)), [])) == 9)  # three commanders count, three decks each
            ts = sl.tests()
            check("the three that count, in order", list(ts) == COMMANDERS[:3])
            check("two that Claude picks and one that is drawn", all([s["style"] for s in t["slots"].values()][:2] == ["treasure", "blink"]
                  and t["slots"]["drawn"]["style"] == next(x for x in sl.order(c) if x not in ("treasure", "blink")) for c, t in ts.items()))
            check("built as today, from fresh plans", all(o[2] == split.WAYS["today"] for o in order))
            check("nothing reaches the lab's own files", json.loads(explore.HISTORY.read_text()) == hist and len(list(sim.EXPLORE_DECKS.iterdir())) == 4)
            for t in ts.values():
                POWER[next(d["id"] for d in sl.seats() if t["slots"]["drawn"]["slug"] in d["source"]).split("@")[0]] = 1.5
                POWER[next(d["id"] for d in sl.seats() if t["slots"]["first"]["slug"] in d["source"]).split("@")[0]] = -2.0
            check("a list's file carries its own mark, so two shifts' lists of one job never mix", all(len(d["source"].split("--")[-1]) == 6 for d in sl.seats()))
            check("their turn: 4 in 9 of this machine's games, the lab's own first", sl.turn() == "playstyles")
            turns = []
            count = {"playstyles": 0, "lab": 0}
            day = "2027-01-01T06:00:00"
            for _ in range(90):
                with swap(sl, games=lambda: [{"at": day}] * count["playstyles"]), swap(sim, games=lambda mc=None: [{"at": day}] * count["lab"]):
                    count[sl.turn()] += 20
            check("over a day they get their share", abs(count["playstyles"] / 1800 - 0.2 / 0.45) < 0.03)
            cut = 7
            check("a pause in the middle costs only the games not played", sl.play(20, None, 4) == 7 and len(sl.games()) == 7)
            cut = 0
        with clock(AFTER + 40 * 3600):  # the lab stood still for more than a day
            check("and it goes on where it was", sl.play(20, None, 4) == 20 and len(sl.games()) == 27 and sl.tests() == ts)
            tables = [g["seats"] for g in sl.games()]
            ids = {d["id"]: d["commanders"][0] for d in sl.seats()}
            check("one to three of ours at a table, a precon, and no commander twice", all(1 <= sum(s in ids for s in x) <= 3 and sum(s in prec for s in x) >= 1
                  and len({ids.get(s, s) for s in x}) == 4 for x in tables))
            sets = 0
            while sl.unfinished() and sets < 200:
                sets += 1
                with clock(AFTER + 40 * 3600 + 60 * sets):
                    sl.play(20, None, 4)
            check(f"every deck is decided in the end ({sets} sets)", not sl.unfinished() and sl.turn() == "lab" and sl.play(20, None, 4) == 0)
            check("a run that records nothing says so", none_ended() is None)
            r = sl.read("results.json", {})
            by = {(v["commander"], v["slot"]): v for v in r["decks"].values()}
            check("strong ones count, weak ones are given up", all(by[c, "drawn"]["status"] == "counted" and by[c, "first"]["status"] == "given up" for c in COMMANDERS[:3]))
            check("the drawn ones come first", [v["slot"] for v in sl.worked(r)][:3] == ["drawn"] * 3 and "drawn at random" in sl.says(sl.worked(r)[0]))
            check("the deck that works stands beside them", all(v["working"] > 25 for v in r["decks"].values()))
            text = (sl.DIR / "report.md").read_text()
            check("the report names each commander and what was drawn", all(f"## {c}" in text for c in COMMANDERS[:3]) and "the draw" in text)
            rows = strength.north_star(lab_games, {d["id"]: d for d in field})["rows"]
            check("the count of commanders is what it was", sum(x["status"] == "counted" for x in rows) == 3 and not {d["id"] for d in sl.seats()} & {x["id"] for x in rows})
            code = inspect.getsource(sim).replace(inspect.getsource(sim.show), "") + (ROOT / "pipeline" / "strength.py").read_text() + (ROOT / "pipeline" / "days.py").read_text()
            check("and nothing that counts reads their folder", not any(x in code for x in ('"playstyles"', "playstyles/", "stylelab")))

            # The email: what works, once, and nothing about lessons.
            c = recap.styles(sims, [])
            check("the email leads with what was drawn", c["fresh"][0].startswith("Hero") and "drawn at random" in c["fresh"][0] and "playstyles at precon level" in c["says"])
            check("and says each one once", recap.styles(sims, c["ids"])["fresh"] == [] and recap.styles(sims, c["ids"])["ids"] == c["ids"])
            check("no word on lessons", "lesson" not in (json.dumps(c) + text).lower())
            check("nothing to say without results", recap.styles(sims / "explore", []) is None and recap.style_lines({"styles": None}) == [])

            # What goes wrong: Claude out of reach, the day's limit, a playstyle that is the same deck, one that is too close at first.
            for f in ("tests.json", "results.json"):
                (sl.DIR / f).unlink()
            down = True
            sl.build(1, quiet), sl.build(1, quiet)
            ts = sl.tests()
            check("Claude out of reach: no playstyle is used up, and it rests", all(s["tried"] == [] for s in ts[COMMANDERS[0]]["slots"].values()) and "waiting an hour" in sl.resting(ts) and sl.build(1, quiet) == [])
        for day_ in range(3, 9):  # days without Claude
            with clock(AFTER + day_ * 86400):
                sl.build(1, quiet), sl.build(1, quiet)
        check("nor in a week without it", all(s["tried"] == [] for x in sl.tests().values() for s in x["slots"].values()) and len(sl.tests()[COMMANDERS[0]]["errors"]) > 6)
        n = len(order)
        with clock(AFTER + 10 * 86400):
            paused[0] = "14% of the week"
            check("over the Claude limit: no builds, but games", sl.build(1, quiet) == [] and len(order) == n)
            paused[0], down = None, False
            same_as[COMMANDERS[0]], close[COMMANDERS[0]] = "treasure", "blink"
            check("then it goes on with the same slot", len(sl.build(2, quiet)) == 2)
            s = sl.tests()[COMMANDERS[0]]["slots"]
            check("a plan the working deck half fills is never built", s["first"]["tried"][0]["style"] == "treasure" and "already holds" in s["first"]["tried"][0]["why"] and s["first"]["style"] == "blink")
            check("a list that is too close gets one rebuild that says so", (COMMANDERS[0], "blink", split.WAYS["today"], True) in order and s["first"]["shared"] < sl.SHARED)
            check("and the next pick takes the second slot", s["second"]["style"] == "goad")
        real_pick = sl.pick
        with clock(AFTER + 86400 * 10.5), swap(sl, pick=lambda cb, name, deck: 1 / 0 if name == COMMANDERS[1] else real_pick(cb, name, deck)):
            keep = (sl.DIR / "tests.json").read_text()
            sl.build(3, quiet)
            check("a commander that can't start doesn't hold up the next", COMMANDERS[1] not in sl.tests() and COMMANDERS[2] in sl.tests())
            (sl.DIR / "tests.json").write_text(keep)
        with clock(AFTER + 86400 * 11), swap(explore, IMPROVED=[{"name": "more draw", "from": "2027-01-12", "way": "draw", "proof": ""}]):
            order.clear()
            sl.build(20, quiet)
            ts = sl.tests()
            check("a commander under way keeps its way; the next one takes what the owner decided", ts[COMMANDERS[0]]["way"] is None and ts[COMMANDERS[1]]["way"] == "draw"
                  and all((o[2] == split.WAYS["draw"]) == (o[0] != COMMANDERS[0]) for o in order))

        # A playstyle whose build fails again and again while others work is left out; a deck that Forge can't play is taken out too.
        for day_ in range(20, 24):
            with clock(AFTER + day_ * 86400), swap(sl, build_one=lambda cb, t, style, *a, **k: 1 / 0 if style == crash else (None, "too close", {}), begin=lambda *a, **k: None):
                if day_ == 20:
                    t = sl.tests()[COMMANDERS[0]] | {"commander": "Hero 9", "slots": {}, "errors": []}
                    sl.write("tests.json", {"Hero 9": t, "Hero 8": t | {"commander": "Hero 8", "slots": {
                        k: {"slug": "x", "tried": [{"style": "goad", "why": "", "day": f"2027-01-{d}"} for d in range(21, 25)]} for k in sl.SLOTS}}})  # another commander whose builds work
                    crash = "treasure"
                sl.build(1, quiet), sl.build(1, quiet)
        tried_ = sl.tests()["Hero 9"]["slots"]["first"]["tried"]
        check("three days of failures beside builds that work, and the next playstyle is tried", tried_[0]["style"] == "treasure" and "failed on 3 days" in tried_[0]["why"])
        with clock(AFTER + 30 * 86400):
            sl.write("tests.json", ts)
            (sl.DIR / "games.jsonl").unlink()
            sick, well = [d["id"] for d in sl.seats()][:2]
            row = lambda i, at: json.dumps({"id": f"e{i}", "at": at, "seats": [sick, well] if i < 3 else [sick]}) + "\n"  # noqa: E731
            (sl.DIR / "errors.jsonl").write_text("".join(row(i, "2027-01-30T04:00:00") for i in range(9)))
            check("an hour in which no game ended says nothing about a deck", sl.report(field)["broken"] == [])
            lab_games.append({**lab_games[0], "at": "2027-01-30T04:30:00"})
            r = sl.report(field)
            check("a deck that Forge keeps failing on is out, and only that one", r["broken"] == [sick] and r["decks"][sick]["status"] == "broken" and sick not in {d["id"] for d in sl.seats()}
                  and sick not in sl.unfinished() and well in sl.unfinished() and sl.report(field)["broken"] == [sick])
            check("the report says so", "Forge can't play it" in (sl.DIR / "report.md").read_text())

            # Old logs thin like the lab's own, and any game can be opened with sim.py show.
            old = sl.DIR / "logs" / "styles-20270105-100000"
            old.mkdir(parents=True)
            names = [f"styles-20270105-100000-0-{i:03d}" for i in range(400)]
            for x in names:
                (old / f"{x}.log.gz").write_text("")
            (sims / "notes").mkdir()
            (sims / "notes" / "2027-01-06.md").write_text(f"Lost to a wheel ({names[7]}).")
            sl.prune()
            left = {f.name[:-7] for f in old.glob("*.log.gz")}
            check("old logs thin, but for the ones a note cites", names[7] in left and 1 <= len(left) < 20)
            (sl.DIR / "games.jsonl").write_text(json.dumps({"id": names[0], "log": "nowhere", "winner": -1, "rounds": 9, "seats": []}) + "\n")
            try:
                sim.show(names[0])
            except SystemExit as e:
                check("sim.py show finds a playstyle game", "was pruned" in str(e))

# Two shifts that both added decks keep both.
A = {"Hero 0": {"commander": "Hero 0", "slots": {"first": {"tried": [1], "slug": "a"}, "second": {"tried": [1, 2]}}, "errors": [{"at": 1}], "last": 5}, "Hero 1": {"slots": {}}}
B = {"Hero 0": {"commander": "Hero 0", "slots": {"first": {"tried": []}, "second": {"tried": [1]}, "drawn": {"tried": [], "slug": "d"}}, "errors": [{"at": 2}], "last": 3}, "Hero 2": {"slots": {}}}
with tempfile.TemporaryDirectory() as tmp:
    for n, x in (("o", {}), ("a", A), ("b", B)):
        (Path(tmp) / n).write_text(json.dumps(x))
    cmd = shift.DRIVERS["simstyles"].replace("python3", sys.executable, 1)
    for k, n in (("%O", "o"), ("%A", "a"), ("%B", "b")):
        cmd = cmd.replace(k, f"{tmp}/{n}")
    subprocess.run(cmd.split(), cwd=ROOT, check=True)
    m = json.loads((Path(tmp) / "a").read_text())
check("both shifts' decks are kept", set(m) == {"Hero 0", "Hero 1", "Hero 2"} and m["Hero 0"]["slots"]["first"]["slug"] == "a" and m["Hero 0"]["slots"]["drawn"]["slug"] == "d"
      and m["Hero 0"]["slots"]["second"]["tried"] == [1, 2] and len(m["Hero 0"]["errors"]) == 2 and m["Hero 0"]["last"] == 5)
check("git is told to use it", "data/sims/playstyles/tests.json merge=simstyles" in (ROOT / ".gitattributes").read_text())

# ---------- the shell loop ----------

sh = (ROOT / "scripts" / "daily-sim.sh").read_text()
check("the script is sound", subprocess.run(["bash", "-n", str(ROOT / "scripts" / "daily-sim.sh")]).returncode == 0)
LOOP = """import json, os, sys, time
from pathlib import Path
me, args = Path(sys.argv[0]).stem, sys.argv[1:]
with open("calls.txt", "a") as f: f.write(" ".join([me, *args]) + "\\n")
def game(p):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f: f.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\\n")
if me == "stylelab" and args[0] == "turn": print(os.environ["TURN"])
if me == "stylelab" and args[0] == "play":
    if os.environ.get("BROKEN"): sys.exit(1)
    for _ in range(int(args[2])): game("data/sims/playstyles/games.jsonl")
if me == "sim" and args[0] == "run":
    for _ in range(int(args[3])): game("data/sims/games.jsonl")
if me == "explore" and args[0] == "build": sys.exit(1)
"""


def loop(**env):
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        for d in ("scripts", "pipeline", "data/scryfall"):
            (t / d).mkdir(parents=True)
        (t / "scripts" / "daily-sim.sh").write_text(sh)
        (t / "data/scryfall/oracle-cards.jsonl.gz").write_text("")
        for f in ("explore", "stylelab", "sim"):
            (t / "pipeline" / f"{f}.py").write_text(LOOP)
        p = subprocess.run(["bash", "scripts/daily-sim.sh"], cwd=t, capture_output=True, text=True, env={**os.environ, "SIM_PUSH_BRANCH": "", "SIM_GAMES": "60", "SIM_HOURS": "1", **env})
        return p, (t / "calls.txt").read_text().splitlines()


p, got = loop(TURN="lab")
runs = [x for x in got if x.startswith("sim run")]
check("the lab's turn: the same games as before this change", p.returncode == 0 and len(runs) == 3 and all(x.startswith("sim run --mc --games 20 --hours ") and x.endswith(" --seeded 0") for x in runs)
      and got.count("explore build --n 40 --now 1") == 3 and got.count("explore settle --note") == 3 and not any("play" in x.split()[1] for x in got))
check("a failed explore build doesn't stop the playstyle build", got.count("stylelab build --now 1") == 3)
p, got = loop(TURN="playstyles")
check("the playstyles' turn: their games instead, counted in the day's total", p.returncode == 0 and sum(x.startswith("stylelab play --games 20") for x in got) == 3 and not any(x.startswith("sim run") for x in got))
p, got = loop(TURN="playstyles", BROKEN="1")
check("if theirs record nothing, the lab's go on", p.returncode == 0 and sum(x.startswith("stylelab play") for x in got) == 1 and sum(x.startswith("sim run") for x in got) == 3)
p, got = loop(TURN="playstyles", BROKEN="1", SIM_GAMES="140")
check("and theirs are tried again after five turns", p.returncode == 0 and [x.split()[0] for x in got if x.startswith(("stylelab play", "sim run"))] == ["stylelab", *["sim"] * 5, "stylelab", "sim", "sim"])

print("stylelab_check: all passed" if not fails else f"stylelab_check: {len(fails)} failed")
sys.exit(bool(fails))
