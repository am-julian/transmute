"""Offline checks for the three ways to build (split.py): who gets which, what a way changes, that nothing leaks, and the comparison.
No Claude calls, no card data, no Forge."""
import json
import random
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import budget  # noqa: E402
import cardbase  # noqa: E402
import cardfit  # noqa: E402
import deckscore  # noqa: E402
import explore  # noqa: E402
import openbuild  # noqa: E402
import plan as plans  # noqa: E402
import sim  # noqa: E402
import split  # noqa: E402

budget.started = lambda: False  # these checks are about the numbers they ask for; stylelab_check.py turns the clock past the start

fails = []


def check(what, ok):
    if not ok:
        fails.append(what)


def card(name, kind, cmc, roles=(), tags=(), power=None, text="", rank=100, ci="G"):
    return cardbase.Card(oid=name, name=name, ci=ci, type_line=kind, mana_cost="", cmc=float(cmc), text=text, rank=rank, usd=1.0, image=None, set="", number="",
                         layout="normal", is_land="Land" in kind, mdfc_land=False, basic=False, can_command=False, game_changer=False, tags=frozenset(tags),
                         rolled=frozenset(tags), roles=tuple(roles), power=power, toughness=power)


# Who gets which: a third each, spread over colours, playstyles and days, the same every time, and kept.
rng, day = random.Random(3), "2026-12-25"
people = [{"commander": f"C{i}", "ci": rng.choice(["W", "UB", "G", "WUB", "RG", ""]), "theme": rng.choice(["tokens", "artifacts", "none", "landfall"]), "ordinal": i}
          for i in range(240)]
h: dict = {"decks": {}, "attempts": [], "events": []}
rows = []
for i in range(0, 240, 5):
    got = split.hand_out(people[i:i + 5], h, day if i < 100 else f"2026-12-{26 + (i - 100) // 40}")
    rows += got
    h["attempts"] += [{"commander": r["commander"], "group": r["group"], "ci": r["ci"], "theme": r["theme"], "date": day if i < 100 else f"2026-12-{26 + (i - 100) // 40}",
                       "rule": openbuild.RULE, "ok": True} for r in got]
n = Counter(r["group"] for r in rows)
check("a third each", set(n) == set(split.WAYS) and max(n.values()) - min(n.values()) <= 3)
for what in ("ci", "theme"):
    by = defaultdict(Counter)
    for r in rows:
        by[r[what]][r["group"]] += 1
    check(f"spread over {what}", all(max(c[g] for g in split.WAYS) - min(c[g] for g in split.WAYS) <= 5 for c in by.values()))
check("the first day has a third each too", max((c := Counter(r["group"] for r in rows[:100])).values()) - min(c.values()) <= 3)
check("a commander keeps its way, also after a failed build and after the last day",
      all(split.hand_out([{k: v for k, v in r.items() if k != "group"}], h, d)[0]["group"] == r["group"] for r in rows[:30] for d in (day, "2027-01-05")))
extra = [{**p, "commander": f"S{i}"} for i, p in enumerate(people[:9])]
check("strength changes nothing", [split.assign({**p, "ordinal": 1, "players": 9999, "edhrec_rank": 1}, split.roster(h), day) for p in extra]
      == [split.assign(p, split.roster(h), day) for p in extra])
check("no way before the first day or after the last", not any("group" in split.hand_out([{"commander": "New", "ci": "W", "theme": "none"}], h, d)[0] for d in ("2026-12-24", "2027-01-01")))
old = {"decks": {"old": {"commander": "Old", "ci": "W", "kind": "ours", "rule": openbuild.RULE, "built": "2026-12-24"}}, "attempts": []}
check("the rebuild of a deck without a way has none either", "group" not in split.hand_out([{"commander": "Old", "ci": "W", "theme": "none"}], old, day)[0])

