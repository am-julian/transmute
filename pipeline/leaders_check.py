"""Offline checks for the list of commanders that lead the most decks (leaders.py) and picking from it (explore.pick), on made-up
commanders. No network, no card data, no Claude."""
from __future__ import annotations

import json
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import explore  # noqa: E402
import leaders  # noqa: E402
import openbuild  # noqa: E402
import shells  # noqa: E402
import sim  # noqa: E402
import split  # noqa: E402

bad = []


def check(what: str, got, want=True):
    print(("ok   " if got == want else "FAIL ") + what + ("" if got == want else f": {got!r}, not {want!r}"))
    if got != want:
        bad.append(what)


def card(name, rank=1, ci="W", lead=True):
    return SimpleNamespace(name=name, rank=rank, ci=ci, can_command=lead, partners=())


names = [*leaders.KNOWN, "Esika, God of the Tree // The Prismatic Bridge", "Thrasios, Triton Hero", "Tymna the Weaver", "Lim-Dûl the Necromancer",
         "Rin and Seri, Inseparable", "Drizzt Do'Urden", "Wilson, Refined Grizzly", "Rocksteady, Mutant Marauder", "Bebop, Skull & Crossbones", *(f"Cmd {i}" for i in range(60))]
cb = SimpleNamespace(cards={i: card(n, rank=1000 - i, ci="WUBRG"[i % 5]) for i, n in enumerate(names)} | {"x": card("Sol Ring", 1, lead=False), "y": card("Raised by Giants", 2, lead=False)})
site = lambda name, players, games=0: {"name": name, "pilot_count": players, "game_played_count": games, "playgroup_url": f"https://playgroup.gg/commanders/{name}"}  # noqa: E731
raw = [site("Edgar Markov", 900, 5), site("Y'shtola, Night's Blessed", 950, 1), site("The Ur-Dragon", 800), site("Ms. Bumbleflower", 700), site("Sol Ring", 650),
       site("Esika, God of the Tree", 600), site("Thrasios, Triton Hero // Tymna the Weaver", 500), site("lim-dul the necromancer", 400, 1),
       site("Rin and Seri, Inseparable", 400, 9), site("Edgar Markov", 30), site("Tymna the Weaver", 20), site("Drizzt Do’Urden", 95), site("Wilson, Refined Grizzly // Raised by Giants", 93), site("Wilson, Refined Grizzly", 3), *(site(f"Cmd {i}", 90 - i) for i in range(60))]
raw = [{**x, "id": i} for i, x in enumerate(raw)]
rows = leaders.ranked(raw, cb)
check("most players first, then most games", [r["name"] for r in rows[:9]], ["Y'shtola, Night's Blessed", "Edgar Markov", "The Ur-Dragon", "Ms. Bumbleflower", "Sol Ring",
      "Esika, God of the Tree", "Thrasios, Triton Hero // Tymna the Weaver", "Rin and Seri, Inseparable", "lim-dul the necromancer"])
check("a front face and a name without accents are found", [rows[5]["card"], rows[8]["card"]], ["Esika, God of the Tree // The Prismatic Bridge", "Lim-Dûl the Necromancer"])
check("a pair keeps its place, without a card", (rows[6]["card"], rows[6].get("pair"), rows[6]["place"]), (None, True, 7))
row = lambda n: next(r for r in rows if r["name"] == n)  # noqa: E731
check("a curly apostrophe is an apostrophe", row("Drizzt Do’Urden")["card"], "Drizzt Do'Urden")
check("a commander with a Background is a pair, and alone it keeps its own players", (row("Wilson, Refined Grizzly // Raised by Giants").get("pair"),
      row("Wilson, Refined Grizzly")["card"], row("Wilson, Refined Grizzly")["players"]), (True, "Wilson, Refined Grizzly", 3))
