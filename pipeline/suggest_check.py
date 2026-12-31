#!/usr/bin/env python3
"""What the entry box suggests as you type (playstyle.suggest): run by scripts/test.sh. Card types are made up here, so it
needs no card data."""
import sys
from pathlib import Path
from types import SimpleNamespace as Card

sys.path.insert(0, str(Path(__file__).resolve().parent))
import playstyle  # noqa: E402

fails = 0


def check(what, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {what}: got {got!r}, want {want!r}")


def cards(n, kind):
    return [Card(can_command=True, type_line=f"Legendary Creature \u2014 {kind}", tags=(), text="", rank=None) for _ in range(n)]


CB = Card(cards=dict(enumerate([*cards(5, "Elder Dragon"), *cards(2, "Drake"), *cards(1, "Dragonfly Wizard"), *cards(3, "Goblin Warrior"),
                                Card(can_command=True, type_line="Legendary Creature \u2014 Human Wizard // Legendary Planeswalker \u2014 Jace", tags=(), text="", rank=None),
                                Card(can_command=False, type_line="Creature \u2014 Dryad", tags=(), text="", rank=None)])), tag_label={})


def seen(q):
    return [" \u00b7 ".join(filter(None, (s["label"], s.get("via")))) for s in playstyle.suggest(q, cb=CB)]


check("dra: dragons, never Wheels", seen("dra"), ["Dragon tribal", "Drake tribal"])
check("draw: Wheels, and why", seen("draw"), ["Wheels \u00b7 draw matters"])
check("drain: Aristocrats", seen("drain"), ["Aristocrats \u00b7 drain"])
check("a plural finds the type", seen("dragons"), ["Dragon tribal"])
check("and so does the whole phrase", seen("dragon tribal"), ["Dragon tribal"])
check("the start of any word in a label counts from two letters", seen("cl"), ["Treasure, Food, and Clues"])
check("a label match doesn't explain itself", seen("goad"), ["Goad"])
check("a type no legal commander has isn't suggested", seen("dryad"), [])
check("a planeswalker on the back is no creature type", (seen("jace"), seen("human")), ([], ["Human tribal"]))
check("only the start of a type was typed: the page puts a commander first", [s.get("part") for s in playstyle.suggest("gob", cb=CB)], [True])
check("the whole word, or the phrase: the type comes first", [s.get("part") for q in ("goblin", "goblins", "goblin tri") for s in playstyle.suggest(q, cb=CB)], [None] * 3)
check("a short name for a playstyle counts when it's all of it", seen("sac"), ["Aristocrats \u00b7 sac"])
check("one letter finds nothing", seen("d"), [])
for q in ("dra", "goblin"):
    for s in playstyle.suggest(q, cb=CB):
        ps = playstyle.resolve(s["key"], CB)
        check(f"picking {s['label']} finds the whole playstyle", (ps["source"], len(ps["steps"])), ("typal", 2))
check("drain is a suggestion only: typed on its own it isn't Aristocrats", (playstyle.resolve("drain", CB) or {}).get("key"), None)

if fails:
    sys.exit(1)
print("suggest_check: all passed")
