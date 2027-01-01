"""Offline checks for the blind predictions (predict.py): what Claude is shown, who gets a prediction, that a failure costs
nothing, and the score, on made-up games. No Claude calls, no card data, no Forge."""
import contextlib
import io
import json
import math
import os
import random
import re
import statistics
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
import explore  # noqa: E402
import feedback  # noqa: E402
import openbuild  # noqa: E402
import predict  # noqa: E402
import sim  # noqa: E402
import strength  # noqa: E402
import usage  # noqa: E402

fails = []


def check(what, got, want=True):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


tmp = Path(tempfile.mkdtemp())
sim.EXPLORE_HISTORY, sim.EXPLORE_DECKS, sim.GAMES = tmp / "history.json", tmp / "decks", tmp / "games.jsonl"
predict.LOG, usage.LOG = tmp / "predictions.jsonl", tmp / "usage.jsonl"
sim.EXPLORE_DECKS.mkdir()
card = lambda name, **kw: SimpleNamespace(name=name, **{"mana_cost": "{1}{G}", "type_line": "Creature — Elf", "power": 2.0, "toughness": None, "text": "Reach\n{T}: Add {G}."} | kw)  # noqa: E731
cards = {"Cmd": card("Cmd", text="Vigilance"), "Elf": card("Elf"), "Forest": card("Forest", mana_cost="", type_line="Basic Land — Forest", text="")}
base = SimpleNamespace(find=cards.get)
cardbase.load = lambda: base

# What Claude is shown: the printed cards, and nothing the builder or the lab says about them.
deck = {"commander": {"name": "Cmd", "reason": "SECRET"}, "plan": {"summary": "SECRET"}, "score": "SECRET", "explore_pick": {"edhrec_rank": 777, "group": "SECRET", "shape": "SECRET"},
        "cards": [{"name": "Forest", "qty": 98, "why": "SECRET", "role": "SECRET"}, {"name": "Elf", "reason": "SECRET", "warnings": "SECRET"}]}
text = predict.prompt(base, deck)
check("the prompt shows the commander", "Cmd | {1}{G} | Creature — Elf | 2/* | Vigilance" in text)
check("and each card with its count", "1 Elf | {1}{G} | Creature — Elf | 2/* | Reach {T}: Add {G}.\n98 Forest | - | Basic Land — Forest | - | " in text)
check("but nothing the builder says", "SECRET" in text or "777" in text, False)
was = predict.version()
predict.PROMPT, kept = predict.PROMPT + " ", predict.PROMPT
check("another wording is another version", predict.version() != was)
predict.PROMPT = kept

# Who gets one.
b = lambda slug, **kw: {"slug": slug, "id": f"explore-{slug}@1", "commander": slug, "built": "2026-12-25", "stage": "trial", "rule": openbuild.RULE, "kind": "ours", "combos": None} | kw  # noqa: E731
builds = [b("new"), b("played"), b("done"), b("control", kind="plain"), b("old", rule="x"), b("broken", stage="archived"), b("combo", combos=[["x", "y"]]), b("tired")]
sim.EXPLORE_HISTORY.write_text(json.dumps({"decks": {v["slug"]: v for v in builds}}))
sim.GAMES.write_text(json.dumps({"id": "g", "run": "20261225-010000", "mc": True, "seats": ["explore-played@1", "p@1"], "winner": 0}) + "\n")
for v in builds:
    (sim.EXPLORE_DECKS / f"{v['slug']}.json").write_text(json.dumps(deck))
row = lambda i, at="2026-12-25T00:00:00", **kw: {"at": at, "id": i, "commander": i, "version": "v", "model": "m", **kw}  # noqa: E731
predict.LOG.write_text("".join(json.dumps(x) + "\n" for x in [row("explore-done@1", chance=0.5)] + [row("explore-tired@1", error="x")] * predict.TRIES))


asked = []


def answer(*got):
    """Claude's next answers, in turn; an exception is raised."""
    left = list(got)

    def run(prompt, model, timeout):
        asked.append((model, timeout))
        x = left.pop(0)
        if isinstance(x, Exception):
            raise x
        usage.last.row = {"cost": 0.05, "ran": "exact-model"}
        return x
    feedback.run_claude = run


