"""Checks for the sim recap email (recap.py), on a small made-up season. No Claude calls, no card data."""
import json
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recap  # noqa: E402

fails = 0


def check(what: str, ok: bool):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {what}")


def contrast(a: str, b: str) -> float:
    """How far apart two #rrggbb colors are (the WCAG ratio): 4.5 is readable small text, 1 is invisible."""
    light = []
    for h in (a, b):
        rgb = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        light.append(sum(w * (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4) for w, x in zip((0.2126, 0.7152, 0.0722), rgb)))
    return (max(light) + 0.05) / (min(light) + 0.05)


def unreadable(page: str) -> list[str]:
    """What can't be read once the mail connector has dropped the backgrounds (Dec 24: pale text on white), in a light or a dark
    theme. Text with no color of its own takes the mail app's, so it always can. Dark is held to 3, not 4.5: one color can't
    reach 4.5 on both, and most apps lighten text in a dark theme themselves."""
    colors = set(re.findall(r"(?<![\w-])color\s*[:=]\s*[\"']?([^;\"'>]+)", page))
    return [c for c in sorted(colors) if not re.fullmatch(r"#[0-9a-f]{6}", c) or contrast(c, "#ffffff") < 4.5 or contrast(c, "#1f1f1f") < 3] \
        + re.findall(r"background[\w-]*|bgcolor", page)


def deck(id_, commander, kind, rating, name=None, **extra):
    return {"id": id_, "name": name or commander, "commander": commander, "colors": "G", "kind": kind, "stage": "",
            "rating": rating, "rd": 40, "games": 22, "wins": 5, "winpct": 25.0, "delta": 0, **extra}


def game(at, winner, mc=True, run=None):
    return {"id": at, "run": run or at[:10], "at": at, "mc": mc, "seats": ["ours@1", "pre@1", "pre@2", "old@1"], "winner": winner}


