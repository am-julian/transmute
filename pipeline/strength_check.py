"""Offline checks for the north star (strength.py), who plays (pods.py) and new commanders (explore.py), on a made-up season
where every deck's true strength is known. No Claude calls, no card data, no Forge."""
import contextlib
import json
import math
import random
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import budget  # noqa: E402
import explore  # noqa: E402
import openbuild  # noqa: E402
import pods  # noqa: E402
import sim  # noqa: E402
import strength  # noqa: E402

budget.started = lambda: False  # these checks are about the numbers they ask for; stylelab_check.py turns the clock past the start

fails = []


def check(what, ok):
    if not ok:
        fails.append(what)


def deck(source, cmd=None, **extra):
    stem = source.split(":")[1]
    extra = {"within": source.startswith(("build", "explore")), "combos": []} | extra  # checked for combos, and none found
    return {"id": f"{'explore-' if source.startswith('explore') else ''}{stem}@1", "source": source, "commanders": [cmd or stem], **extra}


rng = random.Random(7)
field = [deck(f"forge:p{i}") for i in range(12)]
ours = [deck("build:good--finish"), deck("build:bad--finish"), deck("build:par--finish"), deck("explore:new--finish")]
people = [deck("human:friend")]
truth = {d["id"]: (i - 5.5) / 8 for i, d in enumerate(field)} | {"good--finish@1": 1.1, "bad--finish@1": -1.2, "par--finish@1": 0.05,
                                                               "explore-new--finish@1": 0.6, "friend@1": 0.0}
decks = {d["id"]: d for d in field + ours + people}


def play(tables, **extra):
    out = []
    for pod in tables:
        e = [math.exp(truth[d["id"]]) for d in pod]
        out.append({"seats": [d["id"] for d in pod], "winner": rng.choices(range(4), e)[0], "order": "seats", "mc": True, **extra})
    return out


games = play([rng.sample(field, 4) for _ in range(300)] + [[o, *rng.sample(field, 3)] for o in ours[:3] for _ in range(90)])
st = strength.of_field(games, decks)
check("a strong deck is proven", st["good--finish@1"]["chance"] >= strength.PROVEN)
check("a weak deck isn't", st["bad--finish@1"]["chance"] < 0.05)
check("a deck without games starts below the bar, unsure", st["explore-new--finish@1"]["chance"] < 0.5 and st["explore-new--finish@1"]["sd"] > 0.5)
mixed = games[:]
rng.shuffle(mixed)
check("the order of the games doesn't matter", abs(strength.of_field(mixed, decks)["good--finish@1"]["chance"] - st["good--finish@1"]["chance"]) < 1e-6)
draws = [{"seats": [d["id"] for d in field[:4]], "winner": -1}]
check("a draw moves nothing", abs(strength.of_field(games + draws, decks)["p1@1"]["edge"] - st["p1@1"]["edge"]) < 1e-6)
lucky = strength.of_field(games + [{"seats": ["explore-new--finish@1", *(d["id"] for d in field[i:i + 3])], "winner": 0} for i in range(3)], decks)
check("three wins in a row prove nothing", lucky["explore-new--finish@1"]["chance"] < strength.PROVEN)
check("nothing played yet is no error", strength.north_star([], decks)["proven"] == 0)

# The count: once per commander, by its best list, older lists included.
old = deck("build:bad--finish", previous=True) | {"id": "bad--finish@0"}
truth["bad--finish@0"] = 1.2
more = games + play([[old, *rng.sample(field, 3)] for _ in range(90)])
ns = strength.north_star(more, decks | {old["id"]: old, "good@1": deck("build:good")})
row = {r["commander"]: r for r in ns["rows"]}
check("an older list can prove its commander", row["bad--finish"]["id"] == "bad--finish@0" and ns["proven"] == 2)
outside = decks | {"good--finish@1": ours[0] | {"within": False}}
check("a list outside the limits doesn't count, and doesn't play", strength.north_star(games, outside)["proven"] == 0
      and not any(d["id"] == "good--finish@1" for p in pods.sample_pods(list(outside.values()), 9, 4, [], [], random.Random(1)) for d in p))