said_log: list[str] = []
os.environ["TRANSMUTE_NO_API"] = "1"
answer(RuntimeError("usage limit"), {"for": "a", "against": "b", "chance": 62})
predict.soon(base, said_log.append)
predict.finish(said_log.append)
new = predict.rows()[-2:]
check("only the new list is asked about, and once more after a failure", [(r["id"], r.get("chance"), "error" in r) for r in new], [("explore-new@1", None, True), ("explore-new@1", 0.62, False)])
check("with the model that answered and what it cost", (new[1]["model"], new[1]["cost"], new[1]["version"], len(new[1]["prompt"])), ("exact-model", 0.05, was, 64))
check("each call has its time limit, and finish() one for everything", ([m for m, _ in asked], all(170 < t <= 180 for _, t in asked)), (["opus"] * 2, True))
check("the log never shows the chance", any("62" in x for x in said_log), False)
count = len(predict.rows())
answer()
predict.new_lists(log=said_log.append)
check("a second call asks nothing", len(predict.rows()), count)
late = b("late")
kept_history, predict.history = predict.history, lambda: [late]
predict.now["until"] = time.time() + 5
predict.new_lists(base, said_log.append)
check("no call is started with no time left, and that isn't a failure", len(predict.rows()), count)
predict.now["until"] = math.inf
answer(*[RuntimeError("down")] * 20)
(sim.EXPLORE_DECKS / "late.json").write_text(json.dumps(deck))
for _ in range(predict.TRIES + 2):
    predict.new_lists(base, said_log.append)
check("one try a round, and no more than TRIES", len(predict.rows()), count + predict.TRIES)


# Claude hangs: finish() is over in time, also for the rounds queued before it, and a build's round leaves older lists alone.
def hang(prompt, model, timeout):
    hung.append(timeout)
    time.sleep(min(timeout, 5) / 50)
    raise RuntimeError("timeout")


hung, was_limit, predict.TIMEOUT = [], predict.TIMEOUT, 21
feedback.run_claude, many = hang, []
predict.history = lambda: list(many)
for i in range(3):
    many.append(b("new", id=f"explore-hang{i}@1"))
    predict.soon(base, said_log.append)
    predict.BESIDE.submit(int).result()
check("a build's round asks only about lists not asked about yet", len(hung), 3)
time_was, predict.time = predict.time, SimpleNamespace(time=lambda: time.time() + (30 if len(hung) > 3 else 0))
many += [b("new", id=f"explore-more{i}@1") for i in range(12)]
predict.finish(said_log.append)
check("finish() starts no call after its time", 4 <= len(hung) <= 3 + 2 * predict.WORKERS)
predict.time, predict.TIMEOUT, predict.now["until"] = time_was, was_limit, math.inf
together = []


def slow(prompt, model, timeout):
    together.append(1)
    time.sleep(0.05)
    return {"chance": 50}


feedback.run_claude, predict.history = slow, lambda: [b("new", id="explore-twice@1")]
predict.soon(base, said_log.append)
predict.soon(base, said_log.append)
predict.finish(said_log.append)
check("two rounds at once don't ask twice", len(together), 1)
predict.history = kept_history
usage.log_call([], {"modelUsage": {"helper": {"outputTokens": 5}, "judge": {"outputTokens": 900}}, "total_cost_usd": 0.07}, "opus")
check("the exact model is the one that wrote the answer", (usage.last.row["ran"], usage.last.row["cost"]), ("judge", 0.07))

# A failure never reaches the build or the games.
for bad in ({}, {"chance": "60%"}, {"chance": 0.6}, {"chance": 61.5}, {"chance": 100}, {"chance": True}, {"chance": None}):
    answer(bad)
    got = predict.ask(base, builds[0])
    check(f"{bad} is no answer, and the log doesn't show it", ("error" in got, "6" in got.get("error", "").replace("99", "")), (True, False))