# What a way changes, and that nothing of it stays behind.
base = {r: plans.role_targets({"posture": "midrange"})[r] for r in ("draw", "ramp", "removal")}
before = plans.PLANS, plans.SHARED, cardfit.DIR, plans.WAY, plans.guidelines(), plans.top_end(None)
with tempfile.TemporaryDirectory() as tmp:
    sim.CACHE = Path(tmp)
    seen = {}
    for g in split.WAYS:
        with split.using(g):
            seen[g] = (plans.shared_lessons(), plans.role_targets({"posture": "midrange"}), plans.top_end({"posture": "midrange"}), plans.PLANS, cardfit.DIR)
    try:
        with split.using("draw"):
            raise RuntimeError("Claude is out of reach")
    except RuntimeError:
        pass
    with split.using(None):
        check("without a way nothing changes", (plans.PLANS, plans.WAY) == (before[0], None))
    with split.using("draw", "more draw"):
        first = plans.PLANS
        check("an improvement has plans of its own", first not in (before[0], seen["draw"][3]) and plans.shared_lessons() == seen["draw"][0])
    with split.using(None, "a lesson"):
        check("also one that isn't a way", plans.PLANS not in (before[0], first, seen["today"][3]) and plans.top_end({"posture": "midrange"}) == plans.TOP_END_DEFAULT)
check("and all is as it was, also after a failed build", (plans.PLANS, plans.SHARED, cardfit.DIR, plans.WAY, plans.guidelines(), plans.top_end(None)) == before)
now = plans.shared_lessons()
check("today: the same lessons and numbers", seen["today"][:3] == (now, plans.role_targets({"posture": "midrange"}), plans.TOP_END_DEFAULT))
check("each way's plans and ratings are its own", len({str(v[3]) for v in seen.values()} | {str(v[4]) for v in seen.values()} | {str(before[0])}) == 7)
check("draw: more draw, less ramp, the rest alike", seen["draw"][1]["draw"][0] > base["draw"][0] and seen["draw"][1]["ramp"][0] < base["ramp"][0]
      and seen["draw"][1]["removal"] == base["removal"])
check("big: room for expensive cards", seen["big"][2][0] > plans.TOP_END_DEFAULT[0] > seen["draw"][2][0])
for g, way in split.WAYS.items():
    check(f"{g}: every lesson it leaves out is there to leave out", all(x in now for x in way.get("without", [])))
    check(f"{g}: its lessons fit the rules for a lesson", all(len(x) <= 300 and "\n" not in x and x not in now for x in way.get("lessons", [])))
    check(f"{g}: its lessons reach the prompts", len(seen[g][0]) == len(now) - len(way.get("without", [])) + len(way.get("lessons", [])))

# The score: the same two lists, judged each way. More draw wins one, more big creatures the other, and today neither gets a push.
engine = [card(f"Engine {i}", "Enchantment", 3, ["draw"], ["draw-engine"]) for i in range(8)]
giants = [card(f"Giant {i}", "Creature — Beast", 6, power=6.0) for i in range(8)]
rocks = [card(f"Rock {i}", "Artifact", 2, ["ramp"]) for i in range(20)]
fill = [card(f"Bear {i}", "Creature — Bear", 2, power=2.0) for i in range(30)]
kill = [card(f"Bolt {i}", "Instant", 1, ["removal"]) for i in range(8)]
cmd = card("Boss", "Legendary Creature — Bear", 4, power=4.0)
cb = SimpleNamespace(cards={c.oid: c for c in [*engine, *giants, *rocks, *fill, *kill, cmd]})
lists = {"draw": [*engine, *rocks[:9], *kill, *fill], "big": [*giants, *rocks[:12], *kill, *fill[:27]], "ramp": [*rocks, *kill, *fill[:27]]}


def scores(g):
    with split.using(g):
        sc = deckscore.Scorer(cb, cmd, None)
        return {k: sc.raw(v, 38) for k, v in lists.items()}


with tempfile.TemporaryDirectory() as tmp:
    sim.CACHE = Path(tmp)
    s = {g: scores(g) for g in split.WAYS}
