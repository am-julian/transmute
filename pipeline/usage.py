#!/usr/bin/env python3
"""How much Claude the lab uses, and the guardrail on it: the games may use up to CAP percent of the plan's weekly limit in a
day (Dec 24, 2026), except on a LIFTED day. Past that, no more new builds that day. The games go on, since they need no Claude.

  python3 pipeline/usage.py today                      today's numbers, and whether new builds are paused
  python3 pipeline/usage.py session COST [--week P --resets T]
                                                       log the shift session's own use so far (sim/LAB.md, step 4): its
                                                       usage.cost_usd, and the weekly limit's percent and reset time, if known

Measured, in data/sims/usage.jsonl:
  - every Claude call the builds and studies make: tokens, and what the CLI says it would cost at list prices. Nothing is paid:
    the plan covers it. Cost is only used to weigh one kind of token against another.
  - the session that runs the shift, when it can read itself.
  - the share of the weekly limit used by the whole account, when Claude reports it. In whole percents.
Estimated: the games' own share of that. Nothing reports it, because the owner's other work draws on the same limit. In the
stretches where the account's percent rose least for the lab's cost, the least other work was mixed in, so those say what the
lab's cost is worth. Expect it to be off by up to a quarter, either way, and much too high on a day when other work, like a long
Claude Code session, runs around the clock.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path

LOG = Path(__file__).resolve().parent.parent / "data" / "sims" / "usage.jsonl"
CAP = 14       # percent of the weekly limit the games may use in a day: about a seventh of it
LIFTED = {"2026-12-25", "2026-12-26"}  # days without that limit (the owner, for the 100 new commanders and, Dec 25, for the 300: explore.PUSH, which
               # also covers what those two fall short of, explore.owed). UTC days in the lab. Claude's own limits still hold: a build it refuses waits
STRETCH = 5    # points the account's percent must rise for a stretch to say anything: readings are whole percents
LEAST = 0.25   # the share of stretches, those with the smallest rise for the lab's cost, that the rate is averaged over
LOWER = 5      # readings in a row under the highest one, before we go by them
RECENT = 7     # days of stretches that count
last = threading.local()  # .row: what log_call logged last in this thread, for a caller that keeps its own record (predict.py)


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")  # local time, like the games' "at"


def write(row: dict):
    """One line, written at once: several calls run side by side."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as f:
        f.write(json.dumps({"at": now(), **row}, separators=(",", ":")) + "\n")


def week(info: dict) -> dict:
    """Percent of the weekly limit used and when it resets, in Claude's rate limit report. Empty if it isn't in there."""
    w = (info.get("unifiedWindows") or {}).get("seven_day") or (info if info.get("rateLimitType") == "seven_day" else {})
    return {"week": round(100 * w["utilization"], 1), "resets": w["resetsAt"]} if w.get("utilization") is not None and w.get("resetsAt") else {}


def log_call(events: list[dict], body: dict, model: str, **more):
    """One CLI call: `events` is all it printed, `body` its result. A problem here never costs the answer."""
    try:
        u = body.get("usage") or {}
        n = lambda *keys: sum(u.get(k) or 0 for k in keys)  # noqa: E731
        limits = [w for e in events if (w := week(e.get("rate_limit_info") or {}))]
        by = body.get("modelUsage") or {}  # the exact model behind "sonnet": the one that wrote most, if a helper or a fallback ran too
        last.row = {"kind": "call", "model": model, **({"ran": max(by, key=lambda k: by[k].get("outputTokens") or 0)} if by else {}),
                    "in": n("input_tokens"), "out": n("output_tokens"),
                    "cached": n("cache_read_input_tokens", "cache_creation_input_tokens"), "cost": round(body.get("total_cost_usd") or 0, 5),
                    **(limits[-1] if limits else {}), **more}
        write(last.row)
    except Exception as e:  # noqa: BLE001
        print(f"usage: a call wasn't logged ({type(e).__name__}: {e})", file=sys.stderr)


def events(text: str) -> list[dict]:
    """The JSON objects in a text with one a line. Any other line is skipped."""
    out = []
    for x in text.split("\n"):  # not splitlines: an answer may hold other line separators
        try:
            r = json.loads(x)
        except json.JSONDecodeError:
            continue
        if isinstance(r, dict):
            out.append(r)
    return out


def read_lines(path: Path, *needs: str) -> list[dict]:
    """The rows of a .jsonl file that have these keys. A run cut off while writing can leave half a line: it is skipped."""
    text = path.read_text(errors="replace") if path.exists() else ""
    return [r for r in events(text) if all(k in r for k in needs)]


def rows() -> list[dict]:
    number = lambda x: x is None or type(x) in (int, float)  # noqa: E731
    return sorted((r for r in read_lines(LOG, "at", "kind", "cost") if all(number(r.get(k)) for k in ("cost", "week", "resets", "in", "out", "cached"))),
                  key=lambda r: r["at"])


