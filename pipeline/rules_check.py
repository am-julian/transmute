#!/usr/bin/env python3
"""Offline checks for what the builder reads off the card (no Claude calls): run after changing plan.py.

Each case comes from an eval note: The Gitrog needed creatures that are big for their cost (round 6), Ghalta's
reminder text named planeswalkers, Avatar Aang's own name read as "counts Avatars".

Usage: python3 pipeline/rules_check.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bracket  # noqa: E402
import cardbase  # noqa: E402
import decklist  # noqa: E402
import plan  # noqa: E402

BIG_FOR_COST = {"tags": [], "oracle": [], "type": "Creature", "min_power": 4, "min_ratio": 1.25, "max_mv": 4}
SYGG_DRAIN = {"tags": ["opponent-loses-life", "drain-life"], "oracle": [], "min_amount": 3}  # Sygg's 3-life bar
HASTE = {"tags": ["gives-haste"], "oracle": []}
MANA_DORK = {"tags": [], "oracle": ["{t}: add"], "type": "Creature"}
OVERRUN = {"tags": ["overrun", "power-doubler", "power-boost-to-all", "anthem"], "oracle": [], "tokens_ok": False}
MATCHES = [  # (matcher, card, should match)
    (SYGG_DRAIN, "Blood Artist", False),             # 1 point (Dec 21)
    (SYGG_DRAIN, "Zulaport Cutthroat", False),
    (SYGG_DRAIN, "Gray Merchant of Asphodel", True),  # "equal to": no cap
    ({"tags": [], "oracle": [], "type": "Aura"}, "Spirit Mantle", True),  # a type-only step (Light-Paws)
    (HASTE, "Toph, the Blind Bandit", False),       # earthbend gives haste to a land, not Ghalta (Dec 21)
    (HASTE, "Rockalanche", False),
    (HASTE, "Lightning Greaves", True),
    (HASTE, "Sneak Attack", True),                  # "that creature gains haste"
    (HASTE, "Footfall Crater", True),               # a land's ability that hastes a creature
    ({"tags": ["gives-indestructible"]}, "Terra Eternal", False),  # lands only
    (OVERRUN, "Tifa Lockhart", False),              # doubles only her own power (Ghalta, Dec 22)
    (OVERRUN, "Sandstorm Salvager", False),         # tokens only, in a plan with no tokens
    ({**OVERRUN, "tokens_ok": True}, "Phantom General", True),  # tokens only is fine in a token plan (Baylen)
    (OVERRUN, "Craterhoof Behemoth", True),
    (OVERRUN, "Baru, Wurmspeaker", True),           # a tribal pump: the commander may share the type
    ({**OVERRUN, "tribes": ["dinosaur"]}, "Baru, Wurmspeaker", False),     # ...but Ghalta has no Wurms (Dec 22)
    ({**OVERRUN, "tribes": ["dinosaur"]}, "Regal Imperiosaur", True),
    (MANA_DORK, "Joiner Adept", False),             # "{t}: add" is its lands' ability; it makes no mana itself
    (MANA_DORK, "Dune Chanter", False),
    (MANA_DORK, "Llanowar Tribe", True),
    (BIG_FOR_COST, "Steel Leaf Champion", True),   # 3 mana, 5 power
    (BIG_FOR_COST, "Questing Beast", False),       # 4 mana, 4 power: not big for its cost
    (BIG_FOR_COST, "Fierce Empath", False),        # 3 mana, 1 power (Ghalta note, round 1)
    ({"tags": [], "oracle": [], "type": "Creature", "keywords": ["flying"]}, "Serra Angel", True),
    ({"tags": [], "oracle": [], "type": "Creature", "keywords": ["flying"]}, "Grizzly Bears", False),
    ({"tags": [], "oracle": [], "type": "Creature", "min_toughness": 4}, "Wall of Omens", True),
    ({"tags": [], "oracle": [], "type": "Creature", "max_power": 1}, "Serra Angel", False),
]
COUNTS = [  # (commander, must include, must not include)
    ("The Gitrog, Ravenous Ride", {"power"}, set()),
    ("Ghalta, Primal Hunger", {"power"}, {"planeswalkers"}),
    ("Krenko, Mob Boss", {"Goblin cards"}, set()),
    ("Avatar Aang // Aang, Master of Elements", set(), {"Avatar cards"}),
    ("The Ur-Dragon", {"Dragon cards"}, set()),
    ("Arcades, the Strategist", {"toughness", "creatures with defender"}, set()),
    ("Abuelo, Ancestral Echo", set(), {"artifacts"}),       # "creature or artifact": either will do (round 6 rebuild)
    ("Tannuk, Steadfast Second", set(), {"artifacts"}),     # "artifact cards and red creature cards"
    ("Urza, Lord High Artificer", {"artifacts"}, set()),    # an artifact commander still counts artifacts
]
THRESHOLDS = [  # (commander, a phrase one of its bars must contain)
    ("Sygg, River Cutthroat", "3 or more life"),
    ("Ixhel, Scion of Atraxa", "three or more poison"),
]


LIFE_BARS = [  # (commander, the life-loss bar its text sets, or None)
    ("Sygg, River Cutthroat", 3),
    ("Y'shtola, Night's Blessed", 4),
    ("Frodo, Adventurous Hobbit", None),
    ("Spinneret and Spiderling", None),  # "whenever ~ deals 4 or more damage": the commander's own damage  # "gained 3 or more life": the other direction
    ("Rune-Tail, Kitsune Ascendant // Rune-Tail's Essence", None),  # a life total, not life lost
]

CARD_BARS = [  # (commander, the bar it sets on single cards of yours)
    ("Goreclaw, Terror of Qal Sisma", {"min_power": 4}),
    ("Y'shtola, Night's Blessed", {"min_mv": 3}),
    ("Delney, Streetwise Lookout", {}),  # power 3 or greater is the opponents' blockers
]
POWER_MATTERS = [  # (commander, does its text count power?): min_ratio only survives validate() when it does (Dec 23)
    ("The Gitrog, Ravenous Ride", True),    # "X is the sacrificed creature's power"
    ("Ghalta, Primal Hunger", True),
    ("Ziatora, the Incinerator", True),
    ("Coram, the Undertaker", True),
    ("Maelstrom Wanderer", False),          # cascade casts bombs free: their power per mana means nothing
    ("Sygg, River Cutthroat", False),       # a life bar, not power (its min_power comes from apply_life_bar)
    ("Krenko, Mob Boss", False),
]
BAR_FORCED = [  # (commander, must each drain card reach the bar alone?)
    ("Sygg, River Cutthroat", True),        # adds no loss itself
    ("Y'shtola, Night's Blessed", False),   # drains 2 per 3+ spell: two spells reach 4 together
]


CAST_COSTS = [  # (card, what it really costs to cast): some spells are cast for under their mana value (Dec 21)
    ("Fierce Guardianship", 1), ("Benevolent River Spirit", 7), ("Force of Will", 1), ("Mulldrifter", 3), ("Jodah, the Unifier", 5), ("Avenger of Zendikar", 7),
]

IMPORT_NAMES = [  # (line in a pasted list, card it is): export notes after the name (precon lists, Dec 22)
    ("1 Clearwater Pathway / Murkwater Pathway (ZNR) 286", "Clearwater Pathway // Murkwater Pathway"),  # one-slash export
    ("1 Norman Osborn / Green Goblin (SPM) 220 *F*", "Norman Osborn // Green Goblin"),
    ("1 Sheoldred / The True Scriptures (MOM) 125", "Sheoldred // The True Scriptures"),
    ("1 Auntie Ool, Cursewretch (Borderless) [ECC] (F)", "Auntie Ool, Cursewretch"),
    ("1 The Borg Queen (Borderless) (Face Commanders) [TRC]", "The Borg Queen"),
    ("1 Locutus of Borg (01a15a6c-cca6-735b-a8ca-8916951358bd) [TRC]", "Locutus of Borg"),
    ("1 Sol Ring (Reprinted Cards) [TRC]", "Sol Ring"),
    ("1 Mister Fantastic", "Mister Fantastic"),
    ("1 Vox, Child of the Collective", "Võx, Child of the Collective"),  # accent lost in the paste
    ("1 Central Plexus Core (Reprinted Cards) [TRC]", "The Immortal Sun"),  # the Star Trek printing's own name
    ("1 Not A Real Card (Borderless)", None),  # never guessed
]


def main() -> int:
    cb = cardbase.load()
    plan._learn_types(cb)  # creature types for tribal pumps (narrow() does this in a build)
    bad = []
    for m, name, want in MATCHES:
        c = cb.find(name)
        if c is None:
            bad.append(f"missing card {name}")
        elif plan.matches(m, c) != want:
            bad.append(f"{name}: matches {m} should be {want}")
    for name, yes, no in COUNTS:
        c = cb.find(name)
        got = {x["what"] for x in plan.counts(cb, c)} if c else set()
        if c is None:
            bad.append(f"missing commander {name}")
        elif not yes <= got or got & no:
            bad.append(f"{name}: counts {sorted(got)}, want {sorted(yes)} and none of {sorted(no)}")
    for name, phrase in THRESHOLDS:
        c = cb.find(name)
        if c is None or not any(phrase in t for t in plan.thresholds(c)):
            bad.append(f"{name}: thresholds {plan.thresholds(c) if c else None}, want one with {phrase!r}")
    for name, want in LIFE_BARS:
        c = cb.find(name)
        if c is None or plan.life_bar(c) != want:
            bad.append(f"{name}: life bar {plan.life_bar(c) if c else None}, want {want}")
    for name, want in POWER_MATTERS:
        c = cb.find(name)
        if c is None or plan.power_matters(c) != want:
            bad.append(f"{name}: power_matters should be {want}")
    for name, forced in BAR_FORCED:
        c = cb.find(name)
        step = {"label": "drain", "match": {"tags": ["drain-life"], "oracle": []}}
        if c is None or bool(plan.apply_life_bar(c, {"steps": [step]})) != forced:
            bad.append(f"{name}: per-card bar forced should be {forced}")
    for name, want in CARD_BARS:
        c = cb.find(name)
        if c is None or plan.card_bars(c) != want:
            bad.append(f"{name}: card bars {plan.card_bars(c) if c else None}, want {want}")
    for name, want in CAST_COSTS:
        c = cb.find(name)
        if c is None or plan.cast_cost(c) != want:
            bad.append(f"{name}: cast cost {plan.cast_cost(c) if c else None}, want {want}")
    for line, want in IMPORT_NAMES:
        (_, name, _), = decklist.parse(line)[0]
        c = decklist._lookup(cb, name)
        if (c.name if c else None) != want:
            bad.append(f"import {line!r}: read as {c.name if c else None}, want {want}")
    for line in bracket.drift(cb):  # Wizards or Scryfall moved, not this repo: say so, don't fail everyone's checks
        print("NOTE  Game Changers:", line)
    for line in bad:
        print("FAIL", line)
    total = len(MATCHES) + len(COUNTS) + len(THRESHOLDS) + len(LIFE_BARS) + len(BAR_FORCED) + len(CARD_BARS) + len(CAST_COSTS) + len(IMPORT_NAMES)
    print(f"{total - len(bad)}/{total} checks pass")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
