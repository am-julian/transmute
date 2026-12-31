"""Curated layer on top of Scryfall Oracle Tags: noise filters, themes, sub-roles, and deck roles.

Membership rule: a card belongs to a set when one of its *direct* tags is in the set's
descendant-expanded slugs. Ancestor roll-up is used only for commander similarity, so
exclusions here (sweepers out of spot removal, cantrips out of draw) actually hold.
"""
from __future__ import annotations

COLOR_ORDER = ["W", "U", "B", "R", "G"]
BASIC_FOR = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest"}

# Tags whose own slug is dropped, without poisoning children.
NOISY_SELF = {
    "staple-with-set-s-mechanic",
    "deprecated-mechanics",
    "keyword-counter",
    "tapland",
    "conditional-tapland",
    "weaker-in-singleton-formats",
    "useless-in-singleton-formats",
    "french-vanilla",
    "virtual-french-vanilla",
    "vanilla-aura",
    "vanilla-equipment",
}
# Ancestors that make every descendant cosmetic.
NOISY_CONTAGIOUS = {
    "cycle",
    "draft-signpost",
    "card-names",
    "face-commander",
    "alt-commander",
    "vanity-card",
    "you-make-the-card",
    "flavors-of-vanilla",
}
NOISY_PREFIXES = ("cycle-", "draft-signpost", "face-commander", "alt-commander")

# Themes. "tight" = payoffs (count most), "broad" = enablers. "groups" = Brewlab's
# sub-role breakdown on the archetype detail page; groups may reach outside the theme
# (e.g. sac outlets for graveyard decks).
THEMES: dict[str, dict] = {
    "reanimation": {
        "label": "Reanimation and graveyard",
        "tight": ["reanimate", "cards-in-graveyard-matter", "synergy-mill"],
        "broad": ["recursion", "mill-self"],
        "exclude": ["mill-opponent", "mill-exile"],
        "exclude_basics": True,
        "groups": [
            ("Recursion engines", ["reanimate", "recursion"]),
            ("Self-mill", ["mill-self"]),
            ("Graveyard payoffs", ["cards-in-graveyard-matter", "synergy-mill"]),
            ("Sac outlets", ["sacrifice-outlet"]),
            ("Discard outlets", ["discard-outlet"]),
        ],
    },
    "artifacts": {
        "label": "Artifacts",
        "tight": ["synergy-artifact"],
        "broad": [],
        "broad_type": "Artifact",  # artifacts themselves are the enablers; otags don't tag that
        "exclude": [],
        "exclude_basics": True,
        "groups": [
            ("Artifact payoffs", ["synergy-artifact"]),
            ("Cost reducers", ["cost-reducer-artifact"]),
            ("Artifact makers", ["repeatable-artifact-tokens"]),
            ("Mana rocks", ["mana-rock"]),
        ],
    },
    "landfall": {
        "label": "Landfall",
        "tight": ["landfall"],
        "broad": ["lands-matter"],
        "exclude": [],
        "exclude_basics": False,
        "groups": [
            ("Landfall payoffs", ["landfall"]),
            ("Land ramp", ["land-ramp"]),
            ("Lands matter", ["lands-matter"]),
            ("Fetch lands", ["fetchland"]),
        ],
    },
    "tokens": {
        "label": "Creature tokens",
        "tight": ["synergy-token"],
        "broad": ["repeatable-creature-tokens"],
        "exclude": [],
        "exclude_basics": True,
        "groups": [
            ("Token payoffs", ["synergy-token"]),
            ("Token makers", ["repeatable-creature-tokens"]),
            ("Anthems", ["anthem"]),
        ],
    },
    "counters": {
        "label": "+1/+1 counters",
        "tight": ["pp-counters-matter"],
        "broad": ["gives-pp-counters", "repeatable-proliferate", "synergy-proliferate"],
        "exclude": [],
        "exclude_basics": True,
        "groups": [
            ("Counter payoffs", ["pp-counters-matter"]),
            ("Counter sources", ["gives-pp-counters"]),
        ],
    },
    "lifegain": {
        "label": "Lifegain",
        "tight": ["life-total-matters-self", "synergy-lifelink"],
        "broad": ["lifegain"],
        "exclude": ["gainland"],
        "exclude_basics": True,
        "groups": [
            ("Lifegain payoffs", ["life-total-matters-self", "synergy-lifelink"]),
            ("Lifegain sources", ["lifegain"]),
        ],
    },
    "sacrifice": {
        "label": "Sacrifice",
        "tight": ["sacrifice-matters", "your-sacrifice-matters"],
        "broad": ["sacrifice-outlet"],
        "exclude": [],
        "exclude_basics": True,
        "groups": [
            ("Sacrifice payoffs", ["your-sacrifice-matters", "sacrifice-matters"]),
            ("Death triggers", ["death-trigger"]),
            ("Sac outlets", ["sacrifice-outlet"]),
        ],
    },
    "food-treasure-clues": {
        "label": "Food, Treasure, and Clues",
        "tight": ["synergy-food", "synergy-treasure", "synergy-clue", "synergy-blood"],
        "broad": ["repeatable-food", "eat-food", "repeatable-treasures", "repeatable-clues", "repeatable-blood"],
        "exclude": [],
        "exclude_basics": True,
        "groups": [
            ("Payoffs", ["synergy-food", "synergy-treasure", "synergy-clue", "synergy-blood"]),
            ("Makers", ["repeatable-food", "repeatable-treasures", "repeatable-clues", "repeatable-blood"]),
        ],
    },
    "equipment": {
        "label": "Equipment",
        "tight": ["synergy-equipment"],
        "broad": [],
        "broad_type": "Equipment",
        "exclude": [],
        "exclude_basics": True,
        "groups": [("Equipment payoffs", ["synergy-equipment"])],
    },
}

