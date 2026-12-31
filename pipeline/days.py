"""The lab day by day: the hit rate and the Claude it took (Dec 24, 2026: "% successful" may become the north star).

Hit rate: of the commanders whose testing is finished, the share that count. Finished means counted (strength.PROVEN) or
given up on (strength.status). Those still playing, or provisional (no combo check yet), are left out and shown as their own number, or the rate would look low
only because testing isn't done. It covers only the commanders the fixed rule picked (explore.pick), each by its new deck, so
it says how good the builder is now. The few older decks can count towards the north star, but not here.

data/sims/days.jsonl keeps one line a day with the commanders by name. Every report rewrites today's line. The first report
after a day ends settles that day's line from all its games ("final"), and then it stays, so a later change to the rule or the
bar doesn't rewrite history. A missed day is settled the same way.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import strength
import usage

LOG = Path(__file__).resolve().parent.parent / "data" / "sims" / "days.jsonl"
SHOWN = 14


def saved() -> dict[str, dict]:
    """Day -> its line. Two shifts may each have written one: the first final one stays, else the latest."""
    out: dict[str, dict] = {}
    for r in usage.read_lines(LOG, "day", "at", "star", "counted", "given_up", "playing", "waiting", "games"):
        old = out.get(r["day"])
        if not old or (r.get("final") and not old.get("final")) or (
                bool(r.get("final")) == bool(old.get("final")) and (r["at"] < old["at"] if r.get("final") else r["at"] >= old["at"])):
            out[r["day"]] = r
    return dict(sorted(out.items()))


def snapshot(day: str, gs: list[dict], ns: dict) -> dict:
    by = lambda s: [c for c, x in ns["new"].items() if x == s]  # noqa: E731
    return {"day": day, "at": usage.now(), "games": sum(g["at"][:10] == day for g in gs), "star": ns["proven"], "counted": by("counted"),
            "given_up": by("given up"), "playing": len(by("playing")), "provisional": len(by("provisional")), "waiting": len(by("waiting")),
            "led": [sum(ns["new"][c] == s for c in ns.get("led") or []) for s in ("counted", "given up")]}


def update(gs: list[dict], decks: dict[str, dict], ns: dict) -> dict[str, dict]:
    """Today's line, and any earlier day not settled yet, since the first new commander played."""
    today, have = time.strftime("%Y-%m-%d"), saved()
    drawn = {k for k, d in decks.items() if d.get("drawn")}
    first = min((g["at"][:10] for g in gs if drawn & set(g["seats"])), default=today)
    for day in sorted({g["at"][:10] for g in gs}):
        if first <= day < today and not have.get(day, {}).get("final"):
            old = [g for g in gs if g["at"][:10] <= day]
            seen = {s for g in old for s in g["seats"]}
            then = {k: d for k, d in decks.items() if k in seen or not d.get("drawn")}  # not the decks built since
            have[day] = {**snapshot(day, old, strength.north_star(old, then)), "final": True}
    have[today] = snapshot(today, gs, ns)
    have = dict(sorted(have.items()))
    LOG.parent.mkdir(parents=True, exist_ok=True)
    tmp = LOG.with_name(f"{LOG.name}.{os.getpid()}.tmp")  # in one step: two reports may run at once, and a shift can be stopped
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in have.values()))
    os.replace(tmp, LOG)
    return have


def rows(gs: list[dict], decks: dict[str, dict], ns: dict) -> list[dict]:
    """table() for a report. A problem here never costs the report."""
    try:
        return table(update(gs, decks, ns))
    except Exception as e:  # noqa: BLE001
        print(f"days: skipped ({type(e).__name__}: {e})", file=sys.stderr)
        return []


def rate(counted: int, given_up: int) -> float | None:
    return round(100 * counted / (counted + given_up), 1) if counted + given_up else None


def table(snaps: dict[str, dict]) -> list[dict]:
    """One row a day, oldest first. The day's own rate is over the commanders that finished that day, each for the first time."""
    out, done = [], set()
    try:
        spent = usage.days()
    except Exception as e:  # noqa: BLE001  (the hit rate doesn't need it)
        print(f"usage: couldn't be read ({type(e).__name__}: {e})", file=sys.stderr)
        spent = {}
    for day, s in snaps.items():
        new = [len(set(s[k]) - done) for k in ("counted", "given_up")]
        u = spent.get(day)
        out.append({"day": day, "games": s["games"], "star": s["star"], "counted": len(s["counted"]), "given_up": len(s["given_up"]), "playing": s["playing"],
                    "waiting": s["waiting"], "provisional": s.get("provisional", 0), "new_counted": new[0], "new_given_up": new[1], "rate_day": rate(*new),
                    "rate": rate(len(s["counted"]), len(s["given_up"])), "led": s.get("led"), "usage": u, "usage_says": usage.says(u, day)})
        done |= set(s["counted"]) | set(s["given_up"])
    return out


def percent(x: float | None) -> str:
    return "-" if x is None else f"{x:.0f}%"


def says(r: dict, own: bool = True) -> str:
    """The hit rate in words, from the latest day's row, with that day's own rate unless a table beside it has it."""
    held = f" {r.get('provisional')} more passed and only wait for the combo check, so the rate reads low." if r.get("provisional") else ""
    left = f"{r['playing']} still playing" + (f", {r['waiting']} not started" if r["waiting"] else "")
    if r["rate"] is None:
        return f"No new commander has finished testing yet; {left}.{held}"
    alone = ("" if not own else f" {r['day']}: {percent(r['rate_day'])}, {r['new_counted']} of {r['new_counted'] + r['new_given_up']}."
             if r["rate_day"] is not None else f" {r['day']}: none finished.")
    return f"{percent(r['rate'])} of the new commanders whose testing is finished made it: {r['counted']} of {r['counted'] + r['given_up']}.{alone} {left[0].upper() + left[1:]}.{held}"


def section(rows: list[dict]) -> list[str]:
    """The report's day by day table."""
    if not rows:
        return []
    lines = ["## Day by day: hit rate and Claude usage", "", f"**{says(rows[-1])}**", "",
             "Hit rate: of the commanders picked by the fixed rule whose testing is finished (counted or given up on), the share that count.", "",
             "| Day | Games | North star | Newly counted | Given up | Hit rate that day | Hit rate so far | Still playing | Provisional | Claude calls | Tokens | Weekly limit, whole account | Weekly limit, games (estimate) |",
             "|---" * 13 + "|"]
    for r in reversed(rows[-SHOWN:]):
        u = r["usage"] or {"calls": 0, "tokens": 0, "account": None, "games": None}
        lines.append(f"| {r['day']} | {r['games']} | {r['star']} | {r['new_counted']} | {r['new_given_up']} | {percent(r['rate_day'])} | {percent(r['rate'])} | "
                     f"{r['playing']} | {r['provisional']} | {u['calls']} | {u['tokens'] / 1e6:.1f}M | {percent(u['account'])} | {percent(u['games'])} |")
    if sum(rows[-1].get("led") or []):  # the hit rate on the list by decks led alone (since Dec 25), beside all picks
        n, out = rows[-1]["led"]
        lines += ["", f"Only those picked from the commanders that lead the most decks (since Dec 25): {percent(rate(n, out))}, {n} of {n + out}."]
    off = sorted(usage.LIFTED & {r["day"] for r in rows[-SHOWN:]})
    lifted = f" (not on {', '.join(off)}, nor for builds those days fell short of)" if off else ""
    return lines + ["", f"Past {usage.CAP}% in a day for the games, new builds stop until the next day{lifted}. How it is measured: pipeline/usage.py."]