check("nor is a card without data", "no card data" in predict.ask(SimpleNamespace(find=lambda n: None), builds[0])["error"])
check("nor a deck file that is gone", "error" in predict.ask(base, b("gone")))
os.environ["TRANSMUTE_NO_API"] = "0"
answer({"chance": 50})
check("nor anything that could reach the API", "API" in predict.ask(base, builds[0])["error"])
os.environ["TRANSMUTE_NO_API"] = "1"
predict.LOG = tmp / "predictions.jsonl" / "no-folder"
check("nor a log that can't be written", predict.new_lists(base, said_log.append) is None and "skipped" in said_log[-1])
predict.LOG = tmp / "predictions.jsonl"

# A rebuilt deck is another list.
again = predict.due([b("new", id="explore-new@2")], predict.rows(), set())
check("a rebuilt deck gets its own", [v["id"] for v in again], ["explore-new@2"])

# The score: seasons where the true strengths are known, judged by someone who can tell and by someone who can't. Few games a list:
# the lab stops a list as soon as it is settled.
def season(seed, n=60, games=700):
    rng = random.Random(seed)
    precons = {f"p{i}@1": (i - 9.5) / 10 for i in range(20)}
    ours = {f"explore-d{i}@1": rng.gauss(-0.3, 0.6) for i in range(n)}
    true, out = precons | ours, []
    for _ in range(games):
        seats = [*rng.sample(list(ours), 3), rng.choice(list(precons))]
        out.append({"run": "20261226-000000", "mc": True, "seats": seats, "winner": rng.choices(range(4), [math.exp(true[s]) for s in seats])[0]})
    return rng, precons, ours, out


pairs = lambda c: [(x["said"], x["odds"]) for x in c["lists"]]  # noqa: E731
wins, draws = 0, 0
for seed in range(3):
    rng, precons, ours, games = season(seed)
    good = predict.compare([row(k, chance=0.85 if v > 0 else 0.12) for k, v in ours.items()], [], games, set(precons))
    poor = predict.compare([row(k, chance=rng.choice([0.1, 0.35, 0.6, 0.85])) for k in ours], [], games, set(precons))
    wins += predict.better(pairs(good))[1] > 0
    draws += predict.better(pairs(poor))[1] <= 0
    if seed == 0:
        check("the report says who can judge", ["can judge a deck on sight" in "".join(predict.report(c)) for c in (good, poor)], [True, False])
check("a good judge beats the guess, a random one doesn't", (wins, draws), (3, 3))

# The parts, in numbers worked out by hand.
check("odds: from 1 in 3 to 2 in 3 is four times likelier", round(predict.odds(2 / 3, 1 / 3), 9), 4.0)
check("saying more counts more when it's so, and costs when it isn't", [round(math.exp(predict.fits(p, o)), 9) for p, o in ((0.5, 4), (1, 4), (0.5, 0.2), (0, 0.2))], [2.5, 4.0, 0.6, 1.0])
check("the share that fits: three lists surely good, one surely bad", round(predict.share([1e6, 1e6, 1e6, 1e-6]), 2), 0.75)
check("saying that share to all gains nothing", abs(predict.better([(0.75, o) for o in (1e6, 1e6, 1e6, 1e-6)])[0]) < 1e-3)
mix = [(0.9, 8.0)] * 12 + [(0.9, 0.1)] * 5 + [(0.2, 0.3)] * 13
g, lo, hi = predict.better(mix)
deviation = (sum((x - g) ** 2 for x in (predict.fits(p, o) - predict.fits(predict.share([o for _, o in mix]), o) for p, o in mix)) / len(mix) ** 2) ** 0.5
check("the range is about a 90% one", 2.6 < (hi - lo) / deviation < 4.0)
check("strong over weak, a tie is half", predict.order([0.9, 0.5], [0.5, 0.1]), 0.875)

# Which lists count.
k = list(ours)
games += [{"run": "20261227-000000", "mc": True, "seats": [k[0], k[3], "p0@1", "p1@1"], "winner": 2}] + [
    {"run": "20261220-000000", "mc": False, "seats": ["explore-weak@1", "p0@1"], "winner": 0}] * 20