check("two decks of one commander count once", ns["commanders"] == 5 and row["good"]["games"] == 0)
check("the report gives the count", "**2 of 5 commanders**" in "\n".join(strength.section(ns)))
check("lists that left the pool are still ours", strength.is_ours("gone--finish@9", decks) and not strength.is_ours("p1@1", decks))

# The yardstick: the same rules drift only by luck; rules under which the precons swap strengths show.
check("no drift without a change", (strength.drift(games + play([rng.sample(field, 4) for _ in range(250)], ai="new"), decks) or (0, 99))[1] < strength.DRIFT)
flip = truth.copy()
truth.update({d["id"]: -truth[d["id"]] for d in field})
changed = games + play([rng.sample(field, 4) for _ in range(250)], ai="new")
truth.update(flip)
check("a changed yardstick shows", strength.north_star(changed, decks)["drift"][1] > strength.DRIFT)
check("and few games don't say", strength.north_star(games + play([field[:4]] * 20, ai="new"), decks)["drift"] is None)

# The share of picked commanders counts the list we built for each, even where an older list does better.
picked = {"explore-good@1": deck("explore:good", cmd="bad--finish", drawn=True), "good--finish@1": ours[0] | {"commanders": ["bad--finish"]}}
truth["explore-good@1"] = -1.0
ns = strength.north_star(games + play([[picked["explore-good@1"], *rng.sample(field, 3)] for _ in range(40)]), decks | picked)
check("a weak new list isn't hidden by a strong older one", (ns["proven"], ns["drawn"], ns["drawn_proven"]) == (1, 1, 0))
pending = strength.north_star(games, decks | {"good--finish@1": ours[0] | {"combos": None}})
said = "\n".join(strength.section(pending))
check("a strong list without its combo check is provisional, not counted", (pending["proven"], pending["provisional"], pending["unchecked"]) == (0, 1, 1)
      and "provisional: no combo check yet" in said and "only wait for that check: 1." in said)
check("and it still stops playing", not any(d["id"] == "good--finish@1" for p in pods.sample_pods(
    [d if d["id"] != "good--finish@1" else d | {"combos": None} for d in decks.values()], 20, 4, [], games, random.Random(1)) for d in p))

# Who plays.
tables = pods.sample_pods(list(decks.values()), 20, 4, [], games, random.Random(1))
seats = Counter(d["id"] for p in tables for d in p)
check("every pod is full, with a precon and up to three of ours",
      all(len(p) == 4 and 1 <= sum(map(strength.is_precon, p)) and sum(strength.is_ours(d["id"], decks) for d in p) <= 3 for p in tables))
check("no pod seats a commander twice", all(len({d["commanders"][0] for d in p}) == 4 for p in tables))
check("a proven commander rests at once", st["good--finish@1"]["chance"] >= strength.PROVEN and not seats["good--finish@1"])
check("a hopeless list stops", st["bad--finish@1"]["chance"] < pods.GIVE_UP and not seats["bad--finish@1"])
check("a new commander gets seats", seats["explore-new--finish@1"] >= 6)
check("people's decks sit out while there are precons", not seats["friend@1"])
asked = deck("human:asked", asked=30, label="Asked")
truth["asked@1"] = 0.9
wide = decks | {"asked@1": asked}
tables = pods.sample_pods(list(wide.values()), 400, 4, [], games, random.Random(1))
seats = Counter(d["id"] for p in tables for d in p)
check("a deck the owner asked about gets its games, and no more", seats["asked@1"] == 30)
check("beside a precon, in full pods", all(len(p) == 4 and any(map(strength.is_precon, p)) for p in tables))
check("it leaves most tables alone", sum(asked in p for p in pods.sample_pods(list(wide.values()), 100, 4, [], games, random.Random(2))) <= 25)
check("--focus goes before it", not any(asked in p for p in pods.sample_pods(list(wide.values()), 40, 4, [ours[1]], games, random.Random(1))))
told = "\n".join(strength.asked_section(strength.north_star(games + play([[asked, *rng.sample(field, 3)] for _ in range(90)]), wide)["asked"]))
check("the report says where it stands", "`asked@1` | 90 of 30 |" in told and strength.asked_section(strength.north_star(games, decks)["asked"]) == [])
check("a deck that hasn't played says nothing yet", "`asked@1` | 0 of 30 | - |" in "\n".join(strength.asked_section(strength.north_star(games, wide)["asked"])))
check("a deck stronger than all is at the top", strength.place(9, 0.1, [{"edge": 0, "sd": 0.1}, {"edge": 1, "sd": 0.1}]) == (100, 100, 100)
      and strength.place(0.5, 0.4, [{"edge": 0, "sd": 0.01}, {"edge": 1, "sd": 0.01}]) == (50, 0, 100))