# Deck roles. Order = priority when a card fills several (a card counts toward one role only).
ROLES: dict[str, dict] = {
    "ramp": {"label": "Ramp", "include": ["ramp", "mana-rock", "mana-dork"], "exclude": ["ritual"], "ban_tags": ["donate-rampant-growth"],
             "rule": "Rocks, dorks, land fetch"},
    "wipe": {"label": "Board wipes", "include": ["sweeper"], "exclude": ["sweeper-graveyard"], "ban_tags": [],
             "rule": "Hits several permanents at once"},
    "removal": {"label": "Targeted removal", "include": ["removal", "counterspell"], "exclude": ["sweeper"], "ban_tags": [],
                "rule": "Spot removal and counters"},
    "draw": {"label": "Card draw", "include": ["draw", "impulsive-draw", "repeatable-card-advantage"],
             "exclude": ["cantrip", "loot", "rummage", "loot-to-library", "rummage-to-library", "loot-to-exile"], "ban_tags": [],
             "rule": "Draws 2+ or repeatedly. Cantrips don't count."},
    "protection": {"label": "Protection", "include": ["protection"], "exclude": [], "ban_tags": [],
                   "rule": "Hexproof, indestructible, phasing"},
}
ROLE_ORDER = ["ramp", "wipe", "removal", "draw", "protection"]

# Default targets from SPEC-next.md (min, max). Lands counts MDFC land backs.
DEFAULT_TARGETS = {
    "land": (37, 39),
    "ramp": (10, 12),
    "draw": (10, 12),
    "removal": (8, 10),
    "wipe": (2, 3),
    "protection": (2, 4),
}
MIN_LANDS_HARD = 36  # validation fails below this

# What a commander consumes -> which cards feed it. First principles: a commander that returns
# creature cards from the graveyard needs creature cards *in* the graveyard (self-mill, discard,
# entomb effects) more than it needs more reanimation spells. Each rule fires when the commander
# has any "when" tag (descendants included); a card feeds it via any "feeds" tag or a type match.
# weight scales against one HELP_AT unit of shared-tag synergy.
NEEDS: list[dict] = [
    {"label": "fills the graveyard", "theme": "reanimation", "weight": 1.0,
     "when": ["reanimate", "recursion", "regrowth-creature", "reanimate-creature", "cards-in-graveyard-matter", "synergy-mill"],
     "feeds": ["mill-self", "surveil", "discard-outlet", "loot", "tutor-to-graveyard", "wheel"]},
    {"label": "a creature worth returning", "theme": "reanimation", "weight": 0.6,
     "when": ["reanimate-creature", "regrowth-creature", "recursion-creature"],
     "type": "Creature", "type_tags": ["triggered-ability"]},
    {"label": "creatures dying", "theme": "sacrifice", "weight": 0.5,
     "when": ["death-trigger"],
     "feeds": ["sacrifice-outlet", "repeatable-creature-tokens"]},
    {"label": "extra land drops", "theme": "landfall", "weight": 1.0,
     "when": ["landfall", "land-count-matters", "lands-matter"],
     "feeds": ["land-ramp", "extra-land", "fetchland"]},
    {"label": "creature lands", "theme": "landfall", "weight": 1.0, "when": ["synergy-creatureland"], "feeds": ["creatureland"]},
    {"label": "tokens", "theme": "tokens", "weight": 1.0, "when": ["synergy-token"], "feeds": ["repeatable-creature-tokens"]},
    {"label": "+1/+1 counters", "theme": "counters", "weight": 1.0,
     "when": ["pp-counters-matter", "gains-pp-counters", "repeatable-proliferate", "synergy-proliferate"],
     "feeds": ["gives-pp-counters", "repeatable-proliferate"]},
    {"label": "extra draws", "weight": 1.0,
     "when": ["second-draw-matters", "third-draw-matters", "draw-matters"],
     "feeds": ["repeatable-draw", "burst-draw", "impulsive-draw"]},
    {"label": "lifegain", "theme": "lifegain", "weight": 1.0, "when": ["life-total-matters-self", "synergy-lifelink"], "feeds": ["lifegain"]},
    {"label": "sacrifice fodder", "theme": "sacrifice", "weight": 1.0,
     "when": ["your-sacrifice-matters", "sacrifice-matters"],
     "feeds": ["sacrifice-outlet", "repeatable-creature-tokens"]},
    {"label": "artifacts", "theme": "artifacts", "weight": 0.8,
     "when": ["synergy-artifact", "synergy-artifact-creature"],
     "type": "Artifact", "feeds": ["repeatable-artifact-tokens"]},
    {"label": "Equipment", "theme": "equipment", "weight": 1.0, "when": ["synergy-equipment"], "type": "Equipment"},
    {"label": "noncreature spells", "weight": 0.6,
     "when": ["synergy-noncreature", "cast-trigger-you"],
     "type_not": "Creature", "nonland": True},
    {"label": "Treasure, Food, and Clues", "theme": "food-treasure-clues", "weight": 1.0,
     "when": ["synergy-treasure", "synergy-food", "synergy-clue"],
     "feeds": ["repeatable-treasures", "repeatable-food", "repeatable-clues"]},
]
