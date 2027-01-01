#!/usr/bin/env python3
"""The sim recap: a short email after each simulated-games batch. Sports page on top, business review underneath.

It reads what the batch already wrote (rankings.json, games.jsonl, the day's note) and writes subject.txt, recap.html
and recap.txt to --out. It sends nothing: the scheduled Claude session that ran the batch sends it with its Gmail
connector, then runs `--mark`, which records where this recap ended (data/sims/recap.json). The next one covers the
games after that, and its rating moves are measured from there. With no new games it writes nothing and exits 3.

Usage:
  python3 pipeline/recap.py --out /tmp/recap [--headline "..."]   # after the day's note is written
  python3 pipeline/recap.py --mark /tmp/recap                     # only after the email went out
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent))
import days as daily  # noqa: E402

SIMS = Path(__file__).resolve().parent.parent / "data" / "sims"
FIRST_HOURS = 24      # the first recap, with none before it, covers this much
MIN_GAMES = 10        # games in all to be ranked, as on the report's ladder
MOVER_GAMES = 8       # games in this recap to count as a mover
TOP, MOVERS, LESSONS, NAMES, STYLES = 8, 3, 5, 12, 5
PAR = 25              # a fair share of wins in a 4-player pod
NOTHING_NEW = 3

# Gmail's connector drops backgrounds, so the email sets none: body text keeps the mail app's own color, and these can be
# read on white and on a dark theme alike (recap_check.py measures them).
MUTED, LINE, VIOLET, UP, DOWN = "#6f7285", "#dcdae8", "#7060e0", "#1b8267", "#c9433a"
PAGE = os.environ.get("RANKINGS_PAGE", "").strip()  # where your rankings page is, if you have one: the email links to it
KINDS = {"ours": "Ours", "precon": "Precon", "people": "Player", "explore": "New build"}


# ---------- the numbers ----------

def full_name(commander: str) -> str:
    """The card's whole name (Dec 28: there are several Sigardas), its front face when it has two."""
    return " + ".join(c.split(" // ")[0] for c in commander.split(" + "))


def deck_title(d: dict) -> str:
    """A deck's name in a table: its commander, with the budget when it's one of our upgrades."""
    name = full_name(d["commander"])
    budget = re.search(r"\$\d+", d["name"]) if d["kind"] == "ours" else None
    return f"{name} {budget.group(0)}" if budget else name


def label(names: dict[str, int], d: dict) -> str:
    """The name, with whose deck it is when two ranked decks share it."""
    if d.get("control"):
        return f"{deck_title(d)} (plain deck)"
    return f"{deck_title(d)} ({KINDS[d['kind']].lower()})" if names[deck_title(d)] > 1 else deck_title(d)


def lessons(sims: Path, since: str, heading: str = "Proposed lessons") -> list[str]:
    """The bold first line of every numbered item under this heading, newest first, in notes from this day on."""
    out = []
    for f in sorted((sims / "notes").glob("????-??-??.md"), reverse=True):
        if f.stem < since:
            break
        for part in reversed(re.split(rf"^#+ {heading}.*$", f.read_text(), flags=re.M)[1:]):
            body = re.split(r"^#", part, flags=re.M)[0]
            out += [" ".join(re.sub(r"[*`]", "", x).split()) for x in re.findall(r"^\d+\. \*\*(.+?)\*\*", body, flags=re.M | re.S)]
    return list(dict.fromkeys(out))


