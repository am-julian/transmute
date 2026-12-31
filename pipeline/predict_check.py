"""Offline checks for the blind predictions (predict.py): what Claude is shown, who gets a prediction, that a failure costs
nothing, and the score, on made-up games. No Claude calls, no card data, no Forge."""
import contextlib
import io
import json
import math
import os
import random
import re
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
