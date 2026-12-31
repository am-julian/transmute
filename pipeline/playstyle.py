#!/usr/bin/env python3
"""Playstyles: the words a player types ("goad", "aristocrats", "dragons") -> card matchers.

A playstyle is a small set of plan steps in the same matcher shape as Claude's game plans
(plan.matches): Oracle tags, rules-text phrases, and type limits. Three ways in:

1. The curated catalog below (aliases -> steps), built on the Scryfall Oracle tags we have.
2. Tribal: a creature type ("dragons", "elves") -> creatures of that type + cards that care.
3. Fallback: an exact Oracle-tag slug, else a rules-text phrase that enough cards share.

Usage: python3 pipeline/playstyle.py goad
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, slug, write_whole  # noqa: E402
from taxonomy import THEMES  # noqa: E402

LESSONS = DATA / "lessons"


def _step(label, kind, target, weight=1.0, **match):
    return {"label": label, "kind": kind, "target": target, "weight": weight, "why": "", "match": match}


def _theme_steps(key: str) -> list[dict]:
    t = THEMES[key]
    steps = [_step(f"{t['label']} payoffs", "payoff", 8, 1.2, tags=list(t["tight"]))]
    if t.get("broad"):
        steps.insert(0, _step(f"{t['label']} enablers", "enabler", 12, 1.0, tags=list(t["broad"])))
    elif t.get("broad_type"):
        steps.insert(0, _step(f"{t['broad_type']} cards", "enabler", 15, 1.0, type=t["broad_type"]))
    return steps


# key -> label, aliases, theme (for leftover slots), steps
CATALOG: dict[str, dict] = {
    "goad": {"label": "Goad", "aliases": ["goad", "goading", "forced combat"], "theme": None, "steps": [
        _step("Goad effects", "enabler", 10, 1.3, oracle=["goad"], tags=["force-attacker"]),
        _step("Goad payoffs", "payoff", 5, 1.0, tags=["synergy-goad"], oracle=["attacks one of your opponents", "attacking one of your opponents", "whenever a creature attacks you"]),
        _step("Rewards for attacks you don't make", "payoff", 4, 0.6, oracle=["whenever a player attacks", "attacks another player", "attacks one of your opponents"]),
    ]},
    "reanimator": {"label": "Reanimator", "aliases": ["reanimator", "reanimation", "reanimate", "graveyard", "recursion"],
                   "theme": "reanimation", "steps": _theme_steps("reanimation")},
    "tokens": {"label": "Tokens", "aliases": ["tokens", "go wide", "go-wide", "token"], "theme": "tokens", "steps": _theme_steps("tokens")},
    "counters": {"label": "+1/+1 counters", "aliases": ["+1/+1 counters", "counters", "plus one counters", "proliferate"],
                 "theme": "counters", "steps": _theme_steps("counters")},
    "lifegain": {"label": "Lifegain", "aliases": ["lifegain", "life gain", "lifelink"], "theme": "lifegain", "steps": _theme_steps("lifegain")},
    "aristocrats": {"label": "Aristocrats", "aliases": ["aristocrats", "sacrifice", "sac", "death triggers"], "theme": "sacrifice",
                    "steps": _theme_steps("sacrifice") + [_step("Death triggers", "payoff", 6, 0.8, tags=["death-trigger"])]},
    "landfall": {"label": "Landfall", "aliases": ["landfall", "lands", "lands matter"], "theme": "landfall", "steps": [
        _step("Extra lands onto the battlefield", "enabler", 12, 1.2, tags=["land-ramp", "extra-land", "fetchland"], lands=True),
        _step("Landfall payoffs", "payoff", 10, 1.2, tags=["landfall"]),
    ]},
    "artifacts": {"label": "Artifacts", "aliases": ["artifacts", "artifact"], "theme": "artifacts", "steps": _theme_steps("artifacts")},
    "voltron": {"label": "Voltron", "aliases": ["voltron", "equipment", "auras", "commander damage"], "theme": "equipment", "steps": [
        _step("Equipment", "payoff", 8, 1.0, type="Equipment"),
        _step("Auras that pump", "payoff", 6, 0.8, type="Aura", tags=["synergy-aura"], oracle=["enchanted creature gets +"]),
        _step("Protection and evasion for one big threat", "enabler", 6, 1.0, tags=["gives-protection", "evasion", "gives-trample"]),
        _step("Cheaper equips and auras", "enabler", 5, 1.0, tags=["synergy-equipment", "synergy-aura"]),
    ]},
    "treasure": {"label": "Treasure, Food, and Clues", "aliases": ["treasure", "treasures", "food", "clues"],
                 "theme": "food-treasure-clues", "steps": _theme_steps("food-treasure-clues")},
    "blink": {"label": "Blink", "aliases": ["blink", "flicker", "etb", "enters"], "theme": None, "steps": [
        _step("Blink effects", "enabler", 10, 1.3, tags=["flicker-creature", "flicker-permanent", "flicker-nonland", "flicker-slow"]),
        _step("Creatures with strong enter abilities", "payoff", 14, 1.0, type="Creature", oracle=["when ~ enters"]),
    ]},
    "spellslinger": {"label": "Spellslinger", "aliases": ["spellslinger", "spells", "instants", "storm"], "theme": None, "steps": [
        _step("Cheap instants and sorceries", "enabler", 18, 1.0, types=["Instant", "Sorcery"], max_mv=3),
        _step("Spell payoffs", "payoff", 8, 1.3, tags=["synergy-instant", "synergy-noncreature", "storm-count-matters", "copy-instant", "copy-sorcery"]),
    ]},
    "enchantress": {"label": "Enchantments", "aliases": ["enchantress", "enchantments", "enchantment"], "theme": None, "steps": [
        _step("Enchantments", "enabler", 18, 1.0, type="Enchantment"),
        _step("Enchantment payoffs", "payoff", 7, 1.3, tags=["synergy-enchantment"]),
    ]},
    "wheels": {"label": "Wheels", "aliases": ["wheels", "wheel", "draw matters"], "theme": None, "steps": [
        _step("Wheels", "enabler", 7, 1.2, tags=["wheel-one-sided", "wheel-symmetrical", "miniwheel"]),
        _step("Draw payoffs", "payoff", 7, 1.2, tags=["second-draw-matters", "third-draw-matters", "draw-matters"], oracle=["whenever an opponent draws", "whenever a player draws"]),
    ]},
    "mill": {"label": "Mill (opponents)", "aliases": ["mill", "milling"], "theme": None, "steps": [
        _step("Mill opponents", "enabler", 12, 1.3, tags=["mill-opponent", "mill-each"]),
        _step("Mill payoffs", "payoff", 5, 1.0, tags=["synergy-mill"]),
    ]},
    "extra-combat": {"label": "Extra turns and combats", "aliases": ["extra turns", "extra combat", "extra combats"], "theme": None, "steps": [
        _step("Extra turns and combats", "enabler", 6, 1.3, tags=["extra-turn", "extra-combat-phase"]),
        _step("Attack triggers", "payoff", 10, 1.0, tags=["attack-trigger"]),
    ]},
    "group-hug": {"label": "Group hug", "aliases": ["group hug", "politics", "pillowfort"], "theme": None, "steps": [
        _step("Group hug", "enabler", 10, 1.2, tags=["group-hug", "selective-group-hug"]),
        _step("Pillowfort", "payoff", 5, 1.0, tags=["pillowfort"]),
    ]},
    "theft": {"label": "Theft", "aliases": ["theft", "steal", "stealing", "thief"], "theme": None, "steps": [
        _step("Take their stuff", "enabler", 10, 1.3, tags=["theft-creature", "theft-cast", "theft-permanent", "theft-mass", "theft-artifact"]),
        _step("Theft payoffs", "payoff", 4, 1.0, tags=["synergy-theft"]),
    ]},
    "poison": {"label": "Poison", "aliases": ["poison", "infect", "toxic"], "theme": None, "steps": [
        _step("Poison sources", "enabler", 12, 1.3, tags=["poisonous", "gives-infect", "gains-infect", "gives-toxic", "poison-opponents"], oracle=["infect", "toxic"]),
        _step("Poison payoffs", "payoff", 6, 1.0, tags=["synergy-poison", "synergy-toxic", "repeatable-proliferate"]),
    ]},
    "stompy": {"label": "Big creatures", "aliases": ["stompy", "big creatures", "big stuff", "power matters", "fatties"], "theme": None, "steps": [
        _step("Big creatures", "payoff", 14, 1.2, type="Creature", min_mv=5),
        _step("Power matters", "payoff", 6, 1.0, tags=["power-matters", "power-matters-total", "power-matters-individual"]),
        _step("Ways to cheat or speed them out", "enabler", 8, 1.0, tags=["cost-reducer-creature", "sneak-permanent", "land-ramp"]),
    ]},
    "dice": {"label": "Dice and coins", "aliases": ["dice", "coins", "coin flips", "chaos"], "theme": None, "steps": [
        _step("Dice and coins", "enabler", 8, 1.2, tags=["synergy-dice", "coin-flip", "coin-flips-matter"], oracle=["roll a d", "flip a coin"]),
    ]},
}

# The moment each playstyle is built to have (the deck page leads with it when there's no Claude plan).
FANTASY = {
    "goad": "Make the whole table fight each other while you watch.",
    "reanimator": "Fill your graveyard, then bring back something enormous for cheap.",
    "tokens": "Go from one spell to an army in a single turn.",
    "counters": "Grow a board of creatures nobody can keep up with.",
    "lifegain": "Gain a little life every turn and turn it into a win.",
    "aristocrats": "Sacrifice your own creatures and drain the table with every death.",
    "landfall": "Make every land drop set off a chain of triggers.",
    "artifacts": "Turn a pile of artifacts into an engine that runs itself.",
    "voltron": "Suit up one creature and win with commander damage.",
    "treasure": "Make Treasure, Food and Clues pay for everything.",
    "blink": "Flicker your creatures and get their best abilities twice.",
    "spellslinger": "Chain cheap spells into one huge turn.",
    "enchantress": "Draw a card off every enchantment you cast.",
    "wheels": "Refill every hand and make your opponents pay for drawing.",
    "mill": "Empty every library before anyone can win.",
    "extra-combat": "Attack again, and again, and again.",
    "group-hug": "Help everyone so nobody wants to attack you.",
    "theft": "Win with your opponents' best cards.",
    "poison": "Ten poison counters, from a direction nobody watches.",
    "stompy": "Drop creatures too big for anyone to block.",
    "dice": "Roll the dice and let chaos decide.",
}
for _k, _v in CATALOG.items():
    _v["fantasy"] = FANTASY.get(_k)

_ALIAS = {a: k for k, v in CATALOG.items() for a in [k, *v["aliases"]]}
_subtypes: set[str] | None = None


def _subtype_set(cb) -> set[str]:
    global _subtypes
    if _subtypes is None:
        out = set()
        for c in cb.cards.values():
            if "Creature" in c.type_line and "—" in c.type_line:
                for part in c.type_line.split("//"):
                    if "—" in part:
                        out.update(w.lower() for w in part.split("—", 1)[1].split())
        _subtypes = out
    return _subtypes


def _singular(w: str) -> list[str]:
    out = [w]
    if w.endswith("ves"):
        out.append(w[:-3] + "f")
    if w.endswith("ies"):
        out.append(w[:-3] + "y")
    if w.endswith("es"):
        out.append(w[:-2])
    if w.endswith("s"):
        out.append(w[:-1])
    return out


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower().replace("_", " "))


_LABELS = {_norm(v["label"]): k for k, v in CATALOG.items()}


def resolve(text: str, cb) -> dict | None:
    """Typed words -> {key, label, theme, steps, source}. None if nothing sensible matches."""
    t = _norm(text)
    if not t:
        return None
    key = _ALIAS.get(t) or _ALIAS.get(t.rstrip("s")) or _LABELS.get(t)  # labels too: the suggestion chips send them
    if key:
        spec = CATALOG[key]
        return {"key": key, "label": spec["label"], "theme": spec["theme"], "steps": spec["steps"], "source": "catalog",
                "fantasy": spec.get("fantasy")}
    words = t.replace("typal", "").replace("tribal", "").strip()
    if words and " " not in words:
        for w in _singular(words):
            if w in _subtype_set(cb):
                T = w.capitalize()
                return {"key": f"typal-{w}", "label": f"{T} typal", "theme": None, "source": "typal",
                        "fantasy": f"Fill the board with {T}s that make each other stronger.", "steps": [
                    _step(f"{T}s", "enabler", 20, 1.2, type=T),
                    _step(f"Cards that care about {T}s", "payoff", 8, 1.2, tags=[f"typal-{w}"], oracle=[w + "s you control", f"{w} spells"]),
                ]}
    s = slug(t)
    if s in cb.tag_label or any(s in c.tags for c in _sample(cb)):
        label = cb.tag_label.get(s, s).replace("-", " ").capitalize()
        return {"key": s, "label": label, "theme": None, "source": "tag",
                "steps": [_step(label, "enabler", 10, 1.2, tags=[s])]}
    n = sum(1 for c in cb.cards.values() if t in c.text.lower())
    if n >= 25 and len(t) >= 4:
        return {"key": s, "label": t.capitalize(), "theme": None, "source": "text",
                "steps": [_step(f"Cards that say \"{t}\"", "enabler", 10, 1.2, oracle=[t])]}
    return None


def _sample(cb):
    return (c for c in cb.cards.values() if c.rank and c.rank < 3000)


# Words that find a playstyle in the entry box only: resolve() doesn't take them, so what they'd build is unchanged.
_ALSO = {"aristocrats": ["drain"]}
_ALIAS_MIN = 4  # letters typed before a playstyle's other names count: "dra" shouldn't show Wheels ("draw matters")
_TYPE_MIN = 3
_TYPES = 2


def _starts(q: str, name: str) -> bool:
    """Whether what's typed starts the name, or any word in it."""
    return name.startswith(q) or re.search(rf"(?<![a-z0-9]){re.escape(q)}", name) is not None