part = predict.compare([row(k[0], "2026-12-26T00:00:01", chance=0.5), row(k[3], "2026-12-26T00:00:00", chance=0.5), row(k[1], chance=0.5),
                        row(k[1], "2026-12-25T00:00:01", chance=0.9), row("explore-idle@1", chance=0.5), row("explore-weak@1", "2026-12-19T00:00:00", chance=0.5), row(k[2], error="x")],
                       [b("d2", id=k[2]), b("before", built="2026-12-01"), b("broken", id=k[4], stage="archived"), b("combo", id=k[5], combos=[["x", "y"]])], games, set(precons))
check("one made after its first game's run began, or as it began, doesn't count, and neither does one with few games of the strong AI",
      (part["late"], part["few"], [(x["id"], x["said"]) for x in part["lists"]]), (sorted([k[0], k[3]]), ["explore-idle@1", "explore-weak@1"], [(k[1], 0.5)]))
check("a list whose call failed is named, not one from before or one that can't play", part["none"], [k[2]])
check("nor one that had played before the predictions began", [v["id"] for v in predict.missed([row("x", "2026-12-25T12:00:00")], [b("a"), b("c")], {"explore-a@1": "2026-12-25T11:00:00"})], ["explore-c@1"])
decks = {i: {"id": i, "source": f"{'forge' if i[0] == 'p' else 'explore'}:{i.split('@')[0].removeprefix('explore-')}"} for i in [*precons, *ours]}
lab = strength.of_field([g for g in games if g["mc"]], decks)
check("the chances are the lab's own", [round(x["truth"] - lab[x["id"]]["chance"], 9) for x in part["lists"]], [0.0])
check("with the strength behind them", [round(strength.phi(x["edge"] / x["sd"]) - x["truth"], 9) for x in part["lists"]], [0.0])
check("too few lists is no error", predict.report(part)[-1], "Too few to compare.")
now, usage.now = usage.now, lambda: "2026-12-30T23:59:59"
try:
    predict.score()
    check("the chances stay closed until Dec 31", False)
except SystemExit as e:
    check("the chances stay closed until Dec 31", "stay closed" in str(e))
usage.now, sim.RANKINGS = lambda: "2026-12-31T00:00:00", tmp / "rankings.json"
sim.RANKINGS.write_text(json.dumps({"decks": [{"id": i, "kind": "precon" if i in precons else "explore"} for i in [*precons, *ours]]}))
sim.GAMES.write_text("".join(json.dumps(g) + "\n" for g in games))
predict.LOG.write_text("".join(json.dumps(row(i, chance=0.85 if v > 0 else 0.12, model="m" if n % 2 else "n")) + "\n" for n, (i, v) in enumerate(ours.items())))
with contextlib.redirect_stdout(io.StringIO()) as shown:
    predict.score()
    predict.status()
shown = shown.getvalue()
check("from then on the whole report prints, also for each model that answered", (shown.count("better than a guess."), "Only prompt v, answered by n" in shown, "60 lists predicted (0 too late" in shown), (3, True, True))
want = [x["truth"] for x in predict.compare(predict.rows(), [], games, set(precons))["lists"]]
check("with the same chances", all(f"{t:4.0%}" in shown for t in want))
usage.now = now

# The corrected chances and their fresh test.
check("the correction, at the numbers the docs give", [round(predict.corrected(p), 2) for p in (0.5, 0.7, 0.8)], [0.14, 0.47, 0.71])
check("it never changes the order", [predict.corrected(i / 100) for i in range(1, 100)] == sorted(predict.corrected(i / 100) for i in range(1, 100)))
start = (-0.1, 0.6)


def seen(strength_, sd, i, start=start):
    """A list as the lab's fit shows it: what its games say (strength_, sd), pulled towards the lab's starting guess."""
    w, w0 = 1 / sd ** 2, 1 / start[1] ** 2
    return {"id": f"explore-f{i}@1", "edge": (strength_ * w + start[0] * w0) / (w + w0), "sd": (w + w0) ** -0.5}


def january(seed, n, right=True):
    rng, out = random.Random(seed), []
    for i in range(n):
        p = min(0.95, max(0.2, rng.gauss(0.7, 0.13)))
        want = statistics.NormalDist().inv_cdf(predict.corrected(p) if right else p)
        sd = rng.choice([0.25, 0.4, 0.6])
        out.append({**seen(0.5 * (want + rng.gauss(0, 1)) + rng.gauss(0, sd), sd, i), "said": p})
    return out