check("an unsure deck counts by its chance of being weaker", strength.place(0.5, 0.1, [{"edge": 0, "sd": 1}])[0] == 69)
told = strength.north_star(games, wide | {"asked@1": asked | {"missing": ["Card X"]}, "plain@1": deck("explore:plain", control=True, drawn=True)})["asked"]
check("a deck that can't play says why", "(can't play: Forge lacks Card X)" in "\n".join(strength.asked_section(told)))
check("and it never counts for the north star", strength.north_star(games, wide)["commanders"] == strength.north_star(games, decks)["commanders"])
tables = pods.sample_pods(list(decks.values()), 20, 4, [], games, random.Random(1))
seats = Counter(d["id"] for p in tables for d in p)
check("one list isn't at every table", max(seats[d["id"]] for d in ours) <= math.ceil(pods.CAP * 20))
tables = pods.sample_pods(list(decks.values()), 5, 4, [ours[1]], games, random.Random(1))
check("--focus seats its deck in every pod", all(ours[1] in p for p in tables))
tables = pods.sample_pods(list(decks.values()), 5, 4, [], games, random.Random(1), min_precons=3)
check("--min-precons is kept", all(sum(map(strength.is_precon, p)) >= 3 for p in tables))
check("without precons the pods still fill", all(len(p) == 4 for p in pods.sample_pods(ours + people, 3, 4, [], [], random.Random(1))))

# Plain controls: 60 games each for them and their twins, never two at one table, never in the count.
twins = {f"explore-{c}{s}@1": deck(f"explore:{c}{s}", cmd=c, drawn=True, control=bool(s)) for c in "abcde" for s in ("", "--plain")}
truth.update({k: 0.2 if v["control"] else 0.9 for k, v in twins.items()})
both, log = {d["id"]: d for d in field} | twins, games[:300]
for _ in range(16):
    log += play(pods.sample_pods(list(both.values()), 20, 4, [], log, rng))
ns = strength.north_star(log, both)
n = Counter(s for g in log for s in g["seats"])
check("controls and their twins get their games", all(n[k] >= strength.CONTROL_GAMES for k in twins))
check("the gap to the plain decks shows", ns["control"]["pairs"] == 5 and 0.2 < ns["control"]["gap"] < 1.3 and ns["commanders"] == 5)

# A new deck of a commander whose older deck already counts still gets its own test: the hit rate needs it.
fresh = {"explore-good@2": deck("explore:good", cmd="good--finish", drawn=True) | {"id": "explore-good@2"}}
seated = Counter(d["id"] for p in pods.sample_pods(list((decks | fresh).values()), 20, 4, [], games, random.Random(1)) for d in p)
check("a new deck is tested even where an older one counts", seated["explore-good@2"] >= 6 and not seated["good--finish@1"])