odd = [site("Rocksteady, Mutant Marauder // Bebop, Skull & Crossbones", 9), site("Rin & Seri, Inseparable", 8), site("Tymna the Weaver // Someone New", 7),
       site("Esika, God of the Tree / The Prismatic Bridge", 6), site("Thrasios, Triton Hero and Tymna the Weaver", 5), site("Tymna the Weaver", 4)]
check("names with & or and in them, pairs with a stranger", [(r["card"], r.get("pair")) for r in leaders.ranked(odd, cb)], [(None, True), ("Rin and Seri, Inseparable", None),
      (None, None), ("Esika, God of the Tree // The Prismatic Bridge", None), (None, True), ("Tymna the Weaver", None)])
check("a card that can't lead a deck has none", (rows[4]["card"], rows[4].get("pair")), (None, None))
check("the same commander twice counts once", sum(r["card"] == "Edgar Markov" for r in rows), 1)

check("a good list has no problems", leaders.problems(rows, 50), [])
check("a short one does", leaders.problems(rows[:40], 50), ["only 40 commanders"])
check("so does one without the favourites", "not in the first" in leaders.problems([r for r in rows if r["card"] not in leaders.KNOWN[:2]], 50)[0])
check("one of them may be missing", leaders.problems([r for r in rows if r["card"] != "Ms. Bumbleflower"], 50), [])
check("a last place that rests on a few players", leaders.problems([{**r, "players": min(r["players"], 9)} for r in rows], 50), ["place 50 rests on 9 players"])
check("names we don't know", leaders.problems([{**r, "card": r["card"] if r["card"] in leaders.KNOWN else None} for r in rows], 50),
      ["only 4 of the first 50 are commanders we know"])