def collect(sims: Path) -> dict | None:
    """Everything the email says, or None when no games were played since the last recap."""
    data = json.loads((sims / "rankings.json").read_text())
    games = [g for x in (sims / "games.jsonl").read_text().splitlines() if x.strip() and (g := json.loads(x)).get("mc")]
    state = sims / "recap.json"
    last = json.loads(state.read_text()) if state.exists() else None
    if not games:
        return None
    if data["games"] != len(games):  # new games beside old ratings would put wrong moves in this recap and the next
        raise SystemExit(f"recap: rankings.json covers {data['games']} games, the log has {len(games)}. Run: python3 pipeline/sim.py rankings")
    through = max(g["at"] for g in games)
    since = last["through"] if last else (datetime.fromisoformat(through) - timedelta(hours=FIRST_HOURS)).isoformat(timespec="seconds")
    # Games are told apart by run, not by time: a branch merged later brings in games older than the last recap.
    runs: dict[str, int] = {}
    before: dict[str, int] = {}
    new = []
    for g in games:
        runs[g["run"]] = runs.get(g["run"], 0) + 1
        if (runs[g["run"]] > last["runs"].get(g["run"], 0)) if last else g["at"] > since:
            new.append(g)
        else:
            for s in g["seats"]:
                before[s] = before.get(s, 0) + 1
    if not new:
        return None
    # A day's slack: a batch that runs past midnight can still add to the day before's note.
    day = since[:10] if not last else (datetime.fromisoformat(since) - timedelta(days=1)).date().isoformat()
    found = lessons(sims, day)
    fresh = [x for x in found if x not in (last or {}).get("lessons", [])]
    tests = lessons(sims, day, "Lesson tests")  # what merged itself or failed (sim/LESSONS.md): the owner hears of every one

    style = styles(sims, (last or {}).get("styles", []))

    mine = lambda d: d["kind"] in ("ours", "explore") and not d.get("control")  # noqa: E731
    kind = {d["id"]: "ours" if mine(d) else d["kind"] for d in data["decks"]}
    played: dict[str, int] = {}
    seats = {"ours": 0, "precon": 0}
    wins = {"ours": 0, "precon": 0}
    for g in new:
        for i, s in enumerate(g["seats"]):
            played[s] = played.get(s, 0) + 1
            if (k := kind.get(s)) in seats:
                seats[k] += 1
                wins[k] += i == g["winner"]

    ranked = [d for d in data["decks"] if d["kind"] in KINDS and d["games"] >= MIN_GAMES and d.get("stage") not in ("retired", "archived")]
    names: dict[str, int] = {}
    for d in ranked:
        names[deck_title(d)] = names.get(deck_title(d), 0) + 1
    rows = []
    for i, d in enumerate(ranked, 1):
        # Without a last recap to compare with, the rankings' own 24-hour move. A deck that had barely played before has
        # no move yet: its rating was mostly a guess.
        was = last["ratings"].get(d["id"]) if last else d["rating"] - d["delta"] if before.get(d["id"], 0) >= MIN_GAMES else None
        move = None if was is None else round(d["rating"] - was)
        rows.append({"rank": i, "name": label(names, d), "kind": d["kind"], "mine": mine(d), "rating": d["rating"], "pm": 2 * d["rd"],
                     "winpct": d["winpct"], "games": d["games"], "move": move, "new": played.get(d["id"], 0), "id": d["id"]})
    movers = sorted((r for r in rows if r["move"] and r["new"] >= MOVER_GAMES), key=lambda r: -r["move"])
    precons = [r["rating"] for r in rows if r["kind"] == "precon"]
    ours = [r for r in rows if r["kind"] == "ours"]
    bar = median(precons) if precons else None
    pct = lambda k: round(100 * wins[k] / seats[k]) if seats[k] else None  # noqa: E731
    return {"since": since, "through": through, "first": not last, "new": len(new), "games": len(games),
            "draws": sum(g["winner"] < 0 for g in new), "ours_pct": pct("ours"), "ours_wins": wins["ours"],
            "ours_seats": seats["ours"], "precon_pct": pct("precon"), "rows": rows, "ours": ours,
            "up": [r for r in movers if r["move"] > 0][:MOVERS], "down": [r for r in reversed(movers) if r["move"] < 0][:MOVERS],
            "star": data.get("north_star"), "days": data.get("days") or [], "was_proven": (last or {}).get("proven"),
            "styles": style, "bar": bar, "over": sum(r["rating"] >= bar for r in ours) if bar is not None else 0,
            "lessons": fresh[:LESSONS], "more": len(fresh[LESSONS:]),
            "tests": [x for x in tests if x not in (last or {}).get("tests", [])],
            "state": {"through": through, "runs": runs, "lessons": found, "tests": tests, "ratings": {d["id"]: d["rating"] for d in ranked},
                      "proven": proven(data.get("north_star")), **({"styles": style["ids"]} if style else {})}}


def proven(star: dict | None) -> list[str]:
    """The commanders that count towards the north star (strength.north_star), best first."""
    return [r["commander"] for r in star["rows"][:star["proven"]]] if star else []


