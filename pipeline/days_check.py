"""Offline checks for the hit rate by day (days.py) and the Claude guardrail (usage.py). No Claude calls, no card data."""
import json
import os
import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import budget  # noqa: E402
import cardbase  # noqa: E402
import days  # noqa: E402
import explore  # noqa: E402
import feedback  # noqa: E402
import openbuild  # noqa: E402
import recap  # noqa: E402
import sim  # noqa: E402
import strength  # noqa: E402
import usage  # noqa: E402

budget.started = lambda: False  # these checks are about the numbers they ask for; stylelab_check.py turns the clock past the start

fails = []


def check(what, got, want=True):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


# Where a commander's testing stands.
v = lambda chance, games, checked=True: {"chance": chance, "games": games, "checked": checked}  # noqa: E731
for lists, want in [([v(0.95, 40)], "counted"), ([v(0.3, 0)], "waiting"), ([v(0.05, 6)], "playing"), ([v(0.05, 20)], "given up"),
                    ([v(0.05, 20), v(0.4, 30)], "playing"), ([v(0.05, 20), v(0.93, 60)], "counted"), ([v(0.6, strength.MOST)], "given up"),
                    ([v(0.95, 40, False)], "provisional"), ([v(0.95, 40, False), v(0.92, 40)], "counted"), ([v(0.05, 20, False)], "given up")]:
    check(f"status of {lists}", strength.status(lists), want)