check("the draw way wants the draw list, the big way the big one", s["draw"]["draw"] > s["draw"]["big"] + 1 and s["big"]["big"] - s["today"]["big"] > s["big"]["draw"] - s["today"]["draw"])
check("ramp past the first ten costs the draw way", s["draw"]["ramp"] < s["today"]["ramp"])
plain = deckscore.Scorer(cb, cmd, None)
check("today scores as the site does", s["today"] == {k: plain.raw(v, 38) for k, v in lists.items()} and not any(b["key"] in ("stays", "big") for b in plain.buckets))
check("what counts as draw that stays", [split.stays(c) for c in (engine[0], card("Divination", "Sorcery", 3, ["draw"], ["burst-draw"]), card("Elf", "Creature — Elf", 3, ["draw"]),
      card("Chest", "Artifact", 3, ["draw"], ["burst-draw"]), giants[0])] == [True, False, True, False, False])
check("what counts as a big creature", [split.big(c) for c in (giants[0], fill[0], card("Wall", "Creature — Wall", 5, power=0.0), card("Star", "Creature — Avatar", 7),
      card("Titan's Fall", "Sorcery", 6))] == [True, False, False, True, False])

# A build: the way is saved with the deck, its shape is measured, and a plain deck has none (predict_check has the blind prediction).
with tempfile.TemporaryDirectory() as tmp:
    sim.CACHE, explore.HISTORY, explore.DECKS = Path(tmp) / "cache", Path(tmp) / "history.json", Path(tmp) / "decks"
    ways: list = []
    deck = lambda name, kind: {"slug": f"{name}-{kind}", "commander": {"name": name}, "valid": True, "rule": openbuild.RULE, "kind": kind, "price": 1, "combos": [],  # noqa: E731
                               "cards": [{"oid": c.oid, "name": c.name, "role": "theme"} for c in lists["big"]]}
    names = [f"New {i}" for i in range(6)]
    explore.pick = lambda n, h, cb, log, new: split.hand_out([{"commander": c, "ci": "G", "theme": "none", "ordinal": 1} for c in names[:n]], h, day)
    openbuild.build = lambda cb, name, *a, **k: ways.append(plans.WAY) or deck(name, "ours")
    openbuild.plain = lambda cb, name, *a: ways.append(plans.WAY) or deck(name, "plain")
    cardbase.load, sim.precon_cards, sim.forge_names = lambda: cb, Counter, lambda: {c.name.lower() for c in cb.cards.values()} | {x.lower() for x in names}
    explore.today, explore.usage.paused, sim.COMBOS = lambda: day, lambda: None, Path(tmp) / "combos.json"
    said: list[str] = []
    explore.PUSH, works = {}, openbuild.build
    openbuild.build = lambda *a, **k: 1 / 0
    explore.build(1, None, said.append)
    first = explore.load()["attempts"][0]
    check("a failed build keeps its commander's way for the next try", first["error"] and first["group"] in split.WAYS and plans.WAY is None)
    openbuild.build = works
    explore.build(6, None, said.append)
    done = explore.load()
    ours = [v for v in done["decks"].values() if v["kind"] == "ours"]
    check("two of six each way, saved with the deck", Counter(v["group"] for v in ours) == dict.fromkeys(split.WAYS, 2) and ways[0] is split.WAYS[ours[0]["group"]])
    check("and on the attempt, so a failed one keeps it", all(a.get("group") for a in done["attempts"]) and next(v for v in ours if v["commander"] == first["commander"])["group"] == first["group"])
    check("the plain decks are built as ever", all("group" not in v and "shape" not in v for v in done["decks"].values() if v["kind"] == "plain") and None in ways)
    check("a deck's shape is measured", ours[0]["shape"] == {"draw": 0, "stays": 0, "ramp": 12, "mv": 2.44, "top": 8, "big": 8})
    shown = "\n".join(split.section(done))
    check("the report says how many and what they hold, never how they do", "| Big creatures | 2 | 0 | 0 | 12 | 2.44 | 8 | 8 |" in shown and "%" not in shown)
    saved = json.loads((explore.DECKS / f"{ours[0]['slug']}.json").read_text())
    check("the deck file has it too", saved["explore_pick"]["group"] == ours[0]["group"])