split.on = lambda day: False  # split_check has the three ways to build
with tempfile.TemporaryDirectory() as tmp:
    leaders.FILE, leaders.REJECTED, leaders.PAUSE = Path(tmp) / "a" / "leaders.json", Path(tmp) / "a" / "leaders-rejected.json", 0
    explore.POOL, explore.FIRST, leaders.WHOLE, asked, said = 50, 20, 60, [], []
    pages = lambda url: (asked.append(url), (raw[:40], raw[40:], [])[int(url.rsplit("=", 1)[1]) - 1])[1]  # noqa: E731
    sim.forge_names, sim.precon_cards = lambda: {n.split(" // ")[0].lower() for n in names if n != "Cmd 7"}, Counter
    openbuild.limited = lambda c, p: "extra turn" if c.name == "Cmd 5" else None
    shells.candidate_themes = lambda cb, c: ["tokens", "artifacts", None][len(c.name) % 3:]
    built = lambda c, **k: {"commander": c, "id": f"explore-{c}@1", "ci": "W", "theme": "tokens", "ordinal": 3, "rule": openbuild.RULE, "kind": "ours", **k}  # noqa: E731
    done = lambda c: {"commander": c, "rule": openbuild.RULE, "ok": True, "date": "2026-12-24"}  # noqa: E731
    h = {"decks": {"m": built("Edgar Markov"), "o": built("Old Pick")}, "attempts": [done("Edgar Markov"), done("Old Pick")], "events": []}
    sim.COMBOS = Path(tmp) / "combos.json"
    sim.COMBOS.write_text(json.dumps({"explore-Old Pick@1": [["x", "y"]]}))

    def down(url):
        asked.append(url)
        raise OSError("403 Forbidden")

    # No list: new commanders wait, a rebuild doesn't, and the site is asked once an hour.
    leaders.ask, explore.LIST_BY, explore.HOLD = down, "2999-01-01 00:00", ""
    out = explore.pick(5, h, cb, said.append)
    check("without a list only the rebuild goes on", [r["commander"] for r in out], ["Old Pick"])
    check("and it says why", "403 Forbidden" in said[0] and "no new ones until" in said[-1])
    check("so does the report", "403 Forbidden" in explore.source()[0] and "New commanders wait" in explore.source()[0])
    explore.pick(5, h, cb, said.append)
    check("a page is asked for a few times, and then the next try waits an hour", len(asked), leaders.TRIES)
    explore.LIST_BY = "2000-01-01 00:00"
    out = explore.pick(5, h, cb, said.append)
    check("past the hour set, the old list has to do", (len(out), {r.get("list") for r in out[1:]}, "old list" in said[-1]), (5, {explore.PLAYED}, True))
    explore.LIST_BY = "2999-01-01 00:00"

    # A list that ends early or looks wrong isn't used.
    late = json.loads(leaders.REJECTED.read_text()) | {"at": time.time() - leaders.AGAIN - 1}
    leaders.REJECTED.write_text(json.dumps(late))
    leaders.ask = lambda url: raw[:58] if url.endswith("=1") else []
    check("part of the list isn't the list", (leaders.get(cb, 50, said.append), "only 58 commanders came" in said[-1]), (None, True))
    leaders.REJECTED.write_text(json.dumps(late))
    leaders.ask = lambda url: raw[:20] if url.endswith("=1") else []
    check("a wrong list is turned down and kept to look at", (leaders.get(cb, 50, said.append), leaders.FILE.exists(), len(json.loads(leaders.REJECTED.read_text())["commanders"])),
          (None, False, 19))

    # The list: asked for once, then frozen.
    leaders.REJECTED.write_text("{half a fi")
    check("a damaged file is no list, and no error", (leaders.load(), leaders.failed(), "not asked for yet" in explore.source()[0]), (None, None, True))
    busy = [2]

    def shaky(url):  # page 2 fails twice, and page 1 has rows without a name or a number
        if url.endswith("=2") and busy[0]:
            busy[0] -= 1
            raise OSError("503")
        return pages(url) + ([{"id": 998, "name": None, "pilot_count": 5}, {"id": 999, "name": "x", "pilot_count": None}] if url.endswith("=1") else [])

    leaders.ask, asked[:] = shaky, []
    explore.HOLD = "the split isn't in"
    check("on hold the list is asked for, and only the rebuild goes on", ([r["commander"] for r in explore.pick(60, h, cb, said.append)], leaders.FILE.exists(), "isn't in" in said[-1]),
          (["Old Pick"], True, True))
    check("the report says so", "isn't in" in explore.source()[0] and "CC BY 4.0" in explore.source()[-1])
    explore.LIST_BY = "2000-01-01 00:00"
    check("a hold ends at the hour set", (len(explore.pick(60, h, cb, said.append)) > 40, len(explore.source())), (True, 1))
    explore.HOLD, explore.LIST_BY = "", "2999-01-01 00:00"
    out = explore.pick(60, h, cb, said.append)
    check("asked page by page, once", [u.rsplit("=", 1)[1] for u in asked], ["1", "2", "3"])
    check("the picks are the first places, less what can't be built", {r["commander"] for r in out[1:]},
          {r["card"] for r in rows[:50] if r["card"]} - {"Edgar Markov", "Cmd 5", "Cmd 7"})
    check("each says its place, its players and its list", next((r["ordinal"], r["players"], r["list"]) for r in out if r["commander"] == "The Ur-Dragon"), (3, 800, explore.LED))
    check("the rebuild keeps its old place", (out[0]["commander"], explore.place(out[0])), ("Old Pick", "#3 by card play"))
    order = [r["ordinal"] > 20 for r in out[1:]]
    check("the first places come before the others", (order == sorted(order), any(order)), (True, True))
    leaders.ask = down
    again = explore.pick(60, h, cb, said.append)
    check("the same picks again, without asking", (again == out, len(asked)), (True, 3))
    check("strength is nowhere in a pick", {k for r in out for k in r}, {"commander", "ci", "theme", "ordinal", "list", "players"})
    check("the credit, with its link and license", all(x in explore.source()[0] for x in ("Playgroup.gg](https://", "CC BY 4.0", "players who own")))

print(f"\n{len(bad)} failed" if bad else "\nleaders_check: all ok")
sys.exit(bool(bad))