# What a call logs: the CLI's stream, the older plain answer, and a stream without the weekly limit.
tmp = Path(tempfile.mkdtemp())
usage.LOG, days.LOG = tmp / "usage.jsonl", tmp / "days.jsonl"
limit = {"type": "rate_limit_event", "rate_limit_info": {"rateLimitType": "five_hour", "unifiedWindows": {"seven_day": {"utilization": 0.28, "resetsAt": 1000000}}}}
done = {"type": "result", "result": '{"a": 1}', "total_cost_usd": 0.05, "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 1}}
cli = tmp / "claude"
os.environ.pop("ANTHROPIC_API_KEY", None)
feedback._claude_bin = lambda: str(cli)


def fake(*lines):
    cli.write_text("#!/usr/bin/env python3\n" + "".join(f"print({json.dumps(x)!r})\n" for x in lines))
    cli.chmod(0o755)


fake(done)
check("the site's calls aren't logged", (feedback.run_claude("x"), usage.rows()), ({"a": 1}, []))
os.environ["TRANSMUTE_USAGE"] = "lab"
fake({"type": "system"}, limit, done)
check("the lab's calls are", feedback.run_claude("x"), {"a": 1})
row = usage.rows()[0]
check("with tokens and the weekly percent", [row[k] for k in ("in", "out", "cached", "cost", "week")], [10, 5, 101, 0.05, 28.0])
fake(done)
feedback.run_claude("x")
check("no weekly percent is no error", "week" not in usage.rows()[1])
fake({**done, "is_error": True, "result": "usage limit"})
try:
    feedback.run_claude("x")
    check("a failed call still fails", False)
except RuntimeError as e:
    check("a failed call still fails, and is logged", (str(e), len(usage.rows())), ("usage limit", 3))

fake("not json", limit, {**done, "usage": {"input_tokens": 1, "cache_read_input_tokens": None}})
check("odd lines and missing counts don't cost the answer", (feedback.run_claude("x"), usage.rows()[3]["cached"]), ({"a": 1}, 0))
real, usage.write = usage.write, lambda row: 1 / 0
check("nor does a log that can't be written", feedback.run_claude("x"), {"a": 1})
usage.write = real
cli.write_text("#!/usr/bin/env python3\nprint('{\"type\": \"result\", \"result\": \"{\\\\\"a\\\\\": 1}\u2028\"}')\n")
check("another line separator in an answer doesn't lose it", feedback.run_claude("x"), {"a": 1})
fake({"type": "result", "subtype": "error_during_execution", "is_error": True, "total_cost_usd": 0.1})
try:
    feedback.run_claude("x")
    check("an error without an answer still fails", False)
except RuntimeError as e:
    check("and is logged", (str(e), usage.rows()[-1]["cost"]), ("claude CLI failed", 0.1))
usage.LOG.write_text(usage.LOG.read_text() + '{"at": "2026-12-24T01", "kind": "call", "cost": "1"}\n')
check("a row with a wrong type is skipped", all(r["cost"] != "1" for r in usage.rows()))
cli.write_text("#!/bin/sh\nexec sleep 5\n")
try:
    feedback.run_claude("x", timeout=0.2)
    check("a call that times out still fails", False)
except feedback.subprocess.TimeoutExpired:
    check("a call that times out is logged", usage.rows()[-1].get("timeout"))

# The games' share of the weekly limit. The lab costs 1 a point; at night it is alone, by day other work adds to the account.
call = lambda at, cost, week=None, resets=1000000: {"at": at, "kind": "call", "in": 1, "out": 1, "cached": 0, "cost": cost, **({} if week is None else {"week": week, "resets": resets})}  # noqa: E731
night = [call(f"2026-12-25T{h:02}:00:00", 1, 20 + h) for h in range(10)]
day = [call(f"2026-12-25T{10 + h:02}:00:00", 1, 29 + 4 * (h + 1)) for h in range(5)]
d = usage.days(night + day)["2026-12-25"]
check("the account's rise is measured", d["account"], 29.0)
check("the games' part leaves the other work out", 14 <= d["games"] <= 16)
check("without the weekly percent there is no share", (usage.days([call("2026-12-25T01:00:00", 1)])["2026-12-25"]["games"], usage.days([])), (None, {}))
check("a small rise says nothing about the games yet", "isn't known yet" in usage.says(usage.days(night[:3])["2026-12-25"]))
hour = lambda h: f"2026-12-26T{h:02}:00:00"  # noqa: E731
week = usage.days([call(hour(1), 1, 90), call(hour(2), 1, 80), call(hour(6), 1, 3, 2000000), call(hour(7), 1, 91), call(hour(8), 1, 4, 2000000)])["2026-12-26"]
check("a new week starts at 0, and an old reading that comes late changes nothing", week["account"], 4.0)
late = usage.days([call(hour(1), 1, 40), call(hour(2), 1, 43), call(hour(3), 0, 41), call(hour(4), 1, 43)])["2026-12-26"]
check("a stale reading isn't a new week", late["account"], 3.0)
wrong = usage.days([call(hour(1), 1, 26), call(hour(2), 0, 95)] + [call(hour(3 + i), 1, 27 + i) for i in range(8)])["2026-12-26"]
check("one wrong high reading doesn't blind the guardrail", wrong["account"], 72.0)
rng = random.Random(3)
share = []
for _ in range(20):  # a day of real use: 14 points by the games, spread over 48 chunks, and the owner's own work by day
    used, log = 20.0, []
    for i in range(96):
        used += 14 / 48 + (rng.random() if 28 <= i % 48 < 44 else 0)
        log.append(call(f"2026-12-{26 + i // 48}T{i % 48 // 2:02}:{i % 2 * 3}0:00", rng.uniform(0.5, 1.5), int(used)))
    share.append(usage.days(log)["2026-12-27"]["games"])
check(f"the estimate is about right with other work mixed in ({min(share):.1f} to {max(share):.1f} for 14)", 10.5 <= min(share) and max(share) <= 17.5)
session = [{"at": f"2026-12-25T0{h}:00:00", "kind": "session", "id": "s", "cost": c} for h, c in ((1, 2), (2, 5))]
check("a session's running total counts once", usage.days(session)["2026-12-25"]["cost"], 5.0)

# Past the guardrail no new build starts.
usage.LIFTED, explore.PUSH, lifted, push = set(), {}, usage.LIFTED, explore.PUSH
usage.now = lambda: "2026-12-25T15:00:00"
usage.LOG.write_text("".join(json.dumps(r) + "\n" for r in night + day) + '{"at": "2026-12-25T15')  # and a line cut off by a stop
said: list[str] = []
explore.load = lambda: {"decks": {}, "attempts": [], "events": []}
check("past the guardrail builds pause", (explore.build(40, 1, said.append), "no more builds today" in said[-1]), ([], True))
usage.LOG.write_text("".join(json.dumps(r) + "\n" for r in night))
check("under it they don't", usage.paused(), None)

# Dec 25, 2026: 100 new commanders, five beside a chunk, no guardrail. Dec 26: 300, also without. The day after, all as before.
usage.LOG.write_text("".join(json.dumps(r) + "\n" for r in night + day))
check("the limit was reached", usage.paused() is not None)
usage.LIFTED, explore.PUSH = lifted, push
check("on the day of the first push it is lifted", (usage.paused(), usage.paused("2026-12-25"), lifted), (None, None, {"2026-12-25", "2026-12-26"}))
usage.now = lambda: "2026-12-26T00:10:00"
shown = lambda day: days.section(days.table({day: {"day": day, "at": day, "games": 0, "star": 0, "counted": [], "given_up": [], "playing": 0, "waiting": 0}}))[-1]  # noqa: E731
check("the report says which day had no guardrail, while it shows that day", ("(not on 2026-12-25, nor" in shown("2026-12-25"), "not on" in shown("2027-01-20")), (True, False))
keep = explore.today, explore.load, explore.save, explore.pick, explore.add, openbuild.build, openbuild.plain, cardbase.load, sim.precon_cards, sim.forge_names
date, clock = "2026-12-25", [0.0]
h: dict = {"decks": {}, "attempts": [], "events": []}
explore.today, explore.load, explore.save = lambda: date, lambda: h, lambda h: None
explore.pick = lambda n, h, cb, log, new: [{"commander": f"C{len(h['attempts']) + i}", "ordinal": 1} for i in range(n)]
explore.add = lambda h, deck, row, log: deck["slug"]
cardbase.load = sim.precon_cards = sim.forge_names = lambda: None


def made(cb, name, *a, **k):
    clock[0] += minutes * 60
    if broken:
        raise RuntimeError("Claude rated too few of the cards")
    return {"valid": True, "slug": name}


openbuild.build, openbuild.plain = made, lambda *a: {"valid": False}
real_time, explore.time = explore.time, type("T", (), {"time": staticmethod(lambda: clock[0]), "strftime": time.strftime})
minutes, broken = 2, False
check("five beside a chunk on the day", len(explore.build(40, 1, said.append)), 5)
minutes = 11
check("fewer when they are slow: the games don't wait", len(explore.build(40, 1, said.append)), 2)
minutes = 2
total = 7 + sum(len(explore.build(40, 1, said.append)) for _ in range(30))
check("100 that day, and no more", (total, explore.build(40, 1, said.append)), (100, []))
check("builds turned off stay off", (explore.quota(0, 1), explore.quota(0)), ((0, 1), (0, None)))
date = "2026-12-26"
check("Dec 26: 300, five beside a chunk", (len(explore.build(40, 1, said.append)), 5 + sum(len(explore.build(40, 1, said.append)) for _ in range(80))), (5, 300))
date = "2026-12-27"
check("the day after: one beside a chunk, 40 a day", (len(explore.build(40, 1, said.append)), 1 + sum(len(explore.build(40, 1, said.append)) for _ in range(60))), (1, 40))
date, h["attempts"] = "2026-12-26", []
for _ in range(50):
    explore.build(40, 1, said.append)
date = "2026-12-27"
check("what a push fell short of comes the next day, at its pace", (len(explore.build(40, 1, said.append)), 5 + sum(len(explore.build(40, 1, said.append)) for _ in range(60))), (5, 90))
check("a past day's text goes by that day", ("off that day" in usage.says({"calls": 1, "tokens": 0, "account": 30.0, "games": 20.0}, "2026-12-26"), "is 14%" in usage.says({"calls": 1, "tokens": 0, "account": 30.0, "games": 20.0}, "2026-12-27")), (True, True))
# The guardrail is off for the 300, also for those that come a day late, and on again right after them.
h["attempts"], date = [], "2026-12-26"
usage.LOG.write_text("".join(json.dumps(r | {"at": r["at"].replace("2026-12-25", "2026-12-26")}) + "\n" for r in night + day))
usage.now = lambda: f"{date}T23:10:00"
for _ in range(57):
    explore.build(40, 1, said.append)
check("past 14% the 300 go on", explore.made(h, date), 285)
del h["attempts"][-3:]
usage.LIFTED = lifted - {"2026-12-26"}
check("without the lift they would pause", (usage.paused() is not None, explore.build(40, 1, said.append)), (True, []))
usage.LIFTED, late = lifted, usage.LOG.read_text()
usage.LOG.write_text(late.replace("2026-12-26", "2026-12-27").replace("2026-12-25", "2026-12-26"))
date = "2026-12-27"
got = [len(explore.build(40, 1, said.append)) for _ in range(10)]
check("the last 18 come the next day, past 14% too, and then the limit holds", (got, usage.paused() is not None), ([5, 5, 5, 3, 0, 0, 0, 0, 0, 0], True))
usage.LOG.write_text("")
check("under it the day's 40 follow", sum(len(explore.build(40, 1, said.append)) for _ in range(60)), 40)
date = "2026-12-28"
check("and only then", sum(len(explore.build(40, 1, said.append)) for _ in range(60)), 40)
check("off stays off after a push too", explore.quota(0, 1, {"attempts": []}), (0, 1))
date, h["attempts"], keep_made = "2026-12-25", [], openbuild.build


def past_midnight(*a, **k):
    global date
    date = "2026-12-26"
    return made(*a, **k)


openbuild.build = past_midnight
check("a chunk that runs past midnight starts no more", (len(explore.build(40, 1, said.append)), "new day" in said[-1]), (1, True))
openbuild.build = keep_made
date, broken, h["attempts"] = "2026-12-25", True, []
check("two failures in a row stop the rest for an hour", (explore.build(40, 1, said.append), len(h["attempts"]), explore.build(40, 1, said.append), len(h["attempts"])), ([], 2, [], 2))
explore.time = real_time
explore.today, explore.load, explore.save, explore.pick, explore.add, openbuild.build, openbuild.plain, cardbase.load, sim.precon_cards, sim.forge_names = keep

# The hit rate, day by day.
snap = lambda day, counted, given_up, playing: {"day": day, "at": f"{day}T10", "games": 9, "star": 1, "counted": counted, "given_up": given_up, "playing": playing, "waiting": 0}  # noqa: E731
rows = days.table({"2026-12-25": snap("2026-12-25", ["a"], ["b", "c", "d"], 30), "2026-12-26": snap("2026-12-26", ["a", "e", "f"], ["b", "c", "d", "g", "h"], 40),
                   "2026-12-27": snap("2026-12-27", ["a", "e"], ["b", "c", "d", "g", "h"], 41)})
check("the rate leaves out who is still playing", [r["rate"] for r in rows], [25.0, 37.5, 28.6])
check("a day's rate is over who finished that day", [r["rate_day"] for r in rows], [25.0, 50.0, None])
check("the report says it", "**29% of the new commanders whose testing is finished made it: 2 of 7." in "\n".join(days.section(rows)))
star = {"proven": 1, "new": {"a": "counted", "b": "given up", "c": "given up", "d": "playing", "e": "counted"}, "led": ["a", "b", "d"]}
mixed = days.table({"x": days.snapshot("x", [], star)})
check("the picks by decks led have their own hit rate", (mixed[0]["led"], mixed[0]["rate"], "decks (since Dec 25): 50%, 1 of 2." in "\n".join(days.section(mixed))), ([1, 1], 50.0, True))
check("no such line before any of them finished", "since Dec 25" in "\n".join(days.section(rows)), False)
check("nobody finished is no error", days.says(days.table({"x": snap("x", [], [], 3)})[0]), "No new commander has finished testing yet; 3 still playing.")
again = days.table({"1": snap("1", ["a"], [], 1), "2": snap("2", [], [], 2), "3": snap("3", ["a"], [], 1)})
check("a commander that slips and comes back is new once", [r["new_counted"] for r in again], [1, 0, 0])
held = days.table({"x": snap("x", ["a"], ["b"], 3) | {"provisional": 2}})[0]
check("provisional ones are left out of the rate, and said", (held["rate"], "2 more passed and only wait for the combo check, so the rate reads low." in days.says(held)), (50.0, True))
line = recap.day_lines({"days": rows})
check("the email has the hit rate and the last full day's Claude", (line[0], line[1].startswith("Claude on Dec 26: ")),
      ("29% of the new commanders whose testing is finished made it: 2 of 7. 41 still playing.", True))
check("and a row a day, the newest first", recap.day_rows({"days": rows}), [("Dec 27 so far", 0, 0, "none finished"), ("Dec 26", 2, 2, "50%"), ("Dec 25", 1, 3, "25%")])
check("one day alone gets no table", recap.day_rows({"days": rows[:1]}), [])
check("and old rankings without days still work", recap.day_lines({"days": []}), [])

# History: today's line is rewritten, past ones never, and a missed day is worked out from the games.
decks = {f"p{i}@1": {"id": f"p{i}@1", "source": f"forge:p{i}", "commanders": [f"p{i}"]} for i in range(4)}
decks["explore-n@1"] = {"id": "explore-n@1", "source": "explore:n", "commanders": ["n"], "within": True, "drawn": True}
game = lambda at, i=0: {"at": at, "seats": ["explore-n@1", "p0@1", "p1@1", "p2@1"], "winner": 1 + i % 3}  # noqa: E731
gs = [game("2026-01-01T10")] * 3 + [game("2026-01-02T10", i) for i in range(30)]
kept = snap("2026-01-01", ["kept"], [], 1) | {"final": True}
days.LOG.write_text("".join(json.dumps(r) + "\n" for r in (kept, kept | {"at": "2026-01-05", "counted": ["later"]}, snap("2026-01-02", [], [], 1))) + "{\"day")
for _ in range(2):
    out = days.update(gs, decks, strength.north_star(gs, decks))
check("a settled day stays as it was, and the first to settle it wins", out["2026-01-01"]["counted"], ["kept"])
check("a day is settled from all its games once it is over", (out["2026-01-02"]["games"], out["2026-01-02"]["given_up"]), (30, ["n"]))
check("one line a day", len(days.LOG.read_text().splitlines()), 3)

print("\n".join(["days_check FAILED:"] + fails) if fails else "days_check: all passed")
sys.exit(bool(fails))