# The comparison: one deck is one number, its first 15 games, played before the day the results open.
rng, h, games = random.Random(5), {"decks": {}, "attempts": []}, []
truth = {"today": 0.18, "draw": 0.40, "big": 0.18}
for g, p in truth.items():
    for i in range(40):
        i_d = f"{g}{i}@1"
        h["decks"][i_d] = {"commander": i_d, "group": g, "kind": "ours", "stage": "field", "id": i_d, "built": day,
                             "shape": {"draw": 16 if g == "draw" else 11, "ramp": 10 if g == "draw" else 15, "big": 7 if g == "big" else 2}}
        games += [{"seats": [i_d, "p"], "winner": 0 if rng.random() < p else 1, "at": "2026-12-27 10:00"} for _ in range(15)]
        games += [{"seats": ["p", i_d], "winner": 1, "at": "2026-12-28 10:00"} for _ in range(30 if g == "big" else 0)]
h["decks"]["broken"] = {"commander": "broken", "group": "big", "kind": "ours", "stage": "archived", "id": "b@1", "built": day}
h["decks"]["young"] = {"commander": "young", "group": "big", "kind": "ours", "stage": "trial", "id": "y@1", "built": day}
h["decks"]["combo"] = {"commander": "combo", "group": "draw", "kind": "ours", "stage": "field", "id": "c@1", "built": day}
h["attempts"].append({"commander": "never", "group": "today", "date": day, "error": "x"})
games += [{"seats": ["y@1", "p"], "winner": 0, "at": "2026-12-31 09:00"}] * 15
shares, left, shapes = split.results(h, games, {"c@1": [["x", "y"]]}, split.OPEN)
check("the decks that count", [len(shares[g]) for g in split.WAYS] == [40, 40, 40])
check("and those that don't, with the reason", left == {("big", "can't play"): 1, ("big", "under 15 games"): 1, ("draw", "holds a two-card combo"): 1, ("today", "never built"): 1})
said_ = split.verdict(shares, shapes)
check("a real gap shows, and later games of a strong deck don't make one", "it wins more" in said_[3] and "can't tell" in said_[4])
check("a first look says nothing about who won", all("decides nothing" in x for x in split.verdict(shares, shapes, True)[3:]))
check("too few decks give no verdict", "too few" in split.verdict({g: v[:10] for g, v in shares.items()}, shapes)[3])
alike = split.verdict(shares, {**shapes, "draw": shapes["today"], "big": [{}] * 40})
check("nor do lists that don't differ, or that nobody measured", "no more card draw" in alike[3] and "nobody measured" in alike[4])

# The command itself, where there is neither Forge nor card data: the verdict, and every deck left out.
r = subprocess.run([sys.executable, "-c", "import sys, split, sim, explore\n"
                        "split.OPEN = '2026-12-01'\nsim.games = lambda mc=None: []\nsim.combos = dict\n"
                        "explore.load = lambda: {'decks': {'a': {'commander': 'a', 'group': 'big', 'kind': 'ours', 'stage': 'trial', 'id': 'a@1'}}, 'attempts': [], 'events': []}\n"
                        "def pool(): sys.exit('no Forge')\nsim.pool = pool\nsys.argv = ['split.py', 'score']\nsplit.main()"],
                       cwd=Path(__file__).resolve().parent, capture_output=True, text=True)
check("the command says who is left out, also without Forge", r.returncode == 0 and "Left out, big creatures: 1 (under 15 games)" in r.stdout and "no Forge" in r.stdout)

print("\n".join(["split_check FAILED:"] + fails) if fails else "split_check: all passed")
sys.exit(bool(fails))