def styles(sims: Path, told: list[str]) -> dict | None:
    """The playstyle tests (stylelab.py): what works, with what is new since the last recap first, the ones drawn at random before the
    others. None until there are results."""
    f = sims / "playstyles" / "results.json"
    if not f.exists():
        return None
    import stylelab
    r = json.loads(f.read_text())
    if not r["decks"]:
        return None
    works = {i: v for i, v in r["decks"].items() if v["status"] == "counted"}
    fresh = stylelab.worked({"decks": {i: v for i, v in works.items() if i not in told}})
    return {"says": stylelab.summary(r), "fresh": [stylelab.says(v) for v in fresh], "ids": sorted({*told, *works})}


def style_lines(c: dict) -> list[str]:
    s = c["styles"]
    if not s:
        return []
    more = len(s["fresh"]) - STYLES
    return s["fresh"][:STYLES] + ([f"And {more} more: data/sims/playstyles/report.md."] if more > 0 else []) + [s["says"]]


def headline(c: dict) -> str:
    """The lead when the session doesn't write one: our deck on top, else the biggest move, else the win rate."""
    top = c["rows"][0] if c["rows"] else None
    move = max([*c["up"][:1], *c["down"][:1]], key=lambda r: abs(r["move"]), default=None)
    if top and top["mine"]:
        return f"{top['name']} leads the table at {top['rating']}"
    if move:
        return f"{move['name']} {'climbs' if move['move'] > 0 else 'drops'} {abs(move['move'])} points to #{move['rank']}"
    return f"{c['new']} games in the books"


# ---------- the email ----------

def more_line(c: dict) -> str:
    return f"{c['more']} more in data/sims/notes." if c["more"] else ""


def signed(n: int | None) -> str:
    return "new" if n is None else f"+{n}" if n > 0 else f"−{-n}" if n < 0 else "0"


def color(n: int | None) -> str:
    return UP if n and n > 0 else DOWN if n and n < 0 else MUTED


def span(c: dict) -> str:
    return "last 24 hours" if c["first"] else "since the last recap"


def nice(day: str) -> str:
    return f"{datetime.fromisoformat(day):%b} {int(day[8:10])}"


def star_lines(c: dict) -> list[tuple[str, str]]:
    """The north star, as (label, words): how many of our commanders are proven at precon level, then each of them once, the
    ones new since the last recap first."""
    if not (s := c["star"]):
        return []
    names = [full_name(n) for n in proven(s)]
    was = c["was_proven"]
    fresh = [a for a, n in zip(names, proven(s)) if was is not None and n not in was]
    rest = [a for a in names if a not in fresh]
    out = [("", f"{s['proven']} of the {s['commanders']} commanders we've built are proven at or above precon level.")]
    if fresh:
        out.append((f"New ({len(fresh)})", "\u00a0· ".join(fresh)))
    if rest:
        out.append((f"{'Proven' if was is None else 'Already proven'} ({len(rest)})",
                    "\u00a0· ".join(rest[:NAMES]) + (f" and {len(rest) - NAMES} more" if len(rest) > NAMES else "")))
    if n := s.get("provisional"):
        out.append(("", f"{n} more passed and only wait{'s' if n == 1 else ''} for the two-card combo check."))
    return out


def day_lines(c: dict) -> list[str]:
    """The hit rate so far, and the Claude the games took on the last full day: the email goes out in the morning (days.py, usage.py)."""
    if not c["days"]:
        return []
    full = c["days"][-2:][0]
    return [daily.says(c["days"][-1], own=False), f"Claude on {nice(full['day'])}: {full['usage_says']}"]


def day_rows(c: dict) -> list[tuple[str, int, int, str]]:
    """Day, made it, given up, hit rate: the last week, newest first. One day alone is already in day_lines."""
    rows = c["days"][-7:]
    return [(nice(r["day"]) + (" so far" if r is rows[-1] else ""), r["new_counted"], r["new_given_up"], "none finished" if r["rate_day"] is None else daily.percent(r["rate_day"]))
            for r in reversed(rows)] if len(rows) > 1 else []


def bar_line(c: dict) -> str:
    return f"{c['over']} of our {len(c['ours'])} builds rate at or above the median precon ({round(c['bar'])})." if c["bar"] is not None else ""