def _types(q: str, cb) -> list[dict]:
    """Creature types that start with q, by how many legal commanders have the type. The key is what to look up: the
    words, since resolve() reads "typal-dragon" as a tag and finds a thinner playstyle. part: only the start of it was typed,
    which may as well be the start of a commander's name."""
    word, _, rest = q.partition(" ")
    if len(word) < _TYPE_MIN or not ("tribal".startswith(rest) or "typal".startswith(rest)):
        return []
    n: dict[str, int] = {}
    for c in cb.cards.values():
        if c.can_command:  # a face at a time: the back may be a planeswalker, and "Jace" is no creature type
            for t in {w for side in re.split(r"//| \+ ", c.type_line) if "Creature" in side and "\u2014" in side for w in side.split("\u2014", 1)[1].split()}:
                n[t] = n.get(t, 0) + 1
    hits = [t for t in n if (t.lower().startswith(word) and not rest) or t.lower() in _singular(word)]
    hits.sort(key=lambda t: (-n[t], t))
    return [{"key": f"{t.lower()} tribal", "label": f"{t} tribal", **({} if rest or t.lower() in _singular(word) else {"part": True})}
            for t in hits[:_TYPES]]


def suggest(q: str, limit: int = 4, cb=None) -> list[dict]:
    """Playstyles for the entry box: a name with a word that starts with q, then another name for one ("via" says which:
    "Wheels · draw matters"), then creature types. key is what to send to resolve()."""
    q = _norm(q)
    if len(q) < 2:
        return []
    named, other = [], []
    for k, v in CATALOG.items():
        if _starts(q, v["label"].lower()):
            named.append({"key": k, "label": v["label"]})
        else:
            names = [*v["aliases"], k.replace("-", " "), *_ALSO.get(k, [])]
            via = next((a for a in names if (_starts(q, a) if len(q) >= _ALIAS_MIN else q == a)), None)
            if via:
                other.append({"key": k, "label": v["label"], "via": via})
    named.sort(key=lambda h: (not h["label"].lower().startswith(q), h["label"]))
    other.sort(key=lambda h: (not h["via"].startswith(q), h["label"]))
    types = _types(q, cb) if cb else []
    return [*(named + other)[: limit - len(types)], *types]