# A rebuild of a commander we gave up on: it starts afresh, plays in the old list's place, and stays out of the hit rate.
tried = [deck("explore:flop", cmd="Flop", drawn=True), deck("explore:other", cmd="Other", drawn=True)]
second = deck("explore:flop--again1", cmd="Flop", drawn=True, retry=1)
truth |= {"explore-flop@1": -1.0, "explore-other@1": -0.2, "explore-flop--again1@1": 1.2}
before = {d["id"]: d for d in field + tried}
flopped = games[:300] + play([[tried[0], *rng.sample(field, 3)] for _ in range(40)])
one, both = strength.of_field(flopped, before), strength.of_field(flopped, before | {second["id"]: second})
check("it starts like any new list, whatever the old one did", abs(both[second["id"]]["edge"] - both["explore-other@1"]["edge"]) < 1e-9 and one["explore-flop@1"]["chance"] < strength.GIVE_UP)
check("before it plays, nothing else moves", all(abs(one[k]["edge"] - both[k]["edge"]) < 1e-6 and abs(one[k]["sd"] - both[k]["sd"]) < 1e-6 for k in one))
ns = strength.north_star(flopped, before)
check("the old list was given up on", (ns["new"]["Flop"], ns["rebuilt"]["commanders"]) == ("given up", 0))
before[second["id"]] = second
ns = strength.north_star(flopped, before)
check("then the rebuild speaks for the commander", {r["commander"]: (r["id"], r["status"], r["retry"]) for r in ns["rows"]}["Flop"] == (second["id"], "waiting", 1))
seated = Counter(d["id"] for p in pods.sample_pods(list(before.values()), 20, 4, [], flopped, random.Random(1)) for d in p)
check("it gets its first games, and the old list none", seated[second["id"]] >= 6 and not seated["explore-flop@1"])
more = flopped + play([[second, *rng.sample(field, 3)] for _ in range(150)])
ns = strength.north_star(more, before)
check("one that passes counts once, and the hit rate still says given up",
      (ns["proven"], ns["commanders"], ns["new"]["Flop"], ns["drawn_proven"], ns["rebuilt"]) == (1, 2, "given up", 0, {"commanders": 1, "counted": 1, "given_up": 0}))
check("the report tells first tries from rebuilds", "First try: 0. On a rebuild: 1**, of 1 commanders" in "\n".join(strength.section(ns)) and "| Flop (rebuilt) `" in "\n".join(strength.section(ns)))
check("without rebuilds it doesn't", "On a rebuild" not in "\n".join(strength.section(strength.north_star(games, decks))))
ns = strength.north_star(more, before | {second["id"]: second | {"within": False}})
gone = before | {"explore-flop@1": before["explore-flop@1"] | {"within": False}, second["id"]: second | {"led": True}}
none = strength.north_star(flopped, gone)
check("an old list that turns out to break the limits leaves its commander given up in the hit rate", (none["new"]["Flop"], none["led"]) == ("given up", ["Flop"]))
check("a rebuild that can't count leaves the old result", (ns["proven"], ns["new"]["Flop"], ns["rebuilt"]["commanders"]) == (0, "given up", 0))

# The limits, on the texts that decide them.
card = lambda name, text, cmc=1, kind="Artifact", **k: SimpleNamespace(name=name, text=text, cmc=cmc, type_line=kind, is_land="Land" in kind,  # noqa: E731
                                                                      game_changer=False, **k)
for c, want in [(card("Sol Ring", "{T}: Add {C}{C}."), None), (card("Lotus Petal", "{T}, Sacrifice Lotus Petal: Add one mana of any color.", 0), "fast mana"),
                (card("Dark Ritual", "Add {B}{B}{B}.", kind="Instant"), "fast mana"), (card("Wild Growth", "Whenever enchanted land is tapped for mana, its controller adds an additional {G}.", kind="Enchantment — Aura"), None),
                (card("Llanowar Elves", "{T}: Add {G}.", kind="Creature — Elf Druid"), None), (card("Time Warp", "Target player takes an extra turn after this one.", 5, "Sorcery"), "extra turn"),
                (card("Trouble in Pairs", "If an opponent would begin an extra turn, that player skips that turn instead.", 4, "Enchantment"), None),
                (card("Armageddon", "Destroy all lands.", 4, "Sorcery"), "mass land denial"), (card("Jokulhaups", "Destroy all artifacts, creatures, and lands.", 6, "Sorcery"), "mass land denial"),
                (card("Terrarion", "{2}, {T}, Sacrifice this artifact: Add two mana in any combination of colors."), None),
                (card("Scourglass", "{T}, Sacrifice: Destroy all permanents except for artifacts and lands.", 5), None),
                (card("Ruinous Ultimatum", "Destroy all nonland permanents your opponents control.", 7, "Sorcery"), None),
                (card("Upheaval", "Return all permanents to their owners' hands.", 6, "Sorcery"), "mass land denial"),
                (card("Wrath of God", "Destroy all creatures.", 4, "Sorcery"), None), (card("Ancient Tomb", "{T}: Add {C}{C}.", 0, "Land"), None)]:
    check(f"limits: {c.name}", openbuild.limited(c, Counter({"Sol Ring": 183})) == want)