def html(c: dict, lead: str) -> str:
    """Inline styles and tables only, and no backgrounds: that is what survives the connector and mail apps. Small, because the session passes it on as text."""
    def section(title: str, body: str) -> str:
        return f'<h2 style="font-size:15px;color:{VIOLET};margin:26px 0 6px">{title}</h2>{body}'

    def table(rows: list[str]) -> str:
        return f'<table width="100%" cellpadding="5" cellspacing="0" style="font-size:14px;border-collapse:collapse">{"".join(rows)}</table>'

    def tr(cells: list[tuple[str, str]]) -> str:
        return f'<tr style="border-bottom:1px solid {LINE}">' + "".join(f"<td{a}>{x}</td>" for x, a in cells) + "</tr>"

    right = ' align="right"'
    tint = lambda n: f' align="right" style="color:{color(n)}"'  # noqa: E731
    stat = lambda big, small: (f'<td width="33%" valign="top"><b style="font-size:26px">{big}</b><br>'  # noqa: E731
                               f'<span style="font-size:12px;color:{MUTED}">{small}</span></td>')
    board_name = lambda r: (f"<b>{escape(r['name'])}</b>" if r["mine"] else  # noqa: E731
                            f"{escape(r['name'])} <span style=\"font-size:12px;color:{MUTED}\">{KINDS[r['kind']].lower()}</span>")
    show = lambda p: "n/a" if p is None else f"{p}%"  # noqa: E731
    head = f'<tr style="color:{MUTED};font-size:12px"><td>#</td><td>Deck</td><td align="right">Rating</td><td align="right">Wins</td><td align="right">Move</td></tr>'
    board = [head] + [tr([(str(r["rank"]), ""), (board_name(r), ""),
                          (f"{r['rating']}&nbsp;±&nbsp;{r['pm']}", right), (f"{r['winpct']:.0f}%", right), (signed(r["move"]), tint(r["move"]))])
                      for r in c["rows"][:TOP]]
    moves = [tr([(escape(r["name"]), ""), (f"now&nbsp;#{r['rank']}", right), (signed(r["move"]), tint(r["move"]))]) for r in c["up"] + c["down"]]
    out = [f'<div style="max-width:560px;margin:0 auto;font-family:Manrope,Helvetica,Arial,sans-serif;font-size:14px;line-height:1.45">',
           f'<div style="font-size:12px;color:{UP}">Transmute sim recap, {nice(c["through"][:10])}</div>',
           f'<h1 style="font-size:24px;line-height:1.2;margin:8px 0 18px">{escape(lead)}</h1><table width="100%" cellspacing="0"><tr>',
           stat(c["new"], f"games, {span(c)}"), stat(show(c["ours_pct"]), f"our win rate ({PAR}% is par)"),
           stat(show(c["precon_pct"]), "precon win rate"), "</tr></table>",
           section("Power rankings", table(board)
                   + f'<p style="font-size:12px;color:{MUTED};margin:6px 0">Bold is ours. ± is two standard deviations, so close ratings are a toss-up.</p>'
                   + (f'<p style="margin:6px 0"><a href="{escape(PAGE)}" style="color:{VIOLET}">See the full power rankings</a></p>' if PAGE else ""))]
    if moves:
        out.append(section("Biggest movers", table(moves)))
    if lines := star_lines(c):
        out.append(section("North star: commanders at precon level", "".join(
            f'<p style="margin:0 0 6px">{f"<b>{k}:</b> " if k else ""}{escape(x)}</p>' for k, x in lines)))
    if lines := style_lines(c):
        out.append(section("Playstyles: we made that work", "".join(f'<p style="margin:0 0 6px">{escape(x)}</p>' for x in lines)))
    if lines := day_lines(c):
        days = [tr([(day, ""), (str(made), right), (str(gave), right), (rate, right)]) for day, made, gave, rate in day_rows(c)]
        head = f'<tr style="color:{MUTED};font-size:12px"><td>Day</td><td align="right">Made it</td><td align="right">Given up</td><td align="right">Hit rate</td></tr>'
        out.append(section("Hit rate and Claude usage", f'<p style="margin:0 0 6px">{escape(lines[0])}</p>' + (table([head, *days]) if days else "")
                           + f'<p style="font-size:12px;color:{MUTED};margin:6px 0">{escape(lines[1])}</p>'))
    if bar_line(c):
        best, worst = c["ours"][:1], c["ours"][-1:]
        ends = f" Best: {escape(best[0]['name'])} (#{best[0]['rank']}). Last: {escape(worst[0]['name'])} (#{worst[0]['rank']})." if len(c["ours"]) > 1 else ""
        out.append(section("Launch goal: beat the precons", f'<p style="margin:0">{bar_line(c)}{ends}</p>'))
    if c["tests"]:
        items = "".join(f'<li style="margin-bottom:5px">{escape(x)}</li>' for x in c["tests"])
        out.append(section("Lesson tests: what merged and what failed", f'<ol style="margin:0;padding-left:20px">{items}</ol>'))
    if c["lessons"]:
        items = "".join(f'<li style="margin-bottom:5px">{escape(x)}</li>' for x in c["lessons"])
        out.append(section("Film room: proposed lessons", f'<ol style="margin:0;padding-left:20px">{items}</ol>'
                           + (f'<p style="font-size:12px;color:{MUTED};margin:6px 0">{more_line(c)}</p>' if c["more"] else "")))
    out.append(f'<p style="font-size:12px;color:{MUTED};margin-top:26px">{c["games"]} strong-AI games all time. '
               "Full tables: data/sims/latest.md on sims/daily.</p></div>")
    return "".join(out)