def days(rs: list[dict] | None = None) -> dict[str, dict]:
    """Day -> calls, tokens, cost (list prices), account (points the whole account's percent rose; None if never read) and
    games (the lab's part of that, estimated; None until there is a stretch to go by)."""
    rs = rows() if rs is None else rs
    out: dict[str, dict] = defaultdict(lambda: {"calls": 0, "tokens": 0, "cost": 0.0, "account": None})
    spent, risen, seen, last = 0.0, 0.0, {}, None  # last: the week's reset time and the highest percent read in it
    lower: list[float] = []
    marks = []  # at each reading of the weekly percent: (day, points risen, lab cost) since the log began
    for r in rs:
        d = out[r["at"][:10]]
        cost = r.get("cost") or 0
        if r["kind"] == "session":  # its cost is a running total
            was = seen.get(r.get("id"), 0)
            cost, seen[r.get("id")] = cost - was if cost >= was else cost, cost
        else:
            d["calls"] += 1
            d["tokens"] += sum(r.get(k) or 0 for k in ("in", "out", "cached"))
        d["cost"] += cost
        spent += cost
        if r.get("week") is not None and r.get("resets"):
            if last is None:
                last = (r["resets"], r["week"])
            elif r["resets"] > last[0] + 3600:  # a new week: all of it is new
                last = (r["resets"], 0.0)
            elif r["resets"] < last[0] - 3600:  # a late reading of the week before
                continue
            rise = max(0.0, r["week"] - last[1])  # a lower reading is only an older one ...
            lower = [*lower, r["week"]] if r["week"] < last[1] - 1 else []
            last = (last[0], max(last[1], r["week"]))
            if len(lower) == LOWER:  # ... but several in a row say the higher one was wrong
                last, lower = (last[0], max(lower)), []
            d["account"] = (d["account"] or 0.0) + rise
            risen += rise
            marks.append((r["at"][:10], risen, spent))
    recent = {m[0] for m in marks}
    marks = [m for m in marks if m[0] in sorted(recent)[-RECENT:]]
    found = []
    for i, (_, a, c) in enumerate(marks):
        end = next((m for m in marks[i:] if m[1] - a >= STRETCH), None)
        if end and end[2] > c:
            found.append((end[1] - a) / (end[2] - c))
    least = sorted(found)[:max(1, round(LEAST * len(found)))]
    rate = sum(least) / len(least) if least else None
    for d in out.values():
        d["games"] = None if d["account"] is None or rate is None else min(d["account"], d["cost"] * rate)
    return dict(out)


def paused(day: str | None = None) -> str | None:
    """Why no more new builds today, or None."""
    day = day or now()[:10]
    if day in LIFTED:
        return None
    try:
        d = days().get(day)
    except Exception as e:  # noqa: BLE001  (no builds is worse than a missed guardrail)
        print(f"usage: couldn't be read ({type(e).__name__}: {e})", file=sys.stderr)
        return None
    if d and d["games"] is not None and d["games"] >= CAP:
        return f"the games have used about {d['games']:.0f}% of the weekly Claude limit today (limit {CAP}%)"
    return None


def says(d: dict | None, day: str | None = None) -> str:
    """A day's use in words (today's without `day`), with what is measured and what is estimated."""
    if not d:
        return "No Claude use logged."
    text = f"{d['calls']} Claude calls, {d['tokens'] / 1e6:.1f}M tokens."
    if d["account"] is None:
        return text + " The share of the weekly limit couldn't be read."
    if d["games"] is None:
        return text + f" The whole account used {d['account']:.0f}% of the weekly limit while it was watched; the games' part isn't known yet."
    return text + f" The games used about {d['games']:.0f}% of the weekly limit (estimate; the whole account {d['account']:.0f}%). " + (
        "The guardrail was off that day." if day in LIFTED else "The guardrail is off today." if not day and now()[:10] in LIFTED else f"The guardrail is {CAP}%.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("today")
    s = sub.add_parser("session")
    s.add_argument("cost", type=float, help="this session's usage.cost_usd")
    s.add_argument("--week", type=float, help="percent of the weekly limit used")
    s.add_argument("--resets", type=int, help="when the weekly limit resets (resetsAt)")
    a = ap.parse_args()
    if a.cmd == "session":
        if a.week is not None and not (a.resets and (a.week == 0 or 1 <= a.week <= 100) and -86400 < a.resets - time.time() < 8 * 86400):
            ap.error("--week is in percent (28, not 0.28) and needs --resets, in seconds, within the next week")
        write({"kind": "session", "id": os.environ.get("CLAUDE_CODE_SESSION_ID", "session"), "cost": a.cost,
               **({"week": a.week, "resets": a.resets} if a.week is not None else {})})
    print(says(days().get(now()[:10])))
    if why := paused():
        print(f"New builds are paused: {why}.")


if __name__ == "__main__":
    main()