def commander_hits(cmd, ps: dict) -> bool:
    """Does the commander itself point at this playstyle? (its text, tags, theme, or creature type)"""
    import plan as plans

    if ps.get("theme") and ps["theme"] in cmd.themes:
        return True
    for st in ps["steps"]:
        m = {k: v for k, v in st["match"].items() if k in ("tags", "oracle")}
        if m and plans.matches(m, cmd):
            return True
    if ps["source"] == "typal":
        T = ps["steps"][0]["match"]["type"]
        return T in cmd.type_line or T.lower() in cmd.text.lower()
    return False


# ---------- playstyle lessons (scoped to one playstyle, every commander) ----------

def lessons(key: str | None) -> list[str]:
    if not key:
        return []
    p = LESSONS / f"{slug(key)}.json"
    return json.loads(p.read_text()).get("lessons", []) if p.exists() else []


def add_lesson(key: str, lesson: str):
    LESSONS.mkdir(parents=True, exist_ok=True)
    cur = lessons(key)
    if lesson and lesson not in cur:
        cur.append(lesson)
        write_whole(LESSONS / f"{slug(key)}.json", json.dumps({"playstyle": key, "lessons": cur}, indent=1, ensure_ascii=False))


def main():
    import cardbase

    cb = cardbase.load()
    print(json.dumps(resolve(" ".join(sys.argv[1:]), cb), indent=1))


if __name__ == "__main__":
    main()