def text(c: dict, lead: str) -> str:
    pct = lambda p: "n/a" if p is None else f"{p}%"  # noqa: E731
    out = [lead, "", f"{c['new']} games ({span(c)}). Our win rate {pct(c['ours_pct'])}, {PAR}% is par; precons {pct(c['precon_pct'])}.", "", "POWER RANKINGS"]
    out += [f"{r['rank']}. {r['name']}: {r['rating']} ± {r['pm']}, {r['winpct']:.0f}% wins, {signed(r['move'])}" for r in c["rows"][:TOP]]
    out += [f"Full power rankings: {PAGE}"] if PAGE else []
    if c["up"] or c["down"]:
        out += ["", "BIGGEST MOVERS"] + [f"{signed(r['move'])} {r['name']} (now #{r['rank']})" for r in c["up"] + c["down"]]
    if star_lines(c):
        out += ["", "NORTH STAR: COMMANDERS AT PRECON LEVEL"] + [f"{k}: {x}" if k else x for k, x in star_lines(c)]
    if lines := style_lines(c):
        out += ["", "PLAYSTYLES: WE MADE THAT WORK", *lines]
    if lines := day_lines(c):
        out += ["", "HIT RATE AND CLAUDE USAGE", lines[0]] + [f"{day}: {rate}" + (f" ({made} of {made + gave})" if made + gave else "") for day, made, gave, rate in day_rows(c)] + lines[1:]
    if bar_line(c):
        out += ["", "LAUNCH GOAL: BEAT THE PRECONS", bar_line(c)]
    if c["tests"]:
        out += ["", "LESSON TESTS: WHAT MERGED AND WHAT FAILED"] + [f"{i}. {x}" for i, x in enumerate(c["tests"], 1)]
    if c["lessons"]:
        out += ["", "FILM ROOM: PROPOSED LESSONS"] + [f"{i}. {x}" for i, x in enumerate(c["lessons"], 1)]
        out += [more_line(c)] if c["more"] else []
    return "\n".join(out) + "\n"


def write(sims: Path, out: Path, lead: str | None = None) -> dict | None:
    c = collect(sims)
    if not c:
        return None
    lead = (lead or "").strip() or headline(c)
    out.mkdir(parents=True, exist_ok=True)
    (out / "subject.txt").write_text(f"Sim recap: {lead}\n")
    (out / "recap.html").write_text(html(c, lead))
    (out / "recap.txt").write_text(text(c, lead))
    (out / "state.json").write_text(json.dumps(c["state"], ensure_ascii=False, separators=(",", ":")) + "\n")
    return c


def mark(sims: Path, out: Path):
    """This recap went out: the next one starts where it ended, even if more games have been played since."""
    (sims / "recap.json").write_text((out / "state.json").read_text())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sims", type=Path, default=SIMS)
    ap.add_argument("--out", type=Path, help="folder for subject.txt, recap.html and recap.txt")
    ap.add_argument("--headline", help="the lead, written by the session that read the games (default: from the ratings)")
    ap.add_argument("--mark", type=Path, metavar="OUT", help="the recap in this folder was sent")
    a = ap.parse_args()
    if a.mark:
        mark(a.sims, a.mark)
        print(f"recap: marked as sent, in {a.sims / 'recap.json'}")
        return
    if not a.out:
        ap.error("--out or --mark is needed")
    c = write(a.sims, a.out, a.headline)
    if not c:
        print("recap: no new games since the last one; nothing to send")
        raise SystemExit(NOTHING_NEW)
    print(f"recap: {c['new']} games, in {a.out}/ (subject.txt, recap.html, recap.txt)")


if __name__ == "__main__":
    main()
