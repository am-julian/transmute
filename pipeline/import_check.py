"""Offline checks for importing a pasted list (decklist.check_list): which card leads it, and what is refused before
Claude is ever asked. Needs card data (npm run index). Saves nothing."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import DATA  # noqa: E402

if not (DATA / "scryfall" / "oracle-cards.jsonl.gz").exists():
    print("import_check skipped: no card data yet (run: npm run index)")
    sys.exit()

import cardbase  # noqa: E402
import decklist  # noqa: E402
import plan  # noqa: E402

fails = []


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


cb = cardbase.load()
asked = []
plan.for_list = lambda *a, **k: asked.append(1)


def lead(text):
    cmd, cards, basics, _ = decklist.check_list(cb, text)
    return cmd.name, len(cards) + sum(basics.values()) + 1


def wrong(text):
    """What it says. Asked through import_deck, so a list that gets past the check would reach the plan."""
    try:
        decklist.import_deck(text, cb=cb, save=False)
        return ["imported"]
    except ValueError as e:
        return str(e).split("\n")


G = "1 Sol Ring\n1 Rampant Growth\n1 Cultivate\n"
FILL = G + "96 Forest\n"  # 99 cards
check("the first row leads", lead("1 Ghalta, Primal Hunger\n" + FILL), ("Ghalta, Primal Hunger", 100))
check("another legend further down doesn't", lead("1 Ghalta, Primal Hunger\n" + G + "1 Marwyn, the Nurturer\n95 Forest"), ("Ghalta, Primal Hunger", 100))
check("a Commander section leads", lead(FILL + "\nCommander\n1 Ghalta, Primal Hunger"), ("Ghalta, Primal Hunger", 100))
check("*CMDR* leads", lead(FILL + "1x Ghalta, Primal Hunger (RIX) 130 *CMDR*"), ("Ghalta, Primal Hunger", 100))
check("and so does Archidekt's category", lead(FILL + "1x Ghalta, Primal Hunger (rix) 130 [Commander{top}]"), ("Ghalta, Primal Hunger", 100))
P = "1 Tymna the Weaver\n1 Thrasios, Triton Hero\n"
check("two partners on the first two rows", lead(P + G + "95 Forest"), ("Tymna the Weaver + Thrasios, Triton Hero", 100))
check("two marked partners", lead(G + "95 Forest\nCommanders\n" + P), ("Tymna the Weaver + Thrasios, Triton Hero", 100))
check("the reader's own headings aren't cards", lead("Commander (1)\n1 Ghalta, Primal Hunger\n\nArtifacts (1)\n" + FILL.replace("1 Cultivate", "Sorceries (2)\n1 Cultivate")),
      ("Ghalta, Primal Hunger", 100))
check("a list without numbers", lead("Ghalta, Primal Hunger\n" + "\n".join(["Sol Ring", "Rampant Growth", "Cultivate"] + ["Forest"] * 96)), ("Ghalta, Primal Hunger", 100))
R = "1 Marwyn, the Nurturer\n1 Cultivate\n"
for what, text in {
    "a plain heading right under the commander": "Commander\n1 Ghalta, Primal Hunger\nCreatures\n" + R + "97 Forest",
    "a commented one": "// Commander\n1 Ghalta, Primal Hunger\n// Creatures\n" + R + "97 Forest",
    "no second heading at all": "Commander\n1 Ghalta, Primal Hunger\n" + R + "97 Forest",
    "or a deck's cards that couldn't lead": "Commander\n1 Ghalta, Primal Hunger\n1 Cultivate\n98 Forest",
    "Archidekt categories that only mention commanders": "1x Ghalta, Primal Hunger (rix) 130 [Commander{top}]\n1x Swiftfoot Boots (cmm) 1 [Protect Commander]\n1x Marwyn, the Nurturer (dom) 1 [Commander Synergy]\n97x Forest (unf) 1 [Land]",
    "Archidekt's maybeboard": "1x Ghalta, Primal Hunger (rix) 130 [Commander{top}]\n1x Cultivate (cmm) 1 [Maybeboard{noDeck}{noPrice},Ramp]\n99x Forest (unf) 1 [Land]",
}.items():
    check(what, lead(text), ("Ghalta, Primal Hunger", 100))
check("two partners under a heading, then the deck", lead("Commander\n" + P + G + "95 Forest"), ("Tymna the Weaver + Thrasios, Triton Hero", 100))
check("sim.py's reading is as it was", decklist.parse("1 Ghalta, Primal Hunger *CMDR*\nCreatures (3)\n2x Forest (UNF) 239 *F*"),
      ([(1, "Ghalta, Primal Hunger", False), (1, "Creatures (3)", False), (2, "Forest", False)], []))

GH = "1 Ghalta, Primal Hunger\n"
check("97 cards", wrong(GH + G + "93 Forest"), ["97 cards. A deck needs 100."])
check("a first row that can't lead", wrong("1 Sol Ring\n1 Ghalta, Primal Hunger\n98 Forest"), ["The first row should be your commander. Sol Ring can't be one."])
check("a marked card that can't", wrong("1 Sol Ring *CMDR*\n99 Forest"), ["Sol Ring can't be a commander."])
check("two marked that can't go together", wrong("Commander\n1 Ghalta, Primal Hunger\n1 Marwyn, the Nurturer\nDeck\n98 Forest"),
      ["Ghalta, Primal Hunger and Marwyn, the Nurturer can't lead a deck together."])
for pair in ("1 The Tenth Doctor\n1 Rose Tyler\n", "1 Wilson, Refined Grizzly\n1 Candlekeep Sage\n"):
    for how, text in {"marked": "Commander\n" + pair + "\nDeck\n98 Wastes", "first": pair + "98 Wastes"}.items():
        check(f"a pair Transmute doesn't know yet, {how}", wrong(text), [decklist.NO_PAIR])
check("a card nobody knows, or that isn't legal", wrong(GH + "1 Sol Rin\n1 Black Lotus\n97 Forest"), ["Not found, or not legal in Commander: Sol Rin, Black Lotus."])
check("a marked commander nobody knows is only that", wrong("1 Sol Ring\n98 Forest\nCommander\n1 Ghalta, Primal Hunge"), ["Not found, or not legal in Commander: Ghalta, Primal Hunge."])
check("a card twice", wrong(GH + "2 Sol Ring\n1 Cultivate\n1 Cultivate\n95 Forest"), ["More than one copy of: Sol Ring, Cultivate."])
check("a card that allows many copies", wrong("1 Marrow-Gnawer\n30 Relentless Rats\n69 Swamp"), ["Transmute can't import decks with several copies of Relentless Rats yet."])
check("even one with a limit", wrong("1 Torbran, Thane of Red Fell\n7 Seven Dwarves\n92 Mountain"), ["Transmute can't import decks with several copies of Seven Dwarves yet."])
check("one of those is fine", lead("1 Marrow-Gnawer\n1 Relentless Rats\n98 Swamp")[1], 100)
check("another colour", wrong(GH + "1 Counterspell\n98 Forest"), ["Outside Ghalta, Primal Hunger's colors: Counterspell."])
check("everything at once", wrong(GH + "2 Sol Ring\n1 Counterspell\n1 Nothing Here\n10 Forest"),
      ["15 cards. A deck needs 100.", "Not found, or not legal in Commander: Nothing Here.", "More than one copy of: Sol Ring.", "Outside Ghalta, Primal Hunger's colors: Counterspell."])
check("a line that isn't a card is named when the count is off", wrong(GH + "Sol Rin\n98 Forest"), ["99 cards. A deck needs 100. Not read as cards: Sol Rin."])
check("nothing pasted", wrong("\n\n"), ['No cards found. Paste one card per line, like "1 Sol Ring".'])
check("none of these asked Claude", asked, [])

print("\n".join(["import_check FAILED:"] + fails) if fails else "import_check: all passed")
sys.exit(bool(fails))
