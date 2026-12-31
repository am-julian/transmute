"""Cards that cannot do their job in this deck, whatever their popularity says.

Round 1 of the human eval (data/evals/) found the same mistakes in deck after deck:
  - fetchlands that find no land type in the deck's colors (Polluted Delta in mono-red),
  - cost reducers for a color the deck doesn't play (Jet Medallion in mono-red),
  - payoffs for a creature type the deck doesn't run (Dragon Tempest in Magar, Magda without Dwarves),
  - generic filler that shows up everywhere because it is popular (Mystic Forge, Rogue's Passage).

`dead(card, colors)` is folded into common.fits, so every pool, candidate list and "best that exists"
ideal leaves these out. `bans(cb, cmd, plan, prefs)` is per commander (creature types and filler) and is
folded into never-include by shells.build_with. A card you added yourself or that the plan names is kept.
"""
from __future__ import annotations

import functools
import re

LAND_TYPES = {"plains": "W", "island": "U", "swamp": "B", "mountain": "R", "forest": "G"}
COLOR_WORDS = {"white": "W", "blue": "U", "black": "B", "red": "R", "green": "G"}

# Popular, generic, and wrong in nearly every deck they were put in. A plan can still ask for one by
# name (fantasy_cards), and you can add one yourself.
FILLER = {
    "mystic forge", "rogue's passage", "helm of the host", "herald's horn", "walking ballista",
    "reclamation sage", "meteor golem", "maskwood nexus", "forsaken monument", "seize the spotlight",
}

_FETCH = re.compile(r"search your library for (?:an? |up to \w+ )?(?:basic )?"
                    r"((?:plains|island|swamp|mountain|forest)(?:(?:,| or|, or) (?:plains|island|swamp|mountain|forest))*)"
                    r"(?: card)", re.I)
_REDUCER = re.compile(r"\b(white|blue|black|red|green) (?:creature |instant |sorcery |permanent )?spells? you cast cost", re.I)
_COLOR_TRIGGER = re.compile(r"whenever you cast an? (white|blue|black|red|green) spell", re.I)


def dead(card, colors: str) -> str | None:
    """Why a card in these colors can't work, or None. Colors: the commander's identity, WUBRG."""
    text = card.text or ""
    if card.is_land:
        m = _FETCH.search(text)
        if m and "basic land" not in text.lower():
            found = {LAND_TYPES[t] for t in re.findall(r"plains|island|swamp|mountain|forest", m.group(1).lower())}
            if not found & set(colors):
                return "fetches no land type in your colors"
        return None
    for rx in (_REDUCER, _COLOR_TRIGGER):
        hits = {COLOR_WORDS[w.lower()] for w in rx.findall(text)}
        if hits and not hits & set(colors):
            return "cares about a color you don't play"
    return None


# ---- creature types ----

_IRREGULAR = {"Dwarf": "Dwarves", "Elf": "Elves", "Wolf": "Wolves", "Werewolf": "Werewolves",
              "Mouse": "Mice", "Ox": "Oxen", "Fish": "Fish", "Sheep": "Sheep", "Octopus": "Octopuses"}
_SKIP = {"Human", "Wall", "Construct", "Spirit", "Soldier", "Warrior", "Wizard", "Shapeshifter", "Horror",
         "Beast", "Elemental", "Cleric", "Rogue", "Knight", "Scout", "Shaman", "Druid", "Advisor", "Noble",
         "Citizen", "Assassin", "Artificer", "Monk", "Pilot", "Mutant", "Peasant", "Detective", "Mercenary",
         "Rebel", "Ally", "Archer", "Berserker", "Warlock", "Bard", "Ranger", "Coward", "Child", "Performer",
         "Plains", "Island", "Swamp", "Mountain", "Forest", "Time", "Doctor"}
_TYPES: set[str] = set()
_WORD = re.compile(r"\w+")
_BY_WORD: dict[str, list[str]] = {}  # first word of a type or its plural -> types


def _plural(t: str) -> str:
    return _IRREGULAR.get(t) or (t + "es" if t.endswith(("s", "x", "ch", "sh")) else t + "s")


def types(cb) -> set[str]:
    """Creature types in the card pool a card can be about. Class-like types (Wizard, Warrior...) are skipped: too many cards mention them in passing."""
    if not _TYPES:
        for c in cb.cards.values():
            front = c.type_line.split("//")[0]
            if "Creature" in front and "—" in front:
                for t in front.split("—", 1)[1].split():
                    if t[:1].isupper() and t not in _SKIP:
                        _TYPES.add(t)
        for t in sorted(_TYPES):
            for w in {_WORD.match(t)[0], _WORD.match(_plural(t))[0]}:
                _BY_WORD.setdefault(w, []).append(t)
    return _TYPES


@functools.lru_cache(maxsize=None)
def _cares(t: str) -> re.Pattern:
    """A card that cares about this creature type."""
    pl = _plural(t)
    w = f"(?:{re.escape(t)}|{re.escape(pl)})"
    return re.compile(
        rf"\b{w} you control\b|\b{re.escape(t)} (?:spells?|cards?|creatures?|permanents?)\b|\bother {re.escape(pl)}\b"
        rf"|\banother {re.escape(t)}\b(?! token)|\bwhenever an? {re.escape(t)}\b(?! token)"
        rf"|\bcontrol an? {re.escape(t)}\b|\bnumber of {re.escape(pl)}\b|\bfor each {re.escape(t)}\b")