def group(mean, spread, sd, n=400):
    return [seen(random.Random(i).gauss(mean, spread) + random.Random(-i - 1).gauss(0, sd), sd, i) for i in range(n)]


# Few games a list, so the lab's guess weighs a lot: true shares of 2%, 50%, 98%, and 75% with a wide spread.
shares = [predict.level_share(group(m, s, 0.6), start) for m, s in ((-0.6, 0.3), (0, 0.3), (0.6, 0.3), (0.8, 1.2))]
check("a group's share comes from its games, not from the lab's guess", [abs(a - b) < 0.07 for a, b in zip(shares, (0.02, 0.5, 0.98, 0.75))], [True] * 4)
other = (-1.2, 0.45)
same = [seen(random.Random(i).gauss(0.2, 0.7), 0.6, i, by) for by in (start, other) for i in range(300)]
check("whatever that guess is, the answer is the same", abs(predict.level_share(same[:300], start) - predict.level_share(same[300:], other)) < 1e-6)
lab_says = sum(strength.phi(x["edge"] / x["sd"]) for x in group(0.6, 0.3, 0.6)) / 400
check("where the lab's chances alone would be far off", lab_says < 0.85)
results = [predict.holds(january(i, predict.FRESH_LISTS, right), start)[1] <= predict.FRESH_GAP for right in (True, False) for i in range(6)]
check("the test passes when the correction is right, not when Claude was right all along", (sum(results[:6]) >= 5, sum(results[6:])), (True, 0))
parts, gap = predict.holds(january(1, 200), start)
check("three equal groups, by what Claude said", ([g[0] for g in parts], parts[0][1] < parts[1][1] < parts[2][1]), ([66, 67, 67], True))
check("the gap doesn't cancel out between groups", round(gap, 9), round(sum(abs(g[2] - g[3]) for g in parts) / 3, 9))

# fresh(): which lists, until when, and both verdicts.
listing = lambda n, at, **kw: row(f"explore-j{n}@1", at, chance=0.8, version=predict.FITTED, model="judge", **kw)  # noqa: E731
december = [listing(900, "2026-12-26T00:00:00")]
rs = december + [listing(n, f"2027-01-02T00:00:{n:02d}") for n in range(10)]
rs[1]["model"], rs[2]["version"] = "another", "another"
rs.append(listing(11, "2026-12-31T23:00:00") | {"version": "another"})  # a late change in December isn't what was fitted
built = [b(f"j{n}") for n in range(10)]
built[3]["stage"], built[4]["combos"], built[5]["retry"] = "archived", [["x", "y"]], 1
lost_all = [{"run": "20270102-000100", "at": "2027-01-02T01:00:00", "seats": ["explore-j2@1", "explore-j7@1", "p0@1"], "winner": 2}]
predict.FRESH_LISTS = 2
taken, why = predict.fresh_lists(rs, built, lost_all, {"explore-j6@1": [["x", "y"]]})
check("it takes the first lists that can play, asked as in December, whatever their results", [r["id"] for r in taken], ["explore-j2@1", "explore-j7@1"])
check("and counts the rest by reason", dict(why), {"asked another way or answered by another model": 2, "can't play": 3, "second builds": 1})
late = predict.fresh_lists(rs, built, [{**lost_all[0], "run": "20270102-000001"}], {})[1]
check("one predicted after its first run began is out", late["predicted too late"], 2)
many = [{"at": f"2027-01-{d:02d}T00:00:00", "seats": ["a", "b"] if d <= 15 else ["b"]} for d in range(1, 20)]
usage.now = lambda: "2027-01-18T00:00:00"
check("games count until three days after the last list has 15", predict.cut_off({"a", "b"}, many), "2027-01-18T00:00:00")
check("not while one is short of them", predict.cut_off({"a", "c"}, many), None)
usage.now = lambda: "2027-01-17T23:59:59"
check("and not before those days are over", predict.cut_off({"a", "b"}, many), None)


def printed(f):
    with contextlib.redirect_stdout(io.StringIO()) as text:
        try:
            f()
        except SystemExit as e:
            return str(e)
    return text.getvalue()