# New commanders: the day's limit, a rest when Claude can't be reached, and a deck that crashes Forge.
with tempfile.TemporaryDirectory() as tmp:
    sim.SIMS, sim.GAMES = Path(tmp), Path(tmp) / "games.jsonl"
    explore.HISTORY, day = Path(tmp) / "history.json", explore.today()
    said: list[str] = []
    explore.PUSH = {}  # an ordinary day, whatever the date (days_check has the other kind)
    error = {"date": day, "commander": "x", "ok": False, "rule": openbuild.RULE, "error": "usage limit", "at": round(time.time())}
    explore.save({"decks": {}, "attempts": [{"date": day, "commander": "a", "ok": True, "rule": openbuild.RULE}, error, error], "events": []})
    check("two failed builds in a row: rest", explore.build(24, 1, said.append) == [] and "waiting an hour" in said[-1])
    explore.save({"decks": {}, "attempts": [error] + [{"date": day, "commander": c, "ok": True, "rule": openbuild.RULE} for c in "ab"], "events": []})
    check("the day's limit counts builds, not failures", explore.build(2, 1, said.append) == [] and "2 build(s) already made" in said[-1])
    entry = lambda k: {"id": f"explore-{k}@1", "commander": k, "stage": "trial", "target": 15, "built": day}  # noqa: E731
    explore.save({"decks": {"broken": entry("broken"), "mate": entry("mate"), "done": entry("done")}, "attempts": [], "events": []})
    down = [{"run": "crash", "seats": ["explore-mate@1", "p1@1"], "error": "NoClassDefFoundError"} for _ in range(20)]
    bad = [{"run": "r", "seats": ["explore-broken@1", "explore-mate@1" if i < 6 else "p1@1"], "error": "x"} for i in range(8)]
    (Path(tmp) / "errors.jsonl").write_text("".join(json.dumps(x) + "\n" for x in down + bad))
    sim.GAMES.write_text("".join(json.dumps({"id": str(i), "run": "r", "mc": True, "at": day, "seats": ["explore-done@1", "p1@1"], "winner": i % 2}) + "\n" for i in range(15)))
    explore.settle(study_fn=lambda *a: {}, log=said.append)
    stages = {k: v["stage"] for k, v in explore.load()["decks"].items()}
    check("a deck that only crashes is archived, the one beside it isn't", stages == {"broken": "archived", "mate": "trial", "done": "field"})

    fail = lambda c, *days: [error | {"commander": c, "date": d} for d in days]  # noqa: E731
    out = explore.tried({"decks": {}, "attempts": fail("today", day) + fail("yesterday", "2026-01-01", "2026-01-01") + fail("often", "2026-01-01", "2026-01-02", "2026-01-03")})
    check("a failed build waits for the next day, and is dropped after three", out == {"today", "often"})
    done = {"date": day, "ok": True, "rule": openbuild.RULE}
    sim.COMBOS = Path(tmp) / "held.json"
    sim.COMBOS.write_text(json.dumps({"explore-held@1": [["x", "y"]], "explore-fine@1": []}))
    built = {k: entry(k) | {"rule": openbuild.RULE, "kind": "ours"} for k in ("held", "fine")}
    out = [explore.tried({"decks": built, "attempts": [done | {"commander": c} for c in ("held", "fine", *extra)]}) for extra in ((), ("held",))]
    invalid = explore.tried({"decks": built, "attempts": [done | {"commander": "held"}, done | {"commander": "held", "ok": False}]})
    check("also when the rebuild isn't valid", "held" in invalid)
    check("and it knows what to leave out", explore.to_rebuild({"decks": built, "attempts": [done | {"commander": "held"}]}) == {"held": [["x", "y"]]})
    check("a deck found to hold a combo is rebuilt, once", out == [{"fine"}, {"held", "fine"}])

    # After a proven improvement: which commanders get another try, how many a day, and how they are built.
    check("nothing is rebuilt until the owner adds an improvement", explore.IMPROVED == [] and explore.failed({"decks": {}, "attempts": []}) == [])
    explore.IMPROVED = [{"name": "more draw", "from": "2026-12-20", "way": "draw", "proof": "test"}]
    explore.today = lambda: "2026-12-30"
    check("nothing goes live while the three ways are compared", explore.improved() is None)
    day, real = "2027-01-05", day
    explore.today = lambda: day
    done = done | {"date": day}
    old = lambda c, **k: entry(c) | {"slug": c, "ci": "G", "theme": "x", "ordinal": 5, "rule": openbuild.RULE, "kind": "ours", "built": "2026-01-01"} | k  # noqa: E731
    hist = {"decks": {c: old(c) for c in "abcdefghijklm"} | {"n": old("n", group="draw"), "o": old("o", group="big"), "p": old("p", improved="more draw", built=day)}, "attempts": [done | {"commander": "p", "improved": "more draw"}], "events": []}
    star = [{"commander": c, "status": "playing" if c == "a" else "given up", "edge": -i / 10} for i, c in enumerate("abcdefghijklmnopq")]
    explore.strength = SimpleNamespace(north_star=lambda *a: {"rows": star[::-1]})
    keep_pool, sim.pool = sim.pool, lambda: []
    explore.IMPROVED = [{"name": "more draw", "from": "2027-01-02", "way": "draw", "proof": "test"}]
    out = explore.failed(hist)
    check("only given-up ones, not built that way yet, the closest first", [r["commander"] for r in out] == list("bcdefghijklmo"))
    check("a rebuild is numbered, and drops its old way", all(r["retry"] == 1 and "group" not in r for r in out))
    explore.pick_new = lambda n, h, cb, log: [{"commander": f"new{len(h['attempts'])}-{i}", "ordinal": 1} for i in range(n)]
    hist["attempts"], seen = [], []
    for _ in range(50):
        row = explore.pick(1, hist)[0]
        seen.append(row["commander"])
        hist["attempts"].append(done | {"commander": row["commander"], "improved": row["improved"], **({"retry": 1} if row.get("retry") else {})})
    check("ten a day, after every four new ones, each once", [c for c in seen if len(c) == 1] == list("bcdefghijk") and [i for i, c in enumerate(seen) if len(c) == 1] == list(range(4, 50, 5)))
    before, hist["attempts"] = hist["attempts"], []
    row, seen = {}, []
    for _ in range(50):  # every rebuild fails: the new commanders go on
        row = explore.pick(1, hist)[0]
        seen.append(bool(row.get("retry")))
        hist["attempts"].append(done | {"commander": row["commander"], "improved": row["improved"]} | ({"retry": 1, "error": "x"} if row.get("retry") else {}))
    check("rebuilds that keep failing don't hold up the new ones", seen == [i % 5 == 4 for i in range(50)])
    hist["attempts"] = [a | {"date": "2026-01-01"} for a in before]
    check("five at a time keeps that share, and nobody gets a second one", [r["commander"] for r in explore.pick(5, hist)][4] == "l" and sum(bool(r.get("retry")) for r in explore.pick(12, hist)) == 2)
    hist["attempts"] += [{"date": d, "commander": "l", "rule": openbuild.RULE, "error": "x", "improved": "more draw", "retry": 1} for d in ("2026-01-01", "2026-01-02")]
    check("a rebuild that failed is tried again another day", "l" in [r["commander"] for r in explore.failed(hist)])
    hist["attempts"][-1] |= {"date": day}
    check("but not the same day", "l" not in [r["commander"] for r in explore.failed(hist)])
    keep_new, explore.pick_new = explore.pick_new, lambda *a: []
    check("with no new commanders left the rebuilds go on", [r["commander"] for r in explore.pick(1, hist | {"attempts": before[:3]})] == ["b"] and len(explore.pick(40, hist | {"attempts": []})) == 10)
    explore.pick_new = keep_new
    explore.IMPROVED += [{"name": "later", "from": "2027-02-01", "way": None, "proof": "test"}]
    check("an improvement waits for its day", explore.improved()["name"] == "more draw")
    hist["decks"]["b--again1"] = old("b", retry=1, built=day)
    day = "2027-02-01"
    check("a second improvement gives a second try, also to those built the first way", [(r["commander"], r["retry"]) for r in explore.failed(hist)][:2] == [("b", 2), ("c", 1)]
          and "n" in [r["commander"] for r in explore.failed(hist)])
    row = explore.pick(1, {"decks": {}, "attempts": []})[0]
    check("and comes on top of the first", (row["improved"], row["way"]) == ("later", "draw"))
    done, day = done | {"date": real}, real

    import cardbase
    explore.DECKS, way, cards = Path(tmp) / "decks", [], ["x"]
    explore.DECKS.mkdir()
    (explore.DECKS / "m.json").write_text(json.dumps({"cards": [{"name": "x"}]}))
    cardbase.load = sim.precon_cards = sim.forge_names = lambda: None
    explore.split.using = lambda w, fresh: way.append((w, fresh)) or contextlib.nullcontext()
    openbuild.build = lambda cb, name, *a, **k: {"valid": True, "slug": name, "cards": [{"name": c} for c in cards]}
    explore.add = lambda h, deck, row, log: explore.save(h) or deck["slug"]
    # A whole day through build(), one beside a chunk: 40 new commanders and 10 rebuilds on top.
    real_pick, explore.IMPROVED = explore.pick, [{"name": "more draw", "from": "2026-01-02", "way": "draw", "proof": "test"}]
    keep_on, explore.split.on = explore.split.on, lambda day: False
    explore.save({"decks": hist["decks"], "attempts": [], "events": []})
    built = [explore.build(40, 1, said.append) for _ in range(70)]
    got = explore.load()["attempts"]
    check("40 new commanders a day and 10 rebuilds on top", (len(got), sum(bool(a.get("retry")) for a in got), max(map(len, built)), built[-1]) == (50, 10, 1, []))
    check("off stays off", explore.build(0, 1, said.append) == [])
    explore.IMPROVED, explore.split.on, way[:] = [], keep_on, []
    explore.pick = lambda *a: [old("m", retry=1, improved="more draw", way="draw")]
    explore.save({"decks": {"m": old("m")}, "attempts": [], "events": []})
    check("a rebuild with the same cards doesn't count as one", explore.build(1, 1, said.append) == [] and "same cards" in said[-1])
    explore.save({"decks": {"m": old("m")}, "attempts": explore.load()["attempts"], "events": []})
    cards.append("y")
    check("a rebuild is saved beside the old list, and built the new way", (explore.build(2, 1, said.append), way) == (["m--again1"], [("draw", "more draw")] * 2))
    check("and its attempt says so", [(a["improved"], a["retry"], a["ok"]) for a in explore.load()["attempts"]] == [("more draw", 1, False), ("more draw", 1, True)])
    sim.pool = keep_pool
    openbuild.two_card_combos = lambda names, cmd: None if cmd in "cef" else [["x", "y"]] if cmd == "a" else []
    sim.COMBOS = Path(tmp) / "combos.json"
    sim.pool = lambda: [{"id": f"{c}@1", "main": [(1, "x")], "commanders": [c], "within": c != "z", "combos": sim.combos().get(f"{c}@1")} for c in "zacbefd"]
    explore.check_combos(said.append)
    check("lists are checked for combos: one failure is skipped, two in a row end it", sim.combos() == {"a@1": [["x", "y"]], "b@1": []} and "a@1 holds" in said[-1])

print("\n".join(["strength_check FAILED:"] + fails) if fails else "strength_check: all passed")
sys.exit(bool(fails))