def tribes(cb, cmd, plan: dict | None, own_types: bool = True) -> set[str]:
    """Creature types this deck is about: the commander's own types (unless own_types=False), types its
    text cares about, and types the plan's step text names."""
    pats = types(cb)
    out = set()
    tl = cmd.type_line.split("//")[0]
    if own_types and "—" in tl:
        out |= {t for t in tl.split("—", 1)[1].split() if t in pats}
    words = " ".join([cmd.text or ""] + [" ".join([s.get("label", ""), s.get("why", ""), s.get("need", ""),
                                                     " ".join((s.get("match") or {}).get("oracle") or [])])
                                         for s in (plan or {}).get("steps") or []])
    low = words.lower()
    for t in pats:
        if (t.lower() in low or _plural(t).lower() in low) and re.search(rf"\b(?:{re.escape(t)}|{re.escape(_plural(t))})\b", words, re.I):
            out.add(t)
    return out


def off_tribe(card, cb, deck_tribes: set[str]) -> str | None:
    """The creature type a card pays off that this deck doesn't run, or None."""
    text = re.sub(r"\bnon-?\w+", "", card.text or "")  # "non-Angel creature" is not about Angels
    text = re.sub(r"\bbecomes? an? [^.]*?creature", "", text)  # a manland turning into a Faerie isn't a Faerie payoff
    if not text or "changeling" in text.lower():
        return None
    types(cb)
    # Only the types the text names: trying all 300 patterns on 8,500 cards took 8 of a build's 10 seconds.
    for t in sorted({t for w in set(_WORD.findall(text)) for t in _BY_WORD.get(w, ())}):
        if t in deck_tribes or not _cares(t).search(text):
            continue
        # A card that makes its own tokens of that type supports itself (Scute Swarm, Into the Flood Maw).
        if re.search(rf"\b{re.escape(t)}(?: \w+)? tokens?\b|\b{re.escape(_plural(t))}(?: \w+)? tokens\b", text):
            continue
        return t
    return None


def bans(cb, cmd, plan: dict | None, prefs: dict) -> dict[str, str]:
    """name -> reason, for cards that won't do their job for this commander."""
    keep = {n.lower() for n in prefs.get("always", [])}
    for n in (plan or {}).get("fantasy_cards") or []:
        keep.add((n["name"] if isinstance(n, dict) else n).lower())
    for n in prefs.get("commander_adds", {}).get(cmd.name, []):
        keep.add(n.lower())
    deck_tribes = tribes(cb, cmd, plan)
    tribal_deck = bool(tribes(cb, cmd, plan, own_types=False))  # Magar is a Minotaur, not a Minotaur deck
    out: dict[str, str] = {}
    for c in cb.cards.values():
        low = c.name.lower()
        if low in keep or c.basic or c.oid == cmd.oid:
            continue
        if not (c.owned or (c.rank and c.rank < 15000)):
            continue
        if low in FILLER:
            out[c.name] = "generic filler"
            continue
        if not tribal_deck and "choose a creature type" in (c.text or "").lower():
            out[c.name] = "pays off a creature type, and this deck has none"
            continue
        if set(c.ci) <= set(cmd.ci):  # lands too: Haven of the Spirit Dragon's mana only casts Dragons
            t = off_tribe(c, cb, deck_tribes)
            if t:
                out[c.name] = f"pays off {_plural(t)}, which this deck doesn't run"
    return out


def self_fetch(card) -> bool:
    """A land that sacrifices itself to put another land onto the battlefield (Evolving Wilds, Wooded Foothills)."""
    text = (card.text or "").lower()
    return card.is_land and "sacrifice" in text and "search your library for" in text and "land" in text


def land_bonus(card, colors: str, landfall: bool = False) -> float:
    """Extra value for a nonbasic land in a 2+ color deck: lands that tap for your colors (shocks, surveil
    lands) beat fetchlands, which only find what is in the deck. Eval round 1: "place more premium on
    elite dual lands ... and way less on fetch lands".
    Landfall decks are the exception (eval round 3, Omnath): a fetch is two land drops and a land in the
    graveyard, so even Evolving Wilds beats a dual there."""
    if not card.is_land:
        return 0.0
    if landfall and self_fetch(card):
        return 2.0
    if len(colors) < 2:
        return 0.0
    text = (card.text or "").lower()
    if "spend this mana only" in text:
        return 0.0  # Plaza of Heroes, Haven of the Spirit Dragon: any color, but only for some spells
    if "any color" in text or "any one color" in text:
        return 1.4  # Command Tower, Exotic Orchard: every color, ahead of any dual
    made = {col for col in colors if "{" + col.lower() + "}" in text}
    made |= {LAND_TYPES[t] for t in LAND_TYPES if t in card.type_line.lower() and LAND_TYPES[t] in colors}
    m = _FETCH.search(card.text or "")
    fetched = set()
    if m:
        fetched = {LAND_TYPES[t] for t in re.findall(r"plains|island|swamp|mountain|forest", m.group(1).lower())} & set(colors)
    return 0.6 * len(made) + 0.2 * len(fetched - made)