predict.FRESH_LISTS, usage.now = 60, lambda: "2027-02-01T00:00:00"
base_games = [g | {"run": "20270105-000000", "at": "2027-01-05T00:00:00"} for g in games if g["mc"]]
save_games = lambda gs: sim.GAMES.write_text("".join(json.dumps(g) + "\n" for g in gs))  # noqa: E731
write = lambda rs: predict.LOG.write_text("".join(json.dumps(r) + "\n" for r in rs))  # noqa: E731
sim.EXPLORE_HISTORY.write_text(json.dumps({"decks": {i: b(i, id=i) for i in ours} | {"later": b("later", built="2027-01-03")}}))
sim.COMBOS = tmp / "none.json"
save_games(base_games)
asked_in = lambda chance: december + [row(i, f"2027-01-02T00:{n // 60:02d}:{n % 60:02d}", chance=chance(v), version=predict.FITTED, model="judge") for n, (i, v) in enumerate(ours.items())]  # noqa: E731
write(asked_in(lambda v: 0.9 if v > 0 else 0.4))
yes = printed(predict.fresh)
save_games(base_games + [{**base_games[0], "at": "2027-01-20T00:00:00", "seats": [k[0], "p0@1"], "winner": 1}] * 300)
check("games after that change nothing", printed(predict.fresh), yes)
save_games(base_games)
write(asked_in(lambda v: 0.95))
no = printed(predict.fresh)
check("both verdicts", [x.strip().split(": the correction ")[-1] for x in (yes, no)], ["holds.", "doesn't hold."])
write(asked_in(lambda v: 0.9)[:-1])
check("it stays closed until every list is in, and says what it left out", printed(predict.fresh).startswith("59 of 60 lists so far. Left out: none."))
check("the December score leaves January alone", (lambda t: ("0 lists scored" in t, "0 built since" in t, "explore-" in t))(printed(predict.score)), (True, True, False))
usage.now = now

# Kept apart: only explore.py's command starts it, and nothing reads the file.
root = Path(__file__).resolve().parent.parent
users = [p.name for p in [*root.glob("pipeline/*.py"), *root.glob("scripts/*"), *root.glob("src/**/*.ts*")]
         if p.is_file() and p.name not in ("predict.py", "predict_check.py")
         and re.search(r"predictions\.jsonl|(import|from) predict\b|import .*\bpredict\b", p.read_text(errors="ignore"))]
check("only explore.py knows of the predictions", users, ["explore.py"])
calls = []
explore.load = lambda: {"decks": {}, "attempts": [], "events": []}
keep = explore.pick, explore.add, explore.save, openbuild.build, openbuild.plain, sim.precon_cards, sim.forge_names
explore.pick = lambda n, h, cb, log, new: [{"commander": c, "ordinal": 1} for c in ("fine", "invalid")]
explore.add = lambda h, deck, row, log: calls.append(row["commander"]) or row["commander"]
explore.save, sim.precon_cards, sim.forge_names = lambda h: None, dict, set
openbuild.build, openbuild.plain = lambda cb, c, *a, **kw: {"valid": c == "fine", "slug": c}, lambda *a: {"valid": False}
explore.build(1000, 2, said_log.append, after=lambda cb, log: calls.append("after"))
check("a build calls it once a deck is saved, and only then", calls, ["fine", "after"])
explore.pick, explore.add, explore.save, openbuild.build, openbuild.plain, sim.precon_cards, sim.forge_names = keep
calls = []
predict.soon, predict.finish = "soon", lambda: calls.append("finish")
explore.check_combos, explore.build = lambda: None, lambda n, now, after: calls.append(after)
os.environ.pop("TRANSMUTE_NO_API")
sys.argv = ["explore.py", "build"]
explore.main()
check("it asks after each build, and before the next games, with the API off", (calls, os.environ["TRANSMUTE_NO_API"]), (["soon", "finish"], "1"))
check("and nothing else in it", re.findall(r"predict\.\w+", Path(explore.__file__).read_text()), ["predict.soon", "predict.finish"])

print("\n".join(["predict_check FAILED:"] + fails) if fails else "predict_check: all passed")
sys.exit(bool(fails))
