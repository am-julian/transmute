#!/usr/bin/env python3
"""Offline checks for the estimated bracket (bracket.py): Wizards' rules line by line, the combo lookup (Spellbook is
stubbed), and which combos count. On a scratch data folder.

Usage: python3 pipeline/bracket_check.py"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bracket  # noqa: E402
import readiness  # noqa: E402
import spellbook  # noqa: E402

fails = []
real_find, real_url = spellbook.find, spellbook.URL


def check(what, got, want=True):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


# ---- The lists
sizes = {k: len(v) for k, v in bracket.GAME_CHANGERS.items()}
check("Wizards' five groups (Dec 14, 2026)", sizes,
      {"disruption": 17, "tutors": 15, "resource advantage": 11, "fast mana": 12, "combo pieces": 4})
check("59 Game Changers, none in two groups", (len(bracket.ALL_GAME_CHANGERS), sum(sizes.values())), (59, 59))
check("Sol Ring isn't one", "Sol Ring" in bracket.ALL_GAME_CHANGERS, False)
check("an extra-turn card is in one list", bracket.EXTRA_TURN & bracket.EXTRA_TURNS, frozenset())
cards = {n: SimpleNamespace(name=n, game_changer=True) for n in bracket.ALL_GAME_CHANGERS}
check("Scryfall agrees: nothing to say", bracket.drift(SimpleNamespace(cards=cards)), [])
cards["Tergrid, God of Fright"].name = "Tergrid, God of Fright // Tergrid's Lantern"
check("a two-faced card matches by its front", bracket.drift(SimpleNamespace(cards=cards)), [])
cards.pop("Entomb")
cards["Sol Ring"] = SimpleNamespace(name="Sol Ring", game_changer=True)
check("Scryfall moved: both ways are named", [("Sol Ring" in x, "Entomb" in x) for x in bracket.drift(SimpleNamespace(cards=cards))],
      [(True, False), (False, True)])
check("card data without the flag says nothing", bracket.drift(SimpleNamespace(cards={"x": SimpleNamespace(name="x", game_changer=False)})), [])

# ---- The rules: (what's on the list, two-card combos, bracket)
plain = ["Sol Ring", "Arcane Signet", "Forest"]
slow = ["Cyclonic Rift", "Entomb", "Rhystic Study", "Smothering Tithe", "Gamble", "Intuition", "Farewell"]  # Game Changers, no fast mana
fast = ["Ancient Tomb", "Mana Vault", "Chrome Mox", "Mox Opal"]
combo = {"cards": ["Bumi, Unleashed", "Ashaya, Soul of the Wild"], "makes": ["Infinite combat phases"], "id": "1-2"}
RULES = [
    ("no rule cards", [], [], 2),
    ("one Game Changer", slow[:1], [], 3),
    ("three", slow[:3], [], 3),
    ("four", slow[:4], [], 4),
    ("six", slow[:6], [], 4),
    ("seven", slow, [], 5),
    ("one fast-mana Game Changer", fast[:1], [], 4),
    ("three fast-mana ones", fast[:3], [], 4),
    ("four fast-mana ones", fast, [], 5),
    ("three fast-mana ones and four others", fast[:3] + slow[:4], [], 5),
    ("a two-card combo", [], [combo], 4),
    ("one extra turn", ["Time Warp"], [], 2),
    ("two extra turns", ["Time Warp", "Nexus of Fate"], [], 4),
    ("a planeswalker that might give more", ["Ral Zarek"], [], 2),
    ("one card with two extra turns", ["Time Stretch"], [], 4),
    ("an extra turn for an opponent", ["Emrakul, the Promised End", "Time Warp"], [], 2),
    ("mass land denial", ["Armageddon"], [], 5),
    ("mass land denial on a card's back", ["Boom // Bust"], [], 5),
    ("evening out lands isn't mass denial (a precon has it)", ["Magus of the Balance"], [], 2),
    ("mass land denial beats a Game Changer", ["Winter Orb", *slow[:1]], [], 5),
]
for what, names, combos, low in RULES:
    b = bracket.estimate(plain + names, combos)
    check(what, b["low"], low)
    check(f"{what}: its title, name and subtitle", (b["title"], b["name"], b["subtitle"]), (f"Bracket {low}", bracket.NAMES[low], bracket.SUBTITLES[low]))
    said = [b["line"], *(r["text"] for r in b["reasons"])]
    check(f"{what}: whole sentences", [s for s in said if not re.fullmatch(r"[A-Z].*\.", s)], [])
    check(f"{what}: no lean without a speed", b["lean"], None)
LINES = [
    (slow[:1], [], "This deck has 1 Game Changer and should play like other Bracket 3 decks."),
    (slow[:2], [], "This deck has 2 Game Changers and should play like other Bracket 3 decks."),
    (fast[:1], [], "It has fast mana (Ancient Tomb)."),
    (fast[:3], [], "It has fast mana (Ancient Tomb, Chrome Mox and Mana Vault)."),
    (fast[:1] + slow[:2], [], "It has fast mana (Ancient Tomb)."),
    ([], [combo], "It has two cards that together can loop forever or win on the spot."),
    (slow[:4], [combo, {**combo, "cards": ["A", "B"]}],
     "It has 4 Game Changers and 2 pairs of cards that can loop forever or win on the spot."),
    ([], [], "This deck has 0 Game Changers and should play like other Bracket 2 decks."),
    ([], None, "This deck has 0 Game Changers and should play like other Bracket 2 decks."),
    (fast[:1] + slow[:3], [], "It has 4 Game Changers."),
    (["Armageddon"], [combo], "It has a way to destroy, return or shut off many lands at once."),
]
for names, combos, line in LINES:
    check(f"in a few words: {names} {combos}", bracket.estimate(names, combos)["line"], line)
check("the same card twice counts once", bracket.estimate(["Entomb", "Entomb"])["line"], LINES[0][2])
check("the same combo twice counts once", len(bracket.estimate([], [combo, {**combo, "cards": combo["cards"][::-1]}])["counts"][2]["combos"]), 1)
check("the reasons run from the highest bracket down", [r["bracket"] for r in bracket.estimate(slow[:1], [combo])["reasons"]], [4, 3])

check("only fast mana: said once", [r["kind"] for r in bracket.estimate(fast[:1])["reasons"]], ["fast_mana"])
check("others too: both", [r["kind"] for r in bracket.estimate(fast[:1] + slow[:1])["reasons"]], ["fast_mana", "game_changers"])

# ---- What the "Why" panel counts
rows = lambda *a: [(c["label"], c["n"], c.get("cards", c.get("combos"))) for c in bracket.estimate(*a)["counts"]]  # noqa: E731
check("nothing to count, combos not looked up", rows(plain),
      [("Game Changers", 0, []), ("Intentional Extra Turns", 0, []), ("Two-Card Combos", None, []), ("Mass Land Denial", 0, [])])
check("the cards behind each count", rows(["Entomb", "Ancient Tomb", "Time Warp", "Armageddon"], [combo]),
      [("Game Changers", 2, ["Ancient Tomb", "Entomb"]), ("Intentional Extra Turns", 1, ["Time Warp"]), ("Two-Card Combos", 1, [combo]), ("Mass Land Denial", 1, ["Armageddon"])])

# ---- Which end of the bracket: speed next to the field precons, both measures agreeing
(mv1, mv2, mv3), (r1, r2, r3) = bracket.PRECON_MV, bracket.PRECON_RAMP
check("the cut-offs run upward", mv1 < mv2 < mv3 and r1 < r2 < r3)
LEANS = [
    (2, (mv1 - 0.1, r3 + 1), "high"), (2, (mv3 + 0.1, r1 - 1), "low"), (2, (mv2, r2), None),
    (2, (mv1 - 0.1, r2), None), (2, (mv2, r3 + 1), None), (2, (mv1 - 0.1, r1 - 1), None),
    (2, (mv1, r3), None),  # no faster than three quarters of them: just as fast
    (3, (mv2, r2), "low"), (3, (mv3 + 0.1, r1 - 1), "low"), (3, (mv1 - 0.1, r2), None), (3, (mv1 - 0.1, r3 + 1), None),
    (1, (mv1 - 0.1, r3 + 1), None), (4, (mv3 + 0.1, r1 - 1), None), (5, (mv1 - 0.1, r3 + 1), None), (2, None, None),
]
for low, pace, want in LEANS:
    check(f"the lean of a bracket {low} deck at {pace}", bracket.lean(low, pace), want)
quick, sluggish = (mv1 - 0.1, r3 + 1), (mv3 + 0.1, r1 - 1)
check("the high end, in words", bracket.estimate([], [], quick)["line"], "This deck has 0 Game Changers, but may play at the high end of Bracket 2.")
check("the low end of 3, in words", bracket.estimate(slow[:2], [], sluggish)["line"], "This deck has 2 Game Changers, but may play at the low end of Bracket 3.")
c = lambda cmc, type_="Creature", roles=(): {"name": "x", "type": type_, "cmc": cmc, "roles": list(roles)}  # noqa: E731
check("speed counts nonland cards, a land on the back included",
      bracket.speed([c(2, roles=["ramp"]), c(4, "Instant // Land"), c(0, "Basic Land — Forest"), c(0, "Land", ["ramp"])]), (3.0, 1))
check("a list with only lands has no speed", bracket.speed([c(0, "Land")]), None)

# ---- Which two-card combos count (what each makes: Commander Spellbook's own words, read Dec 28, 2026)
MAKES = [
    ("Bumi, Unleashed + Ashaya, Soul of the Wild", ["Infinite combat phases", "Infinite green mana"], True),
    ("Chatterfang, Squirrel General + Pitiless Plunderer", ["Reduce the toughness of creatures opponents control to 0", "Infinite death triggers"], True),
    ("Thassa's Oracle + Demonic Consultation", ["Exile your library", "Win the game"], True),
    ("Toralf, God of Fury + Blasphemous Act", ["Near-infinite damage"], False),
    ("Devastating Onslaught + Terror of the Peaks", ["Near-infinite damage"], False),
    ("Vraska, Betrayal's Sting + Innkeeper's Talent", ["Target opponent loses the game"], False),
    ("Blightsteel Colossus + Blade of Selves", ["Each opponent loses the game"], False),  # by attacking: a big swing, not a combo
    ("no word on what it makes", [], False),
]
for what, makes, counts in MAKES:
    b = bracket.estimate([], [{"cards": what.split(" + "), "makes": makes, "id": "1"}])
    check(f"{what} counts" if counts else f"{what} doesn't count", (b["title"], len(b["reasons"])), ("Bracket 4", 1) if counts else ("Bracket 2", 0))
check("it says only what never stops or wins", bracket.estimate([], [{"cards": ["A", "B"], "makes": MAKES[1][1]}])["counts"][2]["combos"][0]["makes"],
      ["Infinite death triggers"])
check("what isn't looked up is said", (bracket.estimate([])["combos_checked"], bracket.estimate([], [])["combos_checked"]), (False, True))

# ---- The lookup, on a scratch folder
data = Path(tempfile.mkdtemp())
bracket.DATA, bracket.COMBOS, bracket.PAUSE = data, data / "cache" / "combos", 0
(data / "decks" / "demo").mkdir(parents=True)


def deck(where, commander, *names):
    d = {"slug": Path(where).name, "commander": {"name": commander}, "cards": [{"name": n} for n in names]}
    (data / "decks" / f"{where}.json").write_text(json.dumps(d))
    return d


asked = []


def found(commanders, cards, every=False, within=None):
    asked.append((commanders, len(cards)))
    return {"included": [{**combo, "needs": 0}, {"cards": ["A", "B"], "makes": ["Win the game"], "id": "3", "needs": 1},
                         {"cards": ["A", "B", "C"], "makes": ["Win the game"], "id": "4", "needs": 0}] if "Ashaya, Soul of the Wild" in cards else []}


toph = deck("toph", "Toph + Bumi, Unleashed", "Ashaya, Soul of the Wild", "Forest")
deck("demo/krenko", "Krenko", "Sol Ring")
(data / "decks" / "broken.json").write_text("{")
quiet = lambda *a: None  # noqa: E731
check("before anyone asks", bracket.of(toph)["combos_checked"], False)
bracket.DOWN_AFTER = 2
spellbook.find = lambda *a, **k: None
check("Spellbook down: nothing looked up", bracket.check_all(quiet), 0)
check("and it still isn't called checked", bracket.of(toph)["combos_checked"], False)
os.environ["TRANSMUTE_SITE"] = "1"
started = []
bracket.subprocess = SimpleNamespace(Popen=lambda *a, **k: started.append(a), DEVNULL=None)
bracket.nudge()
check("just after it was down, it's left alone", started, [])
spellbook.find = found
check("nor is each list, for a while", bracket.check_all(quiet), 0)
for p in bracket.COMBOS.glob("*.failed"):
    os.utime(p, (0, 0))
check("both collections' decks are looked up", bracket.check_all(quiet), 2)
check("partners are both commanders", asked[1][0] if len(asked) > 1 else None, ["Toph", "Bumi, Unleashed"])
b = bracket.of(toph)
check("two cards that need nothing else make a two-card combo", [x["cards"] for x in b["counts"][2]["combos"]], [combo["cards"]])
check("and it says what it makes", (b["title"], b["counts"][2]["combos"][0]["makes"], b["counts"][2]["combos"][0]["id"]), ("Bracket 4", ["Infinite combat phases"], "1-2"))
check("nobody asks twice", (bracket.check_all(quiet), len(asked)), (0, 2))
check("the lock and the note that it was down are gone", sorted(p.name for p in bracket.COMBOS.glob(".*")), [])
bracket.nudge()
check("a page asks for the lookup", len(started), 1)
del os.environ["TRANSMUTE_SITE"]
bracket.nudge()
check("a check or a command line doesn't", len(started), 1)
changed = {**toph, "cards": toph["cards"] + [{"name": "Sol Ring"}]}
check("a changed list is looked up again", bracket.of(changed)["combos_checked"], False)
spellbook.find = lambda commanders, cards, every=False, within=None: None if commanders == ["Bad"] else found(commanders, cards)
deck("a-bad", "Bad", "Forest")
deck("b-good", "Good", "Forest")
(data / "decks" / "history").mkdir()
deck("history/old", "Old", "Forest")
check("one list without an answer doesn't hold up the next, and old versions aren't asked about", bracket.check_all(quiet), 1)
check("nor does it call Spellbook down", (bracket.COMBOS / ".down").exists(), False)
spellbook.find = found
os.utime(bracket._combo_file(*bracket._cards(toph)), (0, 0))
check("an old answer is asked for again", bracket.check_all(quiet), 1)
(bracket.COMBOS / ".lock").touch()
deck("new", "Meren", "Sol Ring")
check("one lookup at a time", bracket.check_all(quiet), 0)
os.utime(bracket.COMBOS / ".lock", (0, 0))
check("a lookup that died doesn't block the next", bracket.check_all(quiet), 1)

# ---- While the reveal card waits: a few seconds, on the site only
fresh = {"commander": {"name": "Fresh"}, "cards": [{"name": "Forest"}]}
waits = []


def slow_find(commanders, cards, every=False, within=None):
    waits.append(within)


spellbook.find = slow_find
bracket.look_now(fresh)
check("not from a check or a command line", waits, [])
os.environ["TRANSMUTE_SITE"] = "1"
bracket.look_now(fresh)
check("it gives the whole lookup a few seconds", waits, [bracket.NOW])
check("running out of time leaves no mark", (bracket._combo_file(["Fresh"], ["Forest"]).with_suffix(".failed").exists(), bracket.of(fresh)["combos_checked"]), (False, False))
(bracket.COMBOS / ".down").touch()
bracket.look_now(fresh)
check("Spellbook just went down: no wait", len(waits), 1)
(bracket.COMBOS / ".down").unlink()
bracket.look_now(fresh)
check("the last page waited in vain: no wait", len(waits), 1)
(bracket.COMBOS / ".slow").unlink()
spellbook.find = found
bracket.look_now(fresh)
check("an answer in time is there for the card, and for the deck's page", bracket.of({**fresh, "slug": "fresh"})["combos_checked"])
n = len(asked)
bracket.look_now(fresh)
check("and isn't asked for again", len(asked), n)
del os.environ["TRANSMUTE_SITE"]

# ---- The two cards behind the commander on the reveal card
gp = {"steps": [{"label": "Big", "kind": "enabler"}, {"label": "Win", "kind": "payoff"}], "fantasy_cards": ["Not here", "Pick"]}
card = lambda name, steps, impact, **kw: {"name": name, "image": f"{name}.jpg", "steps": steps, "impact": impact, **kw}  # noqa: E731
d = {"cards": [card("Pick", [0], 1), card("Best payoff", [1], 9), card("Payoff", [1], 5), card("Enabler", [0], 99), card("Forest", [1], 50, qty=30)]}
check("the plan's own pick in the deck, then its best payoff", [x["name"] for x in readiness.showcase(gp, d)], ["Pick", "Best payoff"])
check("no pick made the deck: two payoffs", [x["name"] for x in readiness.showcase({**gp, "fantasy_cards": []}, d)], ["Best payoff", "Payoff"])
check("no plan, no cards", readiness.showcase(None, d), [])

# ---- Every page of Spellbook's answer
pages = {"": {"next": real_url + "&offset=100", "results": {"included": [], "almostIncluded": []}},
         "&offset=100": {"next": None, "results": {"included": [{"uses": [{"card": {"name": "A"}}], "id": "9", "produces": [{"feature": {"name": "Win the game"}}]}]}}}


class Page:
    def __init__(self, req, timeout):
        self.body = json.dumps(pages[req.full_url.removeprefix(real_url)]).encode()

    def __enter__(self):
        return io.BytesIO(self.body)

    def __exit__(self, *a):
        pass


spellbook.urllib = SimpleNamespace(request=SimpleNamespace(Request=urllib.request.Request, urlopen=Page))
check("the first page alone, as the builder asks", len(real_find(["X"], ["A"])["included"]), 0)
check("every page, for the bracket", [(c["id"], c["makes"]) for c in real_find(["X"], ["A"], every=True)["included"]], [("9", ["Win the game"])])

Page.__init__ = lambda self, req, timeout: (setattr(self, "body", json.dumps(pages[req.full_url.removeprefix(real_url)]).encode()), used.append(timeout))[0]
used = []
check("a deadline still reads every page", len(real_find(["X"], ["A"], every=True, within=5)["included"]), 1)
check("each request gets what's left of it", used == sorted(used, reverse=True) and 0 < used[-1] <= 5)
check("no time left: no answer", real_find(["X"], ["A"], every=True, within=0), None)

# ---- A page that waits for the lookup: never long, never broken by it
class Stall(BaseHTTPRequestHandler):
    """Spellbook answering a byte at a time: each read is quick, the whole answer never comes."""

    def do_POST(self):
        self.send_response(200)
        self.end_headers()
        with contextlib.suppress(OSError):
            for _ in range(40):
                self.wfile.write(b" ")
                self.wfile.flush()
                time.sleep(0.1)

    def log_message(self, *a):
        pass


stall = ThreadingHTTPServer(("127.0.0.1", 0), Stall)
stall.daemon_threads = True
threading.Thread(target=stall.serve_forever, daemon=True).start()
spellbook.urllib, spellbook.URL, spellbook.find = urllib, f"http://127.0.0.1:{stall.server_port}/", real_find
keep_dir, keep_now, bracket.COMBOS, bracket.NOW = bracket.COMBOS, bracket.NOW, Path(tempfile.mkdtemp()) / "combos", 0.5
os.environ["TRANSMUTE_SITE"] = "1"
new = {"commander": {"name": "X"}, "cards": [{"name": "A"}]}
t = time.monotonic()
bracket.look_now(new)
check("a lookup that trickles in is left at the limit", 0.4 < time.monotonic() - t < 1.5)
check("with no mark on the list itself", [p.name for p in bracket.COMBOS.iterdir()], [".slow"])
t = time.monotonic()
bracket.look_now(new)
check("and the next page doesn't wait again", time.monotonic() - t < 0.2)
(bracket.COMBOS / ".slow").unlink()
spellbook.find = lambda *a, **k: {"included": ["not a combo"]}
bracket.look_now(new)
check("an answer nobody expected doesn't break the page", (bracket.COMBOS / ".slow").exists())
del os.environ["TRANSMUTE_SITE"]
stall.shutdown()
bracket.COMBOS, bracket.NOW = keep_dir, keep_now

# ---- The site's own decks: every one gets a bracket
saved = Path(__file__).resolve().parent.parent / "data" / "decks"
for p in sorted(saved.glob("*.json")):
    b = bracket.of(json.loads(p.read_text()))
    check(f"{p.stem} has a bracket", 2 <= b["low"] <= 5 and bool(b["line"]))

for f in fails:
    print("FAIL", f)
print("bracket_check: all passed" if not fails else f"bracket_check: {len(fails)} failed")
sys.exit(1 if fails else 0)