recap.PAGE = ""
with tempfile.TemporaryDirectory() as tmp:
    sims, out = Path(tmp) / "sims", Path(tmp) / "out"
    (sims / "notes").mkdir(parents=True)
    decks = [deck("ours@1", "Betor, Ancestor's Voice", "ours", 1600, "Betor $100 Upgrade (our build)", delta=90),
             deck("old@1", "Betor, Ancestor's Voice", "previous", 1590),
             deck("pre@1", "Tom <& Jerry>, Pals", "precon", 1500, delta=-40),
             deck("gone@1", "Retired One", "explore", 1450, stage="retired"),
             deck("pre@2", "Giada, Font of Hope", "precon", 1400), deck("thin@1", "Too New", "precon", 1700, games=9)]

    def save(games):
        (sims / "rankings.json").write_text(json.dumps({"games": sum(g["mc"] for g in games), "decks": decks}))
        (sims / "games.jsonl").write_text("".join(json.dumps(g) + "\n" for g in games))

    season = [game(f"2026-12-20T08:00:{i:02}", 1) for i in range(12)] + [game(f"2026-12-23T10:00:{i:02}", 0 if i < 4 else -1 if i == 4 else 1) for i in range(10)]
    season.append(game("2026-12-23T11:00:00", 0, mc=False))
    save(season)
    (sims / "notes" / "2026-12-23.md").write_text(
        "## Proposed lessons (morning)\n\n1. **Old one.** x\n\n## Extra\n\n### Proposed lessons (evening)\n\n"
        "1. **Use `cheap` sweepers.** Cites a game.\n2. **Two\nlines.** y\n\n## After\n\n1. **Not a lesson.**\n")

    c = recap.write(sims, out)
    check("the first recap covers the last 24 hours, strong AI only", c["new"] == 10 and c["draws"] == 1)
    check("our win rate counts only current builds' seats", (c["ours_wins"], c["ours_seats"], c["ours_pct"]) == (4, 10, 40))
    check("previous, retired and barely played decks aren't ranked", [r["id"] for r in c["rows"]] == ["ours@1", "pre@1", "pre@2"])
    check("the bar is the median precon", c["bar"] == 1450 and c["over"] == 1)
    check("movers go both ways", [r["id"] for r in c["up"] + c["down"]] == ["ours@1", "pre@1"])
    check("lessons come from every section, the latest first", c["lessons"] == ["Use cheap sweepers.", "Two lines.", "Old one."])
    check("with no rankings page, the email names none", "full power rankings" not in ((out / "recap.html").read_text() + (out / "recap.txt").read_text()).lower())
    recap.PAGE = "https://example.com/rankings"
    recap.write(sims, out)
    page = (out / "recap.html").read_text()
    check("the check for unreadable text finds the Dec 24 one", unreadable('<div style="background:#14161f;color:#e8eaf2">') == ["#e8eaf2", "background"])
    check("every word can be read without a background, light or dark", unreadable(page) == [])
    check("the rankings page is linked, in both versions", f'<a href="{recap.PAGE}"' in page and recap.PAGE in (out / "recap.txt").read_text())
    check("names are escaped", "Tom &lt;&amp; Jerry&gt;" in page and "<& Jerry" not in page)
    check("our deck leads the subject", (out / "subject.txt").read_text() == "Sim recap: Betor, Ancestor's Voice $100 leads the table at 1600\n")
    check("writing a recap doesn't mark it sent", not (sims / "recap.json").exists())

    # More games land between writing and sending: they belong to the next recap.
    season += [game(f"2026-12-24T09:00:{i:02}", 1) for i in range(9)]
    save(season)
    recap.mark(sims, out)
    decks[0]["rating"], decks[2]["rating"] = 1550, 1560
    decks.append(deck("fresh@1", "Fresh Face", "explore", 1300))
    decks.sort(key=lambda d: -d["rating"])
    save(season)
    c = recap.write(sims, out, headline_ := "A <new> leader")
    moves = {r["id"]: r["move"] for r in c["rows"]}
    check("the next recap starts where the sent one ended", c["new"] == 9 and not c["first"])
    check("moves are measured from the last recap", (moves["ours@1"], moves["pre@1"], moves["fresh@1"]) == (-50, 60, None))
    check("lessons already sent aren't repeated", c["lessons"] == [])
    check("the session's headline is used, escaped", headline_ in (out / "recap.txt").read_text() and "A &lt;new&gt; leader" in (out / "recap.html").read_text())
    recap.mark(sims, out)
    check("nothing new, nothing to send", recap.write(sims, out) is None)


    # The new builds are ours too, their plain controls aren't, and a commander goes by its card's whole name.
    look = {"kind": "explore", "rating": 1, "rd": 1, "name": "x"}
    check("a plain deck is named as one", recap.label({}, look | {"commander": "Krenko, Mob Boss", "control": True}) == "Krenko, Mob Boss (plain deck)")
    sigardas = [look | {"commander": x} for x in ("Sigarda, Font of Blessings", "Sigarda, Host of Herons")]
    check("two Sigardas can be told apart", [recap.label({recap.deck_title(d): 1 for d in sigardas}, d) for d in sigardas] == ["Sigarda, Font of Blessings", "Sigarda, Host of Herons"])
    check("one commander in two decks says whose each is", recap.label({"Sigarda, Host of Herons": 2}, sigardas[1]) == "Sigarda, Host of Herons (new build)")
    check("a two-faced card goes by its front, partners by both", (recap.full_name("Esika, God of the Tree // The Prismatic Bridge"), recap.full_name("Joel, Resolute Survivor + Abby, Merciless Soldier"))
          == ("Esika, God of the Tree", "Joel, Resolute Survivor + Abby, Merciless Soldier"))
    row = lambda n, s="counted": {"commander": n, "status": s}  # noqa: E731
    lines = recap.star_lines({"star": {"proven": 3, "commanders": 9, "provisional": 1, "rows": [row("Krenko, Mob Boss"), row("Krenko, Tin Street Kingpin"),
                                     row("Betor, Kin to All"), row("Ghalta, Primal Hunger", "provisional")]},
                            "was_proven": ["Krenko, Mob Boss"]})
    check("a second Krenko is new, and each commander is named once", lines[1:3] == [("New (2)", "Krenko, Tin Street Kingpin\u00a0· Betor, Kin to All"), ("Already proven (1)", "Krenko, Mob Boss")])
    check("the first recap calls none of them new", recap.star_lines({"star": {"proven": 1, "commanders": 9, "rows": [row("Betor, Kin to All")]}, "was_proven": None})[1:]
          == [("Proven (1)", "Betor, Kin to All")])
    check("one waiting for its combo check isn't counted, but is said", "Ghalta" not in str(lines) and lines[-1][1] == "1 more passed and only waits for the two-card combo check.")

    # A branch merged later brings in games older than the last recap, and more lessons than one email shows.
    season = [game(f"2026-12-22T09:00:{i:02}", 0, run="late") for i in range(3)] + season
    save(season)
    (sims / "notes" / "2026-12-24.md").write_text("## Proposed lessons\n\n" + "".join(f"{i}. **Lesson {i}.** x\n" for i in range(1, 8))
                                                 + "\n## Lesson tests\n\n" + "".join(f"{i}. **Merged: <b{i}>.** x\n" for i in range(1, 8)))
    c = recap.write(sims, out)
    check("games merged in late are counted once", c["new"] == 3 and c["ours_wins"] == 3)
    check("lessons past the cap are pointed to", len(c["lessons"]) == 5 and "2 more in data/sims/notes." in (out / "recap.txt").read_text())
    check("every lesson test result is in the email, however many", len(c["tests"]) == 7 and "Merged: &lt;b7&gt;." in (out / "recap.html").read_text()
          and "7. Merged: <b7>." in (out / "recap.txt").read_text() and not any("Merged" in x for x in c["lessons"]))
    recap.mark(sims, out)
    season.append(game("2026-12-24T12:00:00", 1, run="last"))
    save(season)
    c = recap.write(sims, out)
    check("no lesson or test result is sent twice", c["lessons"] == [] and c["tests"] == [])
    check("without a north star in the rankings, no line about it", "NORTH STAR" not in (out / "recap.txt").read_text())
    star = {"proven": 1, "commanders": 3, "rows": [{"commander": "Betor, Ancestor's Voice"}, {"commander": "Tom <& Jerry>, Pals"}]}
    for n, want in [(1, "1 of the 3 commanders we've built are proven at or above precon level.\nNew (1): Betor, Ancestor's Voice\n"), (2, "New (1): Tom <& Jerry>, Pals\nAlready proven (1): Betor, Ancestor's Voice\n")]:
        season.append(game(f"2026-12-24T12:00:0{n + 1}", 1, run="star"))
        save(season)
        (sims / "rankings.json").write_text(json.dumps({**json.loads((sims / "rankings.json").read_text()), "north_star": {**star, "proven": n}}))
        recap.write(sims, out)
        check(f"the north star is counted ({n})", want in (out / "recap.txt").read_text())
        check(f"and can be read in the email ({n})", unreadable((out / "recap.html").read_text()) == [])
        recap.mark(sims, out)

    season.append(game("2026-12-24T12:00:01", 1, run="last"))
    (sims / "games.jsonl").write_text("".join(json.dumps(g) + "\n" for g in season))
    try:
        recap.write(sims, out)
        check("old rankings beside new games stop the recap", False)
    except SystemExit as e:
        check("old rankings beside new games stop the recap", "sim.py rankings" in str(e))

    # The first recap of a deck that had barely played before: no move, so it can't top the movers.
    (sims / "recap.json").unlink()
    young = [game(f"2026-12-20T08:00:{i:02}", 1) for i in range(2)] + [game(f"2026-12-24T10:00:{i:02}", 0) for i in range(10)]
    save(young)
    c = recap.write(sims, out)
    check("a barely played deck has no move yet", all(x["move"] is None for x in c["rows"]) and not c["up"] and not c["down"])

print("recap_check: all passed" if not fails else f"recap_check: {fails} failed")
sys.exit(1 if fails else 0)
