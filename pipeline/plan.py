#!/usr/bin/env python3
"""Commander game plans.

Claude reads a commander once and writes a short structured plan: how the deck wins, the
engine steps it needs, and what to avoid. Each step says which cards serve it, in the same
Oracle-tag vocabulary the builder uses (plus rules-text phrases, card type, and mana-value
limits), and how many the deck wants. The builder then fills those steps the way it fills
role targets, and scores how well a deck covers its plan.

Plans are cached in data/plans/<commander>.json. Your notes on cards become "lessons";
re-planning feeds them back to Claude. Without a plan, the builder falls back to the
hand-written NEEDS table in taxonomy.py.

Usage:
  python3 pipeline/plan.py "Julian Bashir, Frontier Doctor"            # show (draft if missing)
  python3 pipeline/plan.py "Julian Bashir, Frontier Doctor" --redraft  # ask Claude again
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import textwrap
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
from common import DATA, OWNER, append_row, fits, slug, write_whole  # noqa: E402
from taxonomy import THEMES  # noqa: E402

PLANS = DATA / "plans"
# Deck-role roots: as step tags they match every descendant (any mana dork is "ramp"), which is how
# Lotus Cobra ended up under Omnath's "land ramp". Steps must name the specific effect instead.
TOO_BROAD = {"ramp", "mana-dork", "mana-rock", "mana-producer", "draw", "card-advantage", "removal",
             "sweeper", "protection", "tutor", "recursion", "synergy"}
# "-self" tags describe a card acting on itself (Basalt Monolith untaps itself). A step serves the commander or the
# deck, so these never belong in one: Irulan's untap step pulled in Monolith instead of Dramatic Reversal.
SELF_ONLY = {"untaps-self", "protects-self", "gives-self-hexproof", "self-indestructible", "self-blink", "pumps-self"}
TOO_BROAD |= SELF_ONLY
MODEL = "sonnet"
VOCAB_MIN = 12  # a tag must appear on this many playable cards in the colors to be offered


# ---------- matching ----------

_SELF = re.compile(r"\bthis (creature|artifact|enchantment|permanent|card|spell|land|planeswalker)\b")
_text_cache: dict[str, str] = {}


def _norm_text(c) -> str:
    """Lowercase rules text with the card's own name (and "this creature" etc.) replaced by "~"."""
    t = _text_cache.get(c.oid)
    if t is None:
        # The mana cost comes first so a step can ask for X spells ("{x}{r}"): X lives in the cost, not the text.
        t = (c.mana_cost or "").lower() + "\n" + c.text.lower()
        for n in sorted({c.name.lower(), *[f.strip().lower() for f in c.name.split("//")]}, key=len, reverse=True):
            if n:
                t = t.replace(n, "~")
                first = n.split(",")[0]
                if len(first) > 3:
                    t = t.replace(first, "~")
        t = _SELF.sub("~", t)
        _text_cache[c.oid] = t
    return t


def _norm_phrase(p: str) -> str:
    return _SELF.sub("~", p.lower())


# A "gives-<keyword>" tag says what an effect grants, not who gets it: earthbend's reminder text gives haste to a
# land, so all of Toph's earthbenders were tagged gives-haste and filled Ghalta's "haste for the same-turn swing"
# step (Dec 21). A card that joins a step only by such a tag must grant the keyword to a creature in its own text.
GRANT_WORDS = {"haste": "haste", "flying": "flying", "trample": "trample", "first-strike": "first strike",
               "double-strike": "double strike", "vigilance": "vigilance", "indestructible": "indestructible",
               "lifelink": "lifelink", "deathtouch": "deathtouch", "hexproof": "hexproof", "menace": "menace",
               "reach": "reach", "ward": "ward", "shroud": "shroud", "protection": "protection",
               "unblockable": "can't be blocked"}
_REMINDER = re.compile(r"\([^)]*\)")
_LAND_ABILITY = re.compile(r"\b(lands?|enchanted land)( you control)? (have|has|gains?) \"[^\"]*\"")
_KEYWORD_LINE = re.compile(r"^[a-z ,'\-]+$")  # "flying, haste": the card's own keywords
_SELF_GRANT = re.compile(r"^(when|whenever|as long as|at the beginning)?[^~]*~ (gains|has|gets|can't be)")
_LAND_GRANT = re.compile(r"\blands? (you control )?(have|has|gain)|\bland\b.*\bbecomes\b")


def grants(c, word: str) -> bool:
    """Does c's own text (reminder text aside) give `word` to something other than itself or a land?"""
    text = _REMINDER.sub("", _norm_text(c))
    for line in text.split("\n"):
        line = line.strip()
        if word not in line or _KEYWORD_LINE.match(line) and "can't" not in line:
            continue
        for sent in re.split(r"(?<=\.) ", line):
            to_creature = re.search(r"\b(creatures|they|other|each creature|(target|enchanted|equipped) creature)\b", sent)
            if word not in sent or _LAND_GRANT.search(sent) and not to_creature:
                continue
            if _SELF_GRANT.search(sent) and not to_creature:
                continue
            return True
    return False


# The same for pumps: "overrun" or "power-doubler" says a card pumps, not who. Tifa Lockhart doubles only her own
# power and Sandstorm Salvager pumps only tokens, yet both filled Ghalta's "overrun with a 12/12 trampler" (Dec 22).
PUMP_TAGS = {"overrun", "power-doubler", "power-boost-to-all", "anthem", "gives-p1-p1-counters-to-all"}
_PUMP = re.compile(r"\bgets? [+-]?[x\d]+/|base power and toughness|\+1/\+1 counter|\bdouble [^.]*power|power is doubled")
_TOKENS_ONLY = re.compile(r"\b(creature )?tokens?( you control)?\b")
_OTHERS = re.compile(r"\b(creatures|you control|all \w+s|each creature|target creature|(equipped|enchanted|another|other|that|attacking|blocking) creature|they|each other)\b")


_KNOWN_TYPES: dict[str, str] = {}  # plural or singular word -> creature type (filled by narrow())
_IRREGULAR = {"elf": "elves", "dwarf": "dwarves", "wolf": "wolves", "werewolf": "werewolves", "fungus": "fungi",
              "pegasus": "pegasi", "mouse": "mice", "ox": "oxen", "octopus": "octopi", "leech": "leeches"}


def _learn_types(cb):
    if _KNOWN_TYPES:
        return
    for c in cb.cards.values():
        if "Creature" in c.type_line and "—" in c.type_line:
            for t in c.type_line.split("—", 1)[1].lower().split():
                if len(t) > 2:
                    for form in (t, t + "s", t + "es", _IRREGULAR.get(t, t)):
                        _KNOWN_TYPES.setdefault(form, t)
    for w in ("creature", "creatures", "token", "tokens", "legendary", "other", "all", "each", "attacking", "land", "lands",
              "artifact", "artifacts", "enchantment", "enchantments", "elder", "time"):
        _KNOWN_TYPES.pop(w, None)


def tribes_for(cb, cmd_name: str, plan: dict) -> list[str]:
    """Creature types this deck has reason to own: the commander's, and any the plan names."""
    _learn_types(cb)
    cmd = cb.find(cmd_name) if cmd_name else None
    words = (cmd.type_line.lower().split() if cmd else []) + re.findall(r"[a-z]+", json.dumps(
        [plan.get("summary", ""), *[(s.get("label", ""), s.get("need", ""), s.get("why", "")) for s in plan.get("steps", [])]]).lower())
    return sorted({_KNOWN_TYPES[w] for w in words if w in _KNOWN_TYPES})


def pumps_others(c, tokens_ok: bool = False, tribes: list[str] | None = None) -> bool:
    """Does c's own text pump something other than itself or tokens alone? (A tribal pump counts: the commander
    may share the type.)"""
    text = _REMINDER.sub("", _norm_text(c))
    for line in text.split("\n"):
        for sent in re.split(r"(?<=\.) ", line):
            if not _PUMP.search(sent):
                continue
            rest = re.sub(r"\b(a |each )?lands? you control\b", "", _TOKENS_ONLY.sub("", sent))
            if _TOKENS_ONLY.search(sent) and not re.search(r"\bcreatures?\b", rest):
                if tokens_ok:
                    return True
                continue  # tokens only
            if not _OTHERS.search(rest):
                continue  # itself only: "double ~'s power", "~ gets +2/+0"
            if tribes is not None and not re.search(r"\bcreatures? you control\b|\b(target|each|all|other) creatures?\b", rest):
                named = {_KNOWN_TYPES[w] for w in re.findall(r"[a-z]+", rest) if w in _KNOWN_TYPES}
                if named and not named & set(tribes):
                    continue  # a tribal pump for a type this deck doesn't have (Baru's Wurms in Ghalta)
            return True
    return False


def _grant_only(hit_tags: set[str], c, tokens_ok: bool = True, tribes: list[str] | None = None) -> bool:
    """True when every tag that matched says what a card gives (a keyword, a pump) and its text doesn't give it
    to a creature that could be ours: only to itself, to a land, or to tokens."""
    if not hit_tags:
        return False
    for t in hit_tags:
        if t in PUMP_TAGS:
            if pumps_others(c, tokens_ok, tribes):
                return False
        elif (w := GRANT_WORDS.get(t[len("gives-"):] if t.startswith("gives-") else "")):
            if grants(c, w):
                return False
        else:
            return False  # some other tag matched: the card is in on its own merits
    return True


def matches(m: dict, c) -> bool:
    """Does card c satisfy a step's matcher? (tags OR rules-text phrases) AND type/mana-value limits."""
    if m.get("cards") and c.name.lower() in m["cards"]:
        return True  # named outright (a combo piece in a pasted deck's plan): no other test applies
    tags, phrases = m.get("tags") or [], m.get("oracle") or []
    if c.is_land and not m.get("lands"):
        # Lands are cards (Dec 21): Talon Gates of Madara protects, Gaea's Cradle ramps. A land joins a step
        # by its tags, what it does; rules-text phrases would let every fetchland in as "search your library".
        if not tags or not (set(tags) & c.tags) or (m.get("type") and m["type"] != "Land") or m.get("types"):
            return False
        phrases = []
    if not (tags or phrases) and m.get("cards") and not any(m.get(k) is not None and m.get(k) != [] for k in LIMITS):
        return False  # a names-only step takes nothing else
    if tags or phrases:
        hit_tags = c.rolled & set(tags)  # rolled includes ancestors, so a parent tag matches its children
        hit = bool(hit_tags) and not _grant_only(hit_tags, c, m.get("tokens_ok", True), m.get("tribes"))
        if not hit and phrases:
            low = _LAND_ABILITY.sub("", _norm_text(c))  # Joiner Adept's "{t}: add" is its lands' ability, not its own
            hit = any(_norm_phrase(p) in low for p in phrases)
        if not hit:
            return False
    if m.get("type") and m["type"] not in c.type_line:
        return False
    if m.get("types") and not any(t in c.type_line for t in m["types"]):
        return False
    if m.get("type_not") and m["type_not"] in c.type_line:
        return False
    if m.get("max_mv") is not None and c.cmc > m["max_mv"]:
        return False
    if m.get("min_mv") is not None and c.cmc < m["min_mv"]:
        return False
    if m.get("min_power") is not None and (c.power is None or c.power < m["min_power"]):
        return False
    if m.get("min_ratio") is not None and (c.power is None or c.power < m["min_ratio"] * max(c.cmc, 1)):
        return False  # big for its cost: power per mana value (a 3-mana 4/4 is 1.33, a 4-mana 4/4 is 1.0, a 2-mana 7/7 is 3.5)
    # The numbers printed on the card, read from Scryfall: the builder never guesses them.
    if m.get("max_power") is not None and (c.power is None or c.power > m["max_power"]):
        return False
    if m.get("min_toughness") is not None and (c.toughness is None or c.toughness < m["min_toughness"]):
        return False
    if m.get("max_toughness") is not None and (c.toughness is None or c.toughness > m["max_toughness"]):
        return False
    if m.get("keywords") and not set(m["keywords"]) & set(c.keywords):
        return False  # printed keywords only: "gains flying until end of turn" is not a flier
    if m.get("min_amount") is not None and amount(c) < m["min_amount"]:
        return False  # Sygg needs 3 life lost in a turn: Blood Artist's 1 point never gets there (Dec 21)
    return True


_WORDNUM = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten".split())}
_AMOUNT = re.compile(r"\b(?:loses?|deals?) (\w+) (?:life|damage)\b")
_VARIABLE = re.compile(r"\b(?:loses?|deals?) (?:x )?(?:life|damage) equal to|\b(?:loses?|deals?) x (?:life|damage)\b")


def amount(c) -> float:
    """The most life loss or damage one effect of the card deals: "each opponent loses 3 life" is 3, Gray Merchant's
    "loses life equal to" and an X spell have no cap. 0 when the card names no amount."""
    low = _norm_text(c)
    if _VARIABLE.search(low):
        return float("inf")
    best = 0
    for w in _AMOUNT.findall(low):
        n = int(w) if w.isdigit() else _WORDNUM.get(w)
        if n is not None:
            best = max(best, n)
    return best


# Every limit a matcher can carry besides tags, phrases and names.
NUM_LIMITS = ("max_mv", "min_mv", "min_power", "max_power", "min_ratio", "min_toughness", "max_toughness", "min_amount")
LIMITS = ("type", "types", "type_not", "keywords", *NUM_LIMITS)


# A tag on more than this share of the playable cards in the commander's colors is too broad to put a
# card into a step on its own (opponent-loses-life is on 5% of Esper cards: Torment of Hailfire is not a
# "draw punisher"). Payoffs are what the deck is for, so they get the stricter bar.
BROAD_SHARE = {"payoff": 0.03, "enabler": 0.08}


def narrow(cb, ci: str, plan: dict | None) -> dict | None:
    """A copy of the plan with each step's too-broad tags dropped (rules-text phrases still match).
    A step that would be left with nothing to match keeps its narrowest tag."""
    import copy

    from common import fits

    if not plan:
        return plan
    playable = [c for c in cb.cards.values() if c.rank and c.rank < 15000 and fits(c, ci) and not c.is_land]
    total = len(playable) or 1
    count: dict[str, int] = {}

    def share(t):
        if t not in count:
            count[t] = sum(1 for c in playable if t in c.rolled)
        return count[t] / total

    out = copy.deepcopy(plan)
    for s in out.get("steps", []):
        m = s["match"]
        tags = m.get("tags") or []
        bar = BROAD_SHARE[kind_of(s)]
        keep = [t for t in tags if share(t) <= bar]
        if not keep and tags and not m.get("oracle") and not m.get("type"):
            keep = [min(tags, key=share)]
        m["tags"] = keep
        if tags != keep:
            s["dropped_tags"] = [t for t in tags if t not in keep]
    # A pump for tokens alone is worth a slot only in a plan that makes tokens (Baylen, not Ghalta).
    makes_tokens = any("token" in (st.get("label", "") + " " + st.get("need", "")).lower()
                       or any("token" in t for t in st["match"].get("tags") or []) for st in out.get("steps", []))
    # A tribal pump only for a creature type the commander or the plan has (Regal Imperiosaur for Ghalta, not Baru).
    tribes = tribes_for(cb, out.get("commander", ""), out)
    for st in out.get("steps", []):
        st["match"]["tokens_ok"] = makes_tokens
        st["match"]["tribes"] = tribes
    return out


def feeder(cb, cmd, plan: dict | None = None, full: set | None = None):
    """c -> (weight, label): how much a card serves the commander. Uses the plan if there is one.

    full: labels of steps that already have enough cards; they stop pulling more in (read at call time).
    """
    full = full if full is not None else set()
    plan = plan if plan is not None else load(cmd.name)
    if not plan:
        rules = cb.active_needs(cmd)
        return lambda c: cb.feed(rules, c)

    def f(c):
        total, best, best_w = 0.0, None, 0.0
        for s in plan["steps"]:
            if s["label"] not in full and matches(s["match"], c):
                total += s["weight"]
                if s["weight"] > best_w:
                    best, best_w = s["label"], s["weight"]
        for a in plan.get("avoid", []):
            if matches(a["match"], c):
                total -= a.get("penalty", 1.0)
        return total, best

    return f


def coverage(cb, plan: dict, cards: list[dict]) -> dict:
    """Per step: how many deck cards serve it vs. the target, and their average mana value."""
    steps, score = [], 0.0
    deck = [cb.cards[d["oid"]] for d in cards if d["oid"] in cb.cards and not d.get("qty")]
    wsum = sum(s["weight"] for s in plan["steps"]) or 1
    for s in plan["steps"]:
        hits = [c for c in deck if matches(s["match"], c)]
        mv = [c.cmc for c in hits if not c.is_land]
        frac = min(1.0, len(hits) / max(1, s["target"]))
        score += s["weight"] * frac
        steps.append({"label": s["label"], "kind": kind_of(s), "why": s.get("why", ""), "need": s.get("need", ""),
                      "win": s.get("win", ""), "example": s.get("example"),
                      "have": len(hits), "target": s["target"],
                      "avg_mv": round(sum(mv) / len(mv), 1) if mv else None, "cards": sorted(c.name for c in hits)})
    avoid = [{"label": a["label"], "cards": sorted(c.name for c in deck if matches(a["match"], c))}
             for a in plan.get("avoid", [])]
    names = [d["name"] for d in cards] + [plan.get("commander") or ""]
    words = lambda text: only_cards_in(text, names, lambda n: is_card(cb, n))
    return {"summary": words(plan["summary"]), "line": words(one_line(plan)), "fantasy": words(fantasy_of(plan)),
            "fantasy_cards": plan.get("fantasy_cards", []), "playstyle_label": plan.get("playstyle_label"),
            "source": plan.get("source", "claude"), "theme": plan.get("theme"), "steps": steps,
            "avoid": [a for a in avoid if a["cards"]], "score": round(100 * score / wsum),
            "lessons": plan.get("lessons", []), "drafted": plan.get("drafted"),
            **({"combos": [{**cmb, "missing": [n for n in cmb["cards"] if n not in {c.name for c in deck} and n != plan.get("commander")]}
                           for cmb in plan["combos"]]} if plan.get("combos") else {})}


_PAYOFF = re.compile(r"payoff|finisher|win|reach|damage|drain", re.I)


def fantasy_of(plan: dict) -> str:
    """The moment the deck is built to have. Older plans lack it: fall back to the one-line plan."""
    return (plan.get("fantasy") or "").strip() or one_line(plan)


def kind_of(step: dict) -> str:
    """'payoff' (the cards you play the deck for) or 'enabler' (what gets you there). Older plans lack it."""
    k = step.get("kind")
    if k in ("enabler", "payoff"):
        return k
    return "payoff" if _PAYOFF.search(step.get("label", "")) else "enabler"


def card_steps(plan: dict, c) -> list[int]:
    """Indices of the plan steps a card serves."""
    return [i for i, s in enumerate(plan["steps"]) if matches(s["match"], c)]


# ---------- storage ----------

def _ps_key(ps) -> str | None:
    if not ps:
        return None
    return ps["key"] if isinstance(ps, dict) else str(ps)


def path_for(name: str, ps=None) -> Path:
    """One plan per commander, plus one per commander + playstyle ("The Ur-Dragon as goad")."""
    k = _ps_key(ps)
    return PLANS / (f"{slug(name)}--{slug(k)}.json" if k else f"{slug(name)}.json")


def load(name: str, ps=None) -> dict | None:
    p = path_for(name, ps)
    if not p.exists():
        return None
    return _clean(json.loads(p.read_text()))


def _clean(plan: dict) -> dict:
    for st in plan.get("steps", []) + plan.get("avoid", []):
        st["match"]["tags"] = [t for t in st["match"].get("tags", []) if t not in TOO_BROAD]
    return plan


def _labels(plan: dict | None) -> list[str]:
    return [s["label"] for s in (plan or {}).get("steps") or []]


def archive(path: Path, plan: dict):
    """Keep a plan that a new one replaces: decks built from it are still judged by it (built_with)."""
    old = PLANS / "old"
    old.mkdir(parents=True, exist_ok=True)
    text = json.dumps(plan, indent=1, ensure_ascii=False)
    key = hashlib.sha1("|".join(_labels(plan)).encode()).hexdigest()[:8]
    write_whole(old / f"{path.stem}--{key}.json", text)


def save(name: str, plan: dict, ps=None):
    PLANS.mkdir(parents=True, exist_ok=True)
    path = path_for(name, ps)
    if path.exists():
        was = json.loads(path.read_text())
        if _labels(was) and _labels(was) != _labels(plan):
            archive(path, was)
    write_whole(path, json.dumps(plan, indent=1, ensure_ascii=False))


def built_with(name: str, deck: dict, ps=None) -> dict | None:
    """The plan a saved deck was built from: the commander's plan on file, or the older one whose steps the deck shows.
    None when neither is the deck's plan."""
    want = _labels(deck.get("plan"))
    now = load(name, ps)
    if not want or _labels(now) == want:
        return now
    for p in sorted((PLANS / "old").glob(f"{path_for(name, ps).stem}--*.json")):
        old = json.loads(p.read_text())
        if _labels(old) == want:
            return _clean(old)
    return None


def add_lesson(name: str, lesson: str, ps=None):
    plan = load(name, ps)
    if plan and lesson and lesson not in plan.setdefault("lessons", []):
        plan["lessons"].append(lesson)
        save(name, plan, ps)


# An aside that names cards: " like Blood Artist and Zulaport Cutthroat", "such as A, B or C", "like Gonti, Lord of Luxury".
_NAME = r"[A-Z][\w'\u2019\-]*(?:(?:,? (?:of|the|to|in|from|for|with|at|on|a))* [A-Z][\w'\u2019\-]*)*"
_ASIDE = re.compile(rf",? (?:like|such as) ({_NAME}(?:(?:, {_NAME})*,? (?:and|or) {_NAME}|, {_NAME})?)")
# "Looks like Gonti", "just like Gonti": a comparison, not an aside.
_COMPARES = set("look looks feel feels play plays act acts work works seem seems sound sounds is are be just much more".split())


def is_card(cb, name: str) -> bool:
    """Is this a card's name, or a legend's short one ("Gonti" for "Gonti, Lord of Luxury")? Not a keyword ("Storm")."""
    key = name.lower().replace("\u2019", "'")
    return key in cb.by_name or (any(n.startswith(key + ",") for n in cb.by_name)
                                 and not any(key == k.lower() for c in cb.cards.values() for k in c.keywords))


def only_cards_in(text: str, names, known) -> str:
    """The plan's words for one deck. A plan is written before the deck is, so an aside can name a card this build
    doesn't have ("thieves like Gonti"): that name goes, and the aside with it when none is left. Anything that isn't
    surely a list of cards stays as written. known(name): is it a card? Asked only about names the deck doesn't have."""
    have = {f.strip().lower().replace("\u2019", "'") for n in names for whole in re.split(r" // | \+ ", n) for f in (whole, whole.split(",")[0])}
    here = lambda n: n.lower().replace("\u2019", "'") in have

    def fix(m: re.Match) -> str:
        before = re.search(r"(\w+)$", text[: m.start()])
        if not before or before[1].lower() in _COMPARES or here(m[1]):
            return m[0]
        listed = re.split(r",? (?:and|or) |, ", m[1])
        if len(listed) == 1 or not re.search(r" (?:and|or) ", m[1]):
            if len(listed) > 1 and known(m[1]):  # one name with a comma in it
                return ""
            # "With thieves like Gonti, Blood Artist drains": the second name starts the next clause.
            return m[0] if here(listed[0]) or not known(listed[0]) else m[1][len(listed[0]):]
        if re.match(r" [a-z]+s\b", text[m.end():]):
            return m[0]  # "bombs like Gonti and Blood Artist drains them": the last name may be the next clause's
        keep = [n for n in listed if here(n)]
        if len(keep) == len(listed) or not all(here(n) or known(n) for n in listed):
            return m[0]
        joint = " or " if " or " in m[1] else " and "
        return m[0][: m.start(1) - m.start()] + (", ".join(keep[:-1]) + joint if keep[1:] else "") + keep[-1] if keep else ""

    return _ASIDE.sub(fix, text)


def one_line(plan: dict) -> str:
    """The readout's one-line game plan: Claude's own line, else the summary's first sentence."""
    if plan.get("line"):
        return plan["line"]
    s = plan.get("summary", "").strip()
    first = re.split(r"(?<=[.!?])\s", s, maxsplit=1)[0]
    return first if len(first) <= 140 else first[:137].rsplit(" ", 1)[0] + "…"


# ---------- drafting ----------

def vocabulary(cb, colors: str) -> list[tuple[str, int]]:
    cnt = Counter()
    for c in cb.cards.values():
        if fits(c, colors) and c.rank and c.rank < 15000:
            cnt.update(c.tags)
    return sorted(((t, n) for t, n in cnt.items() if n >= VOCAB_MIN), key=lambda x: -x[1])


# ---------- what the commander counts ----------
# Round 6: The Gitrog cares about power, and the first plan picked creatures by rules text, so a 4-mana 4/4 and a
# 3-mana 1/1 that grows looked the same. Whatever number or kind of card the commander's own text counts, the plan
# must pick by that printed fact (the matcher reads it from Scryfall), not by phrases or the model's memory.

KEYWORD_WORDS = ("flying", "trample", "haste", "deathtouch", "lifelink", "menace", "vigilance", "first strike",
                 "double strike", "reach", "defender", "indestructible", "hexproof", "ward", "flash")
CARD_TYPES = ("artifact", "enchantment", "instant", "sorcery", "planeswalker", "battle")
_subtypes: set[str] | None = None


def _creature_subtypes(cb) -> set[str]:
    global _subtypes
    if _subtypes is None:
        _subtypes = set()
        for c in cb.cards.values():
            if "Creature" in c.type_line and "—" in c.type_line:
                _subtypes.update(w for w in c.type_line.split("—", 1)[1].split("//")[0].split() if w.isalpha())
    return _subtypes


def counts(cb, cmd) -> list[dict]:
    """The printed facts the commander's text counts: [{"what", "fields", "words"}]. A plan for it must pick cards
    by at least one of "fields" in some step (or, for a kind of card, a tag or phrase naming one of "words")."""
    text = re.sub(r"\([^)]*\)", "", _norm_text(cmd))  # reminder text aside (Ghalta's trample names planeswalkers)
    body = "\n".join(text.split("\n")[1:])  # the cost line aside
    first = body.split("\n")[0] if body else ""
    rules = body[len(first):] if first and all(w.strip() in KEYWORD_WORDS for w in first.split(",")) else body  # not its own keyword line
    out = []
    if re.search(r"\bpower\b", rules):
        out.append({"what": "power", "fields": ["min_power", "max_power", "min_ratio"], "words": []})
    if re.search(r"\btoughness\b", rules):
        out.append({"what": "toughness", "fields": ["min_toughness", "max_toughness"], "words": []})
    if "mana value" in rules:
        out.append({"what": "mana value", "fields": ["max_mv", "min_mv", "min_ratio"], "words": []})
    for kw in KEYWORD_WORDS:
        if re.search(rf"\bwith {kw}\b|\b{kw} creatures?\b", rules):
            out.append({"what": f"creatures with {kw}", "fields": ["keywords"], "words": [kw]})
    for t in CARD_TYPES:
        # "creature or artifact" (Abuelo), "artifact cards and red creature cards" (Tannuk): either kind will do, so
        # the type is an option, not something the deck has to be built around.
        alt = rf"\b{t}s?( cards?)? (or|and) (\w+ )?creatures?\b|\bcreatures?( cards?)? (or|and) (\w+ )?{t}s?\b"
        if re.search(rf"\b(non)?{t}s?\b", rules) and not re.search(rf"\bnon{t}\b", rules) and not re.search(alt, rules):
            out.append({"what": "sorceries" if t == "sorcery" else f"{t}s", "fields": ["type", "types"], "words": [t]})
    for st in sorted(_creature_subtypes(cb)):  # "avatar ~" is part of Avatar Aang's own name, not Avatars it counts
        if len(st) > 2 and re.search(rf"\b{st.lower()}s?\b(?! ~)", rules):
            out.append({"what": f"{st} cards", "fields": ["type", "types"], "words": [st.lower()]})
    return out[:6]


def _uses(plan: dict, need: dict) -> bool:
    for st in plan.get("steps", []):
        m = st["match"]
        if any(m.get(f) is not None and m.get(f) != [] for f in need["fields"] if f not in ("type", "types")):
            if not need["words"] or "keywords" not in need["fields"] or set(need["words"]) & set(m.get("keywords") or []):
                return True
        if need["words"]:
            hay = " ".join([str(m.get("type") or ""), *map(str, m.get("types") or []), *(m.get("tags") or []), *(m.get("oracle") or []),
                            *map(str, m.get("keywords") or [])]).lower()
            if any(w in hay for w in need["words"]):
                return True
    return False


def thresholds(cmd) -> list[str]:
    """The bars the commander's text sets ("an opponent lost 3 or more life this turn", "three or more poison
    counters"), as the sentences that set them."""
    text = re.sub(r"\([^)]*\)", "", _norm_text(cmd))
    words = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)"
    return [s.strip() for s in re.split(r"(?<=[.])\s+|\n", text) if re.search(rf"\b{words} or (more|greater)\b", s)][:3]


LIFE_TAGS = {"opponent-loses-life", "drain-life", "burn-player", "blood-artist-ability", "pinger"}


def life_bar(cmd) -> int | None:
    """The life-loss bar the commander's text sets ("an opponent lost 3 or more life this turn" is 3), or None."""
    for t in thresholds(cmd):
        # Only a bar on life lost or damage dealt. "If you gained 3 or more life" (Frodo) and "your life total is 30
        # or more" (Rune-Tail) point the other way: they must never push drains or big attackers into the deck.
        if re.search(r"\bgain|life total|\byou have\b", t) or not re.search(r"\b(lost|lose|loses|dealt|deals?)\b", t):
            continue
        if re.search(r"~ (has )?(dealt|deals?)\b", t):
            continue  # a bar on the commander's own damage (Spinneret, Chandra), not on the deck's cards
        mm = re.search(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten) or (?:more|greater) (?:life|damage)\b", t)
        if mm:
            w = mm.group(1)
            return int(w) if w.isdigit() else _WORDNUM[w]
    return None


_NUMW = r"(\d+|two|three|four|five|six|seven|eight|nine|ten)"
_CARD_BAR = re.compile(r"\byou (?:cast|control)\b[^.]{0,40}?\bwith (power|mana value) " + _NUMW + r" or greater"
                       r"|\bwith (power|mana value) " + _NUMW + r" or greater you (?:cast|control)\b")


def card_bars(cmd) -> dict:
    """Bars the commander sets on single cards of yours: Goreclaw's "creature spells you cast with power 4 or greater",
    Y'shtola's "whenever you cast a spell with mana value 3 or greater". Field -> N. A bar on opponents' creatures
    (Delney's blockers) or on the commander's own power is not one."""
    out = {}
    for t in thresholds(cmd):
        for m in _CARD_BAR.finditer(t):
            what, n = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
            n = int(n) if n.isdigit() else _WORDNUM[n]
            field = "min_power" if what == "power" else "min_mv"
            out[field] = max(out.get(field, 0), n)
    return out


def apply_card_bars(cmd, plan: dict) -> list[str]:
    """A step that already picks cards by power or mana value gets the commander's bar as its floor: the drafter chose
    the step, the commander's text sets the number (Goreclaw's discount starts at power 4, not 3)."""
    bars = card_bars(cmd) if cmd is not None else {}
    moved = []
    for st in plan.get("steps", []):
        m = st["match"]
        for field, n in bars.items():
            if m.get(field) is not None and m[field] < n:
                m[field] = n
                moved.append(f"{st['label']}: {field} {n} (the commander's bar)")
    return moved


def apply_life_bar(cmd, plan: dict) -> list[str]:
    """Every step that picks cards for life loss gets the commander's bar as min_amount, so 1-point drains stay out."""
    bar = life_bar(cmd) if cmd is not None else None
    if not bar or amount(cmd):
        # A commander that adds the loss itself sets a bar its own triggers stack toward: Y'shtola drains 2 per spell
        # of mana value 3+, so two cheap or free 3+ spells (Fierce Guardianship) reach her 4, and no card needs to
        # drain 4 alone (Dec 21). Sygg adds nothing, so its cards must reach 3 themselves.
        return []
    moved = []
    for st in plan.get("steps", []):
        m = st["match"]
        # Only steps whose cards cause the loss themselves: an anthem or a doubler ("twice that much") names no amount,
        # and the bar would shut every one out (bench r6: Sygg's pump step went from 43 cards to 1).
        life = set(m.get("tags") or []) & LIFE_TAGS or any(_AMOUNT.search(p) or _VARIABLE.search(p) for p in m.get("oracle") or [])
        if life and (m.get("min_amount") or 0) < bar:
            m["min_amount"] = bar
            moved.append(f"{st['label']}: min_amount {bar} (the commander's bar)")
        if "Creature" in (m.get("type") or "") and (
                (m.get("min_power") is not None and m["min_power"] < bar) or (m.get("max_power") is not None and m["max_power"] < bar)):
            # An attacker that hits for less than the bar never reaches it alone. Bench r6: a Sygg draft asked for
            # evasive creatures with at most 2 power, plus anthems to make up the difference (the owner: anthems are
            # useless once the attackers have 3 power).
            m.pop("max_power", None)
            m["min_power"] = bar
            moved.append(f"{st['label']}: power {bar} or more (the commander's bar)")
    return moved


def thresholds_text(cmd) -> str:
    th = thresholds(cmd)
    if not th:
        return ""
    return ("The commander's text sets a bar. A card only counts toward it if it reaches the bar on its own, or reliably\n"
            "with the deck's other cards; one that only chips at it does not belong in that step:\n"
            + "\n".join(f"- {t}" for t in th) + "\n\n")


def counts_text(needs: list[dict], cmd=None) -> str:
    if not needs:
        return thresholds_text(cmd) if cmd is not None else ""
    rows = "\n".join(f"- {n['what']}: pick these cards with " + (" / ".join(f'"{f}"' for f in n["fields"])) for n in needs)
    return ("The commander's text counts these printed facts. Each must shape at least one step, with the matching\n"
            "limit, so the builder reads the number or type off the card instead of guessing it:\n" + rows + "\n\n"
            + (thresholds_text(cmd) if cmd is not None else ""))


# ---------- shared lessons (every commander) ----------
# Feedback on one deck that holds for every deck ("extra combats are not extra turns") lives here, so a note on
# Ghalta can fix the fourth deck too. Commander lessons stay with their commander; playstyle lessons with theirs.
# They are guidelines, not strict rules: a build can override one when it has a reason (Dec 23). The player's own
# feedback on a commander or a playstyle is different: that is followed.

SHARED = DATA / "lessons" / "_all.json"


# A baseline role count (Dec 21): an aggro plan cuts ramp and board wipes, a more controlling one adds interaction. Claude picks one posture; the code owns the numbers, so a bad draft can't
# invent a deck with no ramp. Shifts apply to taxonomy.DEFAULT_TARGETS (low, high).
POSTURES = {
    "midrange": ({}, "the default: develop, trade, win with the engine"),
    "aggro": ({"ramp": -3, "wipe": -2}, "low curve, wins fast in combat; wipes hurt it"),
    "voltron": ({"wipe": -2, "protection": 3, "ramp": -1}, "wins by suiting up one creature (usually the commander) with Auras or Equipment; a deck of many big creatures is aggro or midrange"),
    "control": ({"removal": 3, "wipe": 1, "draw": 2, "ramp": -1}, "answers threats and wins late"),
    "big mana": ({"ramp": 4, "removal": -2}, "ramps hard into an expensive commander or spells it pays for, even if they then cascade into more"),
    "cheat": ({"ramp": -4}, "the commander lets big cards skip their mana cost (warp, reanimation, sneak attack), so ramp matters less"),
    "combo": ({"draw": 2, "protection": 1, "wipe": -1}, "digs for a combo and protects it"),
}


# Top end: (cards that cost 5+ to cast allowed free, score lost per card past that). About five big spells is right
# for most decks; aggro pays more for each one, but there's no hard cap, so a big finisher can still earn its slot.
# Big-mana and cheat decks are built around big spells (Dec 21).
TOP_END = {"aggro": (3, 0.20), "big mana": (12, 0.12), "cheat": (12, 0.12)}
TOP_END_DEFAULT = (5, 0.12)

# How the sim lab builds the deck it is on, when it tries another way to build (split.WAYS). None, everywhere else: as written here.
WAY: dict | None = None

_ALT_COST = re.compile(r"\b(evoke|dash|emerge|spectacle|surge|prowl|blitz|warp|miracle|madness|mutate|disguise|plot) ((?:\{[^}]+\})+)")
_FREE = re.compile(r"cast ~ without paying its mana cost|rather than pay (~'s|this spell's) mana cost|\bevoke\W+exile")
_DISCOUNT = re.compile(r"\b(convoke|improvise|delve|affinity for)\b|costs \{\d+\} less to cast for each|costs \{x\} less to cast")


def _cost_mv(cost: str) -> int:
    return sum(int(s) if s.isdigit() else (0 if s == "x" else 1) for s in re.findall(r"\{([^}]+)\}", cost))


def cast_cost(c) -> float:
    """What a card realistically costs to cast, which can be under its mana value: Fierce Guardianship is free with a
    commander out, Mulldrifter can be evoked for 3, a convoke or delve spell is usually 3 or more cheaper (Dec 21)."""
    if c.is_land:
        return 0.0
    text = _REMINDER.sub("", _norm_text(c).split("\n", 1)[-1])
    best = c.cmc
    if _FREE.search(text):
        best = min(best, 1.0)
    for _kw, cost in _ALT_COST.findall(text):
        best = min(best, float(_cost_mv(cost)))
    if _DISCOUNT.search(text):
        best = min(best, max(1.0, c.cmc - 3))
    # Additional costs come on top: Benevolent River Spirit is 2 plus waterbend 5 (Dec 22).
    extra = sum(int(n) for n in re.findall(r"as an additional cost to cast ~, waterbend \{(\d+)\}", text))
    return best + extra


def top_end(plan: dict | None) -> tuple[int, float]:
    free, cost = TOP_END.get((plan or {}).get("posture") or "midrange", TOP_END_DEFAULT)
    return free + (WAY or {}).get("top_free", 0), cost


def role_targets(plan: dict | None) -> dict:
    """The deck's role counts: the baseline, shifted by the plan's posture."""
    from taxonomy import DEFAULT_TARGETS
    shift, way = POSTURES.get((plan or {}).get("posture") or "midrange", ({}, ""))[0], (WAY or {}).get("roles", {})
    by = {r: shift.get(r, 0) + way.get(r, 0) for r in DEFAULT_TARGETS}
    return {r: (max(0, lo + by[r]), max(0, hi + by[r])) for r, (lo, hi) in DEFAULT_TARGETS.items()}


def posture_text() -> str:
    return " | ".join(f'"{k}" ({v[1]})' for k, v in POSTURES.items())


def ensure_posture(cmd, plan: dict, ps=None) -> dict:
    """A plan saved before postures existed gets one from a short classification, saved with it (no redraft)."""
    if not plan or plan.get("posture") in POSTURES:
        return plan
    from feedback import run_claude
    raw = run_claude(f"""Commander: {cmd.name}
Rules text: {cmd.text}
Game plan: {plan.get("summary", "")}
Steps: {"; ".join(s["label"] for s in plan.get("steps", []))}

Which posture fits this deck? One of: {posture_text()}.
Return ONLY JSON: {{"posture": "<one of the names>"}}""", model=MODEL, timeout=120)
    plan["posture"] = raw.get("posture") if raw.get("posture") in POSTURES else "midrange"
    save(cmd.name, plan, ps)
    return plan


def shared_lessons() -> list[str]:
    return json.loads(SHARED.read_text()).get("lessons", []) if SHARED.exists() else []


GUIDELINES = ("Lessons from other decks. They are guidelines, not strict rules: apply each one that fits this deck, and set one\n"
              "aside when this deck has a reason to (a token deck needs no answer to go-wide boards: it is the deck going wide).\n"
              "A lesson that states a rule of the game (extra combats are not extra turns) always holds.")


def guidelines(plan: dict | None = None, skip: list[str] = ()) -> str:
    """The shared lessons as every prompt shows them (plan, its review, card ratings, critic, bench), so all of them treat a
    lesson the same way. plan: also lists the lessons this plan set aside and why, so the steps that build from it don't
    push one back in. The review and the bench don't pass it: they judge the plan. "" when there are no lessons."""
    shared = [x for x in shared_lessons() if x not in skip]
    if not shared:
        return ""
    aside = "".join(f"\n- {x['lesson']} Why: {x['why']}" for x in (plan or {}).get("set_aside") or [])
    return (GUIDELINES + "\n" + "\n".join(f"- {x}" for x in shared)
            + ("\nThis deck's plan sets these aside, so don't hold the deck to them:" + aside if aside else ""))


def _set_aside(raw) -> list[dict]:
    """The shared lessons a draft set aside, each with its reason. Only a real shared lesson counts (matched on its opening
    words), so a draft can't set aside the player's own feedback or make a lesson up."""
    words = lambda s: re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).split()  # noqa: E731
    known = [(words(x), x) for x in shared_lessons()]
    out = {}
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict) or not (said := words(x.get("lesson"))[:10]) or not (why := str(x.get("why") or "").strip()):
            continue
        hits = [text for w, text in known if w[:len(said)] == said]
        if len(hits) == 1:  # none: not a shared lesson; several: too short to tell which
            out[hits[0]] = {"lesson": hits[0], "why": why[:200]}
    return list(out.values())[:5]


def add_shared_lesson(lesson: str) -> bool:
    lesson = (lesson or "").strip()[:300]
    cur = shared_lessons()
    if not lesson or lesson in cur:
        return False
    SHARED.parent.mkdir(parents=True, exist_ok=True)
    write_whole(SHARED, json.dumps({"lessons": [*cur, lesson]}, indent=1, ensure_ascii=False))
    return True


PROMPT = """You are an expert Commander (EDH) deckbuilder. Write the game plan for this commander so an
automatic builder can assemble a focused 100-card deck from the player's collection.

Commander: {name}
Mana cost: {cost} (mana value {mv})
Color identity: {ci}
Type: {type}
Rules text:
{text}

Think from first principles about how this commander actually wins and what its abilities consume.
Respect constraints in the text (e.g. if it returns creatures with mana value X or less where X is its
power, returnable creatures must be cheap; if it must attack, it needs evasion/protection/ways to grow).
If the commander lets you put cards into play for less than their cost (a fixed alternate cost like warp, cascade,
free casting, putting creatures onto the battlefield), the payload should be the biggest, highest-impact cards that
engine allows, not cheap ones: a fixed {{2}}{{R}} warp makes a 7-drop the best card to warp, and cascade off a
mana-value-8 spell can hit anything up to 7. Count mana values exactly from the costs.
Whatever the commander's own text cares about (power, toughness, a creature type, flying, +1/+1 counters, a card
type), the step that supplies it should get it as cheaply as possible: the most of that thing per mana, so a
2-mana Elf beats a 4-mana one for an Elf commander, and a 2-mana flier beats a 5-mana one for a flier commander.
Only in a deck whose commander's text counts power (The Gitrog, Ravenous Ride; Ziatora, the Incinerator; Tom, Bert
and William; Dina, Essence Brewer; Yargle and Multani; Coram, the Undertaker; Kresh the Bloodbraided; Ghalta) does
that mean creatures big for their cost: say so with "min_ratio" (power per mana value, e.g. 1.25: a 3-mana 4/4 or a
4-mana 5/5, never a 4-mana 4/4) plus "min_power" and "max_mv", rather than creatures that only grow later
(counters, "enters with"). Never use "min_ratio" when the commander's text doesn't mention power, and never for
cards that come in free or cheap (cascade, warp, reanimation, put onto the battlefield): there the card's cost is not
paid, so its power per mana means nothing, and a size step only shuts out the best payloads.
Never add a step for something the commander gives for free: a commander with trample, flying or menace needs
no evasion step, one with haste needs no haste step. Something it does at a cost (a 3-mana blink) is worth redundancy.
Lands are cards: a land that does a step's job (protection, ramp, removal) can be that step's example or fill it.
Every step must serve something the commander's own text does or consumes. Do not add generic
win conditions or sub-themes (aristocrats, drain, tribal) unless the text points there. The fuel for
the commander's main engine gets the highest weight and the largest target.
Start with the fantasy: the moment a player builds this deck to have, the reason it exists. One plain
sentence in the player's voice, concrete enough to picture, e.g. "Cast Breach the Multiverse in the middle
of combat." or "Swing with a 20-power Ghalta on turn five." Name 1-3 real cards that embody it.
Then tell the plan as a short story of 3 steps (4 only if the deck truly needs it), each a different job:
setup, then the engine, then how the deck wins. Each step names one "example": the best real card for that
job, in these colors, for its cost. The last step is always how the deck wins: its label says the win in a
few words, in this deck's own terms ("Drain the table", "Swing with a 20-power Ghalta", "Hit them with their own
bombs"), and its example is the card that ends the game. Find the win this commander's text points to; do not
reach for an overrun unless the deck is really a go-wide board: when the engine already turns its resource into
damage (creatures dying drain with Blood Artist effects, spells cast ping with the commander), the win is more of that. The win must work the way the commander plays
it: a spell the commander casts for free has no kicker and X = 0.
The steps split into two kinds:
"payoff": the cards that ARE the fantasy, the reason to play the deck (for a spell-casting commander, the
big spells it casts; for a landfall commander, the landfall cards that make each land drop explode).
"enabler": what it takes to get there: fuel and setup, ways to connect or trigger the commander, ways to
keep it alive (for a landfall commander, anything that puts lands onto the battlefield; for a reanimator,
things that fill the graveyard; for a combat-damage trigger, evasion, haste and extra combats).
List the steps in the order the deck plays them: setup first, then the engine, and the payoffs (how the
deck wins) last. Order matters: a step that spends a resource comes after the step that makes it (fill the
graveyard before paying life to reanimate from it). Write each enabler's "why" as what it makes possible for
the fantasy. Enablers should outnumber payoffs, roughly 3:2 by target.
Steps must not overlap: if two steps would match mostly the same cards (discard and mill both fill the
graveyard; untapping the commander two different ways is one job), merge them into one. A card that
serves a step must do that exact thing by its own text, not something nearby (a card that makes opponents
draw only on your turn is not symmetrical draw; a card that untaps Birds does not untap the commander).
The last payoff step is how the deck actually ends the game: cards that turn the board into a win right away
(double strike or extra damage for a huge commander, an overrun or mass pump, a drain that hits every
opponent). Give it a target of at least 3. Every example must be a real card name in these colors.
When the commander needs something every turn (a second card drawn each turn, an untap each turn), count
only repeatable effects, not one-shot ones: a creature that draws one card when it enters is not a draw engine.
Do not count on a creature type, card type or resource the deck won't have (Outlaws, a pile of huge
creatures, counters) unless one of the steps supplies it.
A step's words must match its cards: a step that says "by turn 2" needs max_mv 2; one that says "outside your
land drop" must not match plain land ramp. Name what the step does, not a mechanic the cards don't have.
Keep the deck castable: enabler steps should favor cards at 4 mana or less (set max_mv when the job allows
it); cards at 5 or more belong in payoff steps, as ways to win.
The steps must form one chain, the way the deck actually plays: each enabler produces what the next step
or the commander's own trigger consumes, ending in the payoff. If the commander's engine runs on a resource
(life lost, cards in the graveyard, a creature dying, an opponent drawing), one step must produce exactly that
resource, and generic support for the commander (evasion, protection) comes after the engine, never instead
of it. Write the "need" lines so that, read in order, they tell that chain.
Keep every line short and plain: the player reads the page at a glance, so fewer words always beat more.
Double strike, extra combats and extra turns all mean more combat damage, so one step can take all three. Name
the step for what its cards do: "extra combats" only if its cards give extra combats; for a mix, say "more combat
damage" or "double strike and extra combats".
Do not restate generic deck roles (ramp, removal, card draw, board wipes, protection, lands): the builder
already fills those. Steps are the commander-specific engine pieces and payoffs.
Match the exact effect the commander needs, not a broad category: a landfall commander needs lands
*entering the battlefield* (land-ramp, extra land drops), not mana in general, so mana dorks and rocks
do not belong in its land steps. Broad role tags (ramp, mana-dork, mana-rock, draw, removal, tutor) are rejected.
Tags ending in "-self" (untaps-self, protects-self) mean a card acts only on itself, so they never help the commander
and are rejected: to untap the commander, use tags or phrases that untap another creature or all your permanents.

Matchers: each step lists cards by
- "tags": Scryfall Oracle-tag slugs, ONLY from the vocabulary below (a parent tag also matches its children)
- "oracle": optional lowercase rules-text phrases, any of which counts (use when no tag fits, e.g. "enters")
- optional "lands": true when land cards belong in the step (e.g. fetchlands or bounce lands for land recursion);
  otherwise lands never match
- optional "type" (substring of the type line the card must have, e.g. "Creature", "Equipment"),
  "type_not", "max_mv", "min_mv", "min_power" / "max_power" (printed power), "min_toughness" / "max_toughness"
  (printed toughness), "min_ratio" (printed power per mana value at least this, e.g. 1.25 with min_power 4 and max_mv 4
  for cheap big bodies; only when the commander's text counts power), "keywords" (printed keywords, any of: e.g. ["flying"], ["haste"], ["deathtouch"]),
  "types" (any of these type-line words, e.g. ["Artifact", "Creature"] when either kind does the job),
  "min_amount" (the card must make a player lose, or deal, at least this much life or damage in one effect; X and
  "equal to" count. Use it when the commander's text sets a bar like "3 or more life")
- A step about a card type (Auras, Equipment, artifacts) can match on "type" alone, with no tags or phrases:
  tags narrow it to cards that also do something else.
These numbers are read from each card's printed stats, so use them whenever a step is about size, cost or a keyword:
never rely on rules-text phrases for them.
The step's "example" card must itself pass the step's limits.
A card matches if it has any tag OR any phrase, and meets the type/mana-value limits.
If both tags and oracle are empty, the type/mana-value limits alone define the step.

{counts}{style}{lessons}Return ONLY JSON:
{{
 "fantasy": "one sentence, at most 16 words: the moment this deck is built to have",
 "fantasy_cards": ["1-3 exact card names (not the commander) that embody the fantasy, in this color identity"],
 "line": "one line, at most 12 words, naming the plan and any backup, e.g. \\"Reanimator, with a lifegain beatdown backup.\\"",
 "summary": "1-2 short plain sentences, at most 25 words in all: how this deck wins, e.g. \\"Warp and swing with giant creatures and artifacts. Double strike and extra combats close out the game.\\" Name no card but the commander, unless it is in a list the player gave: the deck may not have it.",
 "theme": one of {themes} or null (the closest broad archetype, used to fill leftover slots),
 "posture": one of {postures}. It sets how much ramp, removal, board wipes and protection the deck runs,
 "steps": [
   {{"label": "short name", "kind": "enabler" | "payoff", "why": "one line: how it serves the commander",
     "need": "for enablers: finishes the sentence 'we need to …' in plain words, at most 8 words, e.g. \\"get bombs into our hand\\" or \\"give the 3/3s ways to connect\\"",
     "win": "for the last step only: finishes the sentence 'we win with …', at most 5 words, e.g. \\"extra combats\\" or \\"a 20-power Ghalta\\"",
     "example": "exact card name: the best card for this step",
     "weight": 0.5-1.5,
     "target": how many cards in the 99 (2-15), "match": {{"tags": [...], "oracle": [...], "lands": false, "type": null, "type_not": null, "max_mv": null, "min_mv": null, "min_power": null, "max_power": null, "min_ratio": null, "min_toughness": null, "max_toughness": null, "keywords": null, "types": null, "min_amount": null}}}}
 ],
 "avoid": [{{"label": "short", "why": "one line", "penalty": 0.5-2, "match": {{...same shape...}}}}],
 "set_aside": [{{"lesson": "a lesson from other decks that this plan goes against on purpose: its first ten words, copied exactly", "why": "one line: this deck's reason"}}]
}}
Use 3 steps (4 at most), the last one the win, and 0-3 avoid rules. "set_aside" is usually empty: a lesson that just doesn't
come up here needs no entry, and the player's own feedback and the rules of the game are never set aside.

Vocabulary (tag: number of playable cards in these colors):
{vocab}
"""


DECK = """This plan is for a deck the player already built. Read their list first: it is the source of truth.
{cards}

Work out what this deck is actually doing, from the cards in it, not what a generic {name} deck would do:
its engine, how it wins, and any combo it is built around (two or three cards that win or lock the game
together, plus the tutors and rituals that find and power them). Many players build their decks around a
combo, so look hard for one. Name every combo piece exactly as it appears in the list.
Then write the plan for THIS deck. Where the list and the guidance above disagree (number of steps, generic
win conditions, sub-themes, step targets), the list wins: a combo deck's win step is its combo, an elf deck's
fuel is its elves. Each step's matcher must catch the cards in the list that do that job, and its target is
how many such cards a tight version of this deck runs. A combo gets its own step whose matcher lists the
pieces by name in "cards" (exact names, lowercase is fine), with target = the number of pieces.
Steps can also match by name: "cards" in a matcher takes exact card names and matches them whatever else it says.
To match a creature type (elves, zombies), use "type" with the type-line word (e.g. "type": "Elf"): "typal-*"
tags are cards that care about a type (lords), not the creatures themselves.
{known}Fill in "combos" in the JSON: every combo or deterministic win/lock line in the list, pieces named exactly.
Use an empty list only if the deck truly has none.
A combo deck also runs the cards that find, power and protect its combo: tutors, rituals and fast mana, card
draw engines that dig for pieces, and effects that stop opponents from interacting (Silence, Grand Abolisher,
Orim's Chant). These are deliberate, not filler: when the list runs them, give them a step (an enabler, e.g.
"Find and protect the combo") whose matcher catches the ones in the list, by tag or by name. A combo step and
this step can use the 4th step slot.

"""


STYLE = """The player wants this commander built as a {label} deck. Shape the whole plan around {label}:
work out how {label} can work with this commander's own text, make {label} cards the main engine, and keep
the commander's abilities pulling in the same direction. Cards that fit {label} look like this:
{examples}
If {label} fights the commander's text, say so in the summary and still make the best {label} plan you can.

"""


REVIEW = """You are a Magic: The Gathering rules expert and Commander deckbuilder. Another builder wrote this game plan
for the commander below. Check it against the exact rules text before any deck is built from it.

Commander: {name}
Mana cost: {cost} (mana value {mv})
Color identity: {ci}
Rules text:
{text}

Plan:
{plan}

Find real problems only, such as:
- A step or win that fails under the rules: extra combats are not extra turns (no new upkeep or draw step);
  mana from a trigger can empty at the end of a step or phase; cost reductions apply only to spells, never to
  abilities; copying a spell is not casting it, so "whenever you cast" never sees copies; a spell cast for free
  has X = 0 and no kicker; a once-each-turn trigger cannot be repeated in a turn.
- A step whose matcher or example names cards that don't do the step's job (a step for X spells must match
  cards with X in their cost).
- A win that ignores what the engine already does: a deck that sacrifices creatures every turn wins by draining,
  not with an overrun; a commander that deals damage to any target plays like control.
- A missing step the commander's play pattern can't do without, e.g. a deck that dumps cheap spells runs out of
  cards and needs repeatable refill, or a combat commander needs haste.
{shared}Ignore style, wording and generic deck roles the builder fills on its own: ramp, removal, board wipes, lands,
and protection for the commander or the board. Do not ask for a new step for those.
Keep each problem to two sentences.

Return ONLY JSON: {{"problems": ["one line each: what is wrong and what to do instead"]}}
Use an empty list when the plan works. At most 5 problems.
"""


def review(cmd, plan: dict, own_deck: bool = False, feedback_on_deck: list[str] = ()) -> list[str]:
    """Eval round 5: on new commanders the plans broke rules the AI raters caught at once (Aang's extra combats sold as
    extra turns, Thor's copies counted as casts, an overrun for an aristocrats deck). A second read, as a rules check."""
    from feedback import run_claude
    show = {k: plan.get(k) for k in ("fantasy", "line", "summary")}
    show["steps"] = [{k: st.get(k) for k in ("label", "kind", "need", "example", "match")} for st in plan["steps"]]
    if plan.get("combos"):
        show["combos"] = plan["combos"]
    prompt = REVIEW
    if own_deck:  # the plan describes the player's own list: check the rules, not the strategy
        prompt = prompt.replace("Find real problems only", "The plan describes a deck the player already built: do not ask to change its strategy, "
                                "only check that it works as written (a named combo must really win or lock the game). Find real problems only", 1)
    shared = "" if own_deck else guidelines(skip=feedback_on_deck)
    shared_txt = ("- A plan that works against a lesson below and gives no reason, or gives one that is wrong about the cards or the\n"
                  "  rules. A lesson that just doesn't come up in this plan is not a problem, and neither is one set aside for a good reason.\n"
                  + textwrap.indent(shared, "  ") + "\n") if shared else ""
    if shared and plan.get("set_aside"):
        shared_txt += "  This plan sets these aside; check each reason:\n" + "".join(f"  - {x['lesson']} Why: {x['why']}\n" for x in plan["set_aside"])
    if feedback_on_deck:
        shared_txt += "- Never ask for a change that goes against the player's own feedback on this deck:\n" + "".join(f"  - {x}\n" for x in feedback_on_deck)
    # Bench r5: the review told Sygg's draft to drop its 3-life bar ("life loss adds up"), and the redraft fell to
    # 2-power attackers the deck can't count on. The review holds the bar the drafter was given.
    if bar := thresholds_text(cmd):
        shared_txt += "- Do not ask to lower or drop the commander's bar. " + bar.replace("\n", " ").strip() + "\n"
    raw = run_claude(prompt.format(name=cmd.name, cost=cmd.mana_cost or "none", mv=f"{cmd.cmc:g}", ci=cmd.ci or "colorless", text=cmd.text,
                                   plan=json.dumps(show, indent=1, ensure_ascii=False), shared=shared_txt), model=MODEL, timeout=180)
    return [str(p).strip()[:600] for p in (raw.get("problems") or []) if str(p).strip()][:5]


def _progress_path(name: str, ps=None) -> Path:
    return DATA / "cache" / "drafting" / path_for(name, ps).name


# A draft in progress, kept so a request that is cut off (the site stops one after 10 minutes) doesn't pay for the
# same Claude calls twice: each answer is stored as it arrives, and the next request for the same plan picks up after
# the last one. The plan itself is only saved once it is reviewed and fixed, as before.
RESUME_HOURS = 24
FREE_RESUMES = 2  # a rater's retries that pick up a cut-off draft don't count towards their daily plans, up to this many


def _resume_path(name: str, ps=None, own_list: bool = False) -> Path:
    """own_list: the draft is of a pasted deck's plan (for_list), kept apart from the commander's own."""
    return DATA / "cache" / "drafting" / (path_for(name, ps).stem + ("--list" if own_list else "") + ".resume.json")


def _resume(path: Path, key: str) -> dict:
    """The stored answers of a cut-off draft of this very prompt: {key, at, resumes, pid, answers: {step: {q, a}}},
    or {} when there is none, it is old, or it was for another prompt."""
    try:
        d = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    if time.time() - d.get("at", 0) > RESUME_HOURS * 3600 or d.get("key") != key:
        return {}
    return d


def _lock_seconds() -> int:
    """How long a draft's claim on its plan holds without a sign of life: a little past the site's limit on a request
    (src/lib/pipeline.ts). Each kept answer renews it, and the longest single Claude call is 240 s."""
    return int(os.environ.get("PIPELINE_TIMEOUT_SECONDS") or 600) + 60


def _writing(state: dict) -> bool:
    """Another request is writing this plan right now: its process is alive and it gave a sign of life lately. The
    process id alone isn't enough: the file outlives a restart of the machine, and ids are handed out again."""
    pid = state.get("pid")
    if not pid or pid == os.getpid() or time.time() - state.get("beat", 0) > _lock_seconds():
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _keep(path: Path, state: dict):
    if state.get("pid") == os.getpid():
        state["beat"] = time.time()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False))
        tmp.replace(path)
    except OSError as e:
        print(f"plan: couldn't keep the draft so far: {e}", file=sys.stderr)


def _unlock(path: Path):
    """A draft that ended in an error gives its plan up at once, keeping its answers for the next try."""
    try:
        d = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    if d.get("pid") == os.getpid():
        d.pop("pid", None)
        d.pop("beat", None)
        _keep(path, d)


def _count_attempt(who: str, cmd, ps, state: dict):
    """A rater's draft counts towards their daily plans (and is refused past the cap) unless it picks up a cut-off
    draft of the same prompt, the first FREE_RESUMES times: that only pays for the calls that are left."""
    if state.get("answers") and state.get("resumes", 0) < FREE_RESUMES:
        state["resumes"] = state.get("resumes", 0) + 1
        return
    check_plan_cap(who)
    log_plan(who, cmd.name, ps)


# How long each Claude call of a draft took: one line per call as it finishes (so a cut-off draft still shows how far
# it got), and one "done" line with the total. Read it to see how close plans come to the site's time limit.
TIMINGS = DATA / "plan-timings.jsonl"


def _timing(cmd, ps, step: str, seconds: float, **more):
    row = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commander": cmd.name, "playstyle": _ps_key(ps),
           "who": os.environ.get("TRANSMUTE_PLAN_WHO") or OWNER, "step": step, "seconds": round(seconds, 1), **more}
    try:
        with TIMINGS.open("a") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError as e:
        print(f"plan: couldn't log the timing: {e}", file=sys.stderr)


def _show(name: str, ps, started: float, phase: str, plan: dict, problems: int = 0):
    """Put the plan so far where the waiting page can read it (progress). Only for show: a failure here is no matter."""
    steps = [{"label": s["label"], "kind": kind_of(s), "example": s.get("example")} for s in plan.get("steps") or []]
    try:
        p = _progress_path(name, ps)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"started": started, "phase": phase, "problems": problems, "fantasy": fantasy_of(plan), "steps": steps},
                                  ensure_ascii=False))
        tmp.replace(p)  # whole or not at all: the page reads while this writes
    except OSError as e:
        print(f"plan: couldn't show the draft: {e}", file=sys.stderr)


def progress(name: str, ps=None) -> dict:
    """The plan Claude is writing for this commander: {phase: checking | fixing | done, fantasy, steps, problems, age}, or {}
    before the first draft is in. age: seconds since the writing began, so a page can tell its own wait from an older one."""
    try:
        d = json.loads(_progress_path(name, ps).read_text())
    except (OSError, ValueError):
        return {}
    return {**d, "age": round(time.time() - d["started"], 1)}


def draft(cb, cmd, lessons: list[str] | None = None, ps: dict | None = None, check: bool = True,
          deck_cards: list | None = None, known_combos: list[dict] | None = None) -> dict:
    """Write a plan: a first draft, a rules review, and a fix. The draft shows on the page while the rest runs."""
    started = time.time()
    seen = _progress_path(cmd.name, ps)
    seen.unlink(missing_ok=True)
    show = None if deck_cards else lambda *a: _show(cmd.name, ps, started, *a)
    try:
        plan = _draft(cb, cmd, lessons, ps, check, deck_cards, known_combos, show)
    except BaseException:
        seen.unlink(missing_ok=True)
        _unlock(_resume_path(cmd.name, ps, bool(deck_cards)))
        raise
    if show:
        show("done", plan)
    return plan


def _draft(cb, cmd, lessons, ps, check, deck_cards, known_combos, show) -> dict:
    """deck_cards: a pasted deck: the plan describes that list (engine, win, combos) instead of the commander alone."""
    from feedback import run_claude
    import playstyle

    vocab = vocabulary(cb, cmd.ci)
    lessons = lessons or []
    style_lessons = playstyle.lessons(ps["key"]) if ps else []
    every = [*style_lessons, *[x for x in lessons if x not in style_lessons]]
    lesson_txt = ("The player's feedback on earlier builds (follow it, also where a lesson from another deck disagrees):\n"
                  + "\n".join(f"- {x}" for x in every) + "\n\n") if every else ""
    if shared := guidelines(skip=every):
        lesson_txt = shared + "\n\n" + lesson_txt
    needs = counts(cb, cmd)
    style = ""
    if ps:
        ex = "\n".join(f"- {s['label']}: {json.dumps(s['match'])}" for s in ps["steps"])
        style = STYLE.format(label=ps["label"], examples=ex)
    if deck_cards:
        rows = "\n".join(f"- {c.name} ({c.mana_cost or 'no cost'}; {c.type_line})" for c in deck_cards)
        known = ""
        if known_combos:
            known = ("Commander Spellbook (a database of known combos) finds these combos already in the list. They are "
                     "real and they are what the deck is built around: the win step is these combos, and the tutors, fast "
                     "mana and protection that assemble them get their own step.\n"
                     + "\n".join(f"- {' + '.join(c['cards'])}: {c['how']}" for c in known_combos[:8]) + "\n")
        style = DECK.format(cards=rows, name=cmd.name, known=known)
    prompt = PROMPT.format(name=cmd.name, cost=cmd.mana_cost or "none", mv=f"{cmd.cmc:g}", ci=cmd.ci or "colorless",
                           type=cmd.type_line + (f" ({cmd.power:g}/{cmd.toughness:g})" if cmd.power is not None and cmd.toughness is not None else ""),
                           text=cmd.text,
                           themes=json.dumps(sorted(THEMES)), postures=posture_text(), lessons=lesson_txt, style=style, counts=counts_text(needs, cmd),
                           vocab="\n".join(f"{t}: {n}" for t, n in vocab))
    if deck_cards:  # combos go in the JSON shape itself, so the first draft and the fix both fill them in
        prompt = prompt.replace(' "avoid": [{', ' "combos": [{"cards": ["exact card names from the list"], "how": "one line: what they do together"}],\n "avoid": [{', 1)
    from common import UserError

    key = hashlib.sha256(prompt.encode()).hexdigest()[:16]
    began = time.time()
    kept = _resume_path(cmd.name, ps, bool(deck_cards))
    state = _resume(kept, key) or {"key": key, "at": began, "resumes": 0, "answers": {}}
    if _writing(state):
        raise UserError(f"{cmd.name}\u2019s game plan is already being written. Give it a few minutes, then try again.")
    answers = state.setdefault("answers", {})
    resumed = sorted(answers)
    who = os.environ.get("TRANSMUTE_PLAN_WHO")  # a playgroup rater: new plans are capped per day
    if who:
        _count_attempt(who, cmd, ps, state)
    state["pid"] = os.getpid()
    _keep(kept, state)
    asked = lambda text: hashlib.sha256(text.encode()).hexdigest()[:16]  # noqa: E731

    def ask(step: str, text: str) -> dict:
        """One Claude call of the draft, as a checked plan. An answer kept from a cut-off try is used when it answered
        this very question and still reads as a plan; a new answer is timed, and kept once it reads as a plan."""
        had = answers.get(step)
        if had and had.get("q") == asked(text):
            try:
                return validate(cb, json.loads(json.dumps(had["a"])), {t for t, _ in vocab}, cmd)
            except Exception as e:  # noqa: BLE001
                print(f"plan: the kept {step} for {cmd.name} doesn't read as a plan ({e}); asking again", file=sys.stderr)
        t = time.time()
        got = run_claude(text, model=MODEL, timeout=240)
        _timing(cmd, ps, step, time.time() - t)
        raw = json.loads(json.dumps(got))
        out = validate(cb, got, {t for t, _ in vocab}, cmd)
        answers[step] = {"q": asked(text), "a": raw}
        _keep(kept, state)
        return out

    plan = ask("draft", prompt)
    problems = []
    if check:
        if show:
            show("checking", plan)
        seen = hashlib.sha256(json.dumps(plan, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
        if (answers.get("review") or {}).get("q") == seen:  # the review of this very draft
            problems = list(answers["review"]["a"])
        else:
            try:
                t = time.time()
                problems = review(cmd, plan, own_deck=bool(deck_cards), feedback_on_deck=every)
                _timing(cmd, ps, "review", time.time() - t)
                answers["review"] = {"q": seen, "a": list(problems)}
                _keep(kept, state)
            except Exception as e:  # noqa: BLE001
                print(f"plan: rules review failed for {cmd.name}: {e}", file=sys.stderr)
        # Round 6: Gitrog's win step quoted old card wording ("land enters the battlefield under your control"),
        # matched nothing, and the deck lost its payoffs. A step with too few real cards goes back to Claude.
        listed = {c.oid for c in deck_cards or []}
        pool = [c for c in cb.cards.values() if fits(c, cmd.ci) and (c.rank and c.rank < 15000 or c.oid in listed) and c.oid != cmd.oid]
        problems += _too_narrow(cb, cmd, plan, pool)
        for n in needs:
            if not _uses(plan, n):
                problems.append(f"{cmd.name}'s text counts {n['what']}, but no step picks cards by it. Give the step that "
                                f"cares a " + " or ".join(f'"{f}"' for f in n["fields"]) + " limit so the builder reads it off the card.")
        if problems:
            if show:
                show("fixing", plan, len(problems))
            fix = ("A rules review of your first draft found these problems. Fix every one (for a lesson from another deck, a true\n"
                   "reason in set_aside is also a fix):\n"
                   + "\n".join(f"- {x}" for x in problems) + "\n\n")
            plan = ask("fixed", prompt.replace("Return ONLY JSON:", fix + "Return ONLY JSON:", 1))
            # Bench r6: Tannuk's fix draft added a blink step that matched 2 cards in all of red, and nothing checked
            # it again. The code checks run on every draft; one more try, then the plan carries the warning.
            again = _too_narrow(cb, cmd, plan, pool)
            if again:
                fix2 = ("Your fixed draft still has these problems. Fix every one:\n" + "\n".join(f"- {x}" for x in again) + "\n\n")
                plan = ask("fixed2", prompt.replace("Return ONLY JSON:", fix + fix2 + "Return ONLY JSON:", 1))
                again = _too_narrow(cb, cmd, plan, pool)
            if again:
                plan["warnings"] = again
    plan["review"] = problems
    plan["counts"] = [n["what"] for n in needs]
    plan["counts_missed"] = [n["what"] for n in needs if not _uses(plan, n)]
    # Not the commander, and only cards the deck can legally run (Claude sometimes names a card outside the colors).
    off = [n for n in plan["fantasy_cards"] if (c := cb.find(n)) and not fits(c, cmd.ci)]
    plan["fantasy_cards"] = [n for n in plan["fantasy_cards"] if n != cmd.name and n not in off]
    plan["dropped_cards"] = [*plan.get("dropped_cards", []), *off]
    plan["combos"] = [cmb for cmb in plan.get("combos") or [] if all((c := cb.find(n)) and fits(c, cmd.ci) for n in cmb["cards"])]
    for st in plan["steps"]:
        if st.get("example") and ((c := cb.find(st["example"])) is None or not fits(c, cmd.ci) or c.oid == cmd.oid):
            st["example"] = None
    merge_overlaps(cb, cmd.ci, plan)
    plan.update({"commander": cmd.name, "lessons": lessons, "drafted": time.strftime("%Y-%m-%d"), "model": MODEL,
                 "playstyle": ps["key"] if ps else None, "playstyle_label": ps["label"] if ps else None,
                 "source": "list" if deck_cards else "claude"})
    _timing(cmd, ps, "done", time.time() - began, **({"resumed": resumed} if resumed else {}))
    kept.unlink(missing_ok=True)
    return plan


def _too_narrow(cb, cmd, plan: dict, pool: list) -> list[str]:
    """Bench, Dec 21: Tannuk's bomb step matched 6 cards for a target of 7 and Light-Paws' cheap-Aura step 4 for 6,
    so neither deck found its engine. The builder needs room to choose on price, quality and collection."""
    out = []
    for st in narrow(cb, cmd.ci, plan)["steps"]:
        n = sum(1 for c in pool if matches(st["match"], c))
        need = max(2 * st["target"], 3)
        if n < need:
            out.append(f'Step "{st["label"]}" matches only {n} playable cards in these colors, for a target of '
                       f'{st["target"]}: the builder needs at least {need} to choose from. Widen it: prefer oracle tags '
                       f'(they catch every wording of an effect) over exact phrases, match on "type" or "types" alone when '
                       f'the step is about a card type, and drop tags the step does not need.')
    return out


def _union(a: dict, b: dict) -> dict:
    """One matcher that takes the cards of both. Limits only survive when both steps share them."""
    out = {"tags": sorted(set(a["tags"]) | set(b["tags"])), "oracle": sorted(set(a["oracle"]) | set(b["oracle"]))}
    for k in ("type", "type_not", "types", "max_mv", "min_mv", "min_power"):
        if k in a and a.get(k) == b.get(k):
            out[k] = a[k]
    if a.get("lands") or b.get("lands"):
        out["lands"] = True
    if a.get("cards") or b.get("cards"):
        out["cards"] = sorted(set(a.get("cards") or []) | set(b.get("cards") or []))
    return out


def merge_overlaps(cb, ci: str, plan: dict, share: float = 0.6) -> list[str]:
    """Eval round 3: plans kept splitting one job in two (discard vs. mill to fill the graveyard; two ways to
    untap Irulan). Two steps of the same kind whose playable cards are mostly the same become one."""
    pool = [c for c in cb.cards.values() if fits(c, ci) and c.rank and c.rank < 15000]
    merged = []
    i = 0
    while i < len(plan["steps"]):
        j = i + 1
        while j < len(plan["steps"]):
            a, b = plan["steps"][i], plan["steps"][j]
            ca = {c.oid for c in pool if matches(a["match"], c)}
            cb_ = {c.oid for c in pool if matches(b["match"], c)}
            if a["kind"] == b["kind"] and ca and cb_ and len(ca & cb_) >= share * max(len(ca), len(cb_)):
                a["match"] = _union(a["match"], b["match"])
                a["target"] = min(20, max(a["target"], b["target"]) + min(a["target"], b["target"]) // 2)
                a["weight"] = max(a["weight"], b["weight"])
                a["example"] = a.get("example") or b.get("example")
                merged.append(f"{b['label']} into {a['label']}")
                del plan["steps"][j]
            else:
                j += 1
        i += 1
    if merged:
        plan["merged_steps"] = merged
    return merged


def _clean_match(m: dict, known: set[str], dropped: list[str]) -> dict:
    m = m or {}
    tags = []
    for t in m.get("tags") or []:
        t = str(t).strip().lower()
        (tags if t in known and t not in TOO_BROAD else dropped).append(t)
    out = {"tags": tags, "oracle": [str(p).lower() for p in (m.get("oracle") or []) if str(p).strip()]}
    for k in ("type", "type_not"):
        if m.get(k):
            out[k] = str(m[k])
    if isinstance(m.get("types"), list) and m["types"]:
        out["types"] = [str(t) for t in m["types"]]
    for k in NUM_LIMITS:
        if isinstance(m.get(k), (int, float)) and not isinstance(m.get(k), bool):
            out[k] = m[k]
    if isinstance(m.get("keywords"), list) and m["keywords"]:
        out["keywords"] = [str(k).strip().lower() for k in m["keywords"] if str(k).strip()][:6]
    if m.get("lands"):
        out["lands"] = True
    if cards := [str(n).strip().lower() for n in (m.get("cards") or []) if str(n).strip()]:
        out["cards"] = cards[:12]
    return out


def _fit_example(m: dict, ex) -> list[str]:
    """Round 6: a step's own example card must pass its matcher (Ixhel's finisher step named Triumph of the Hordes,
    mana value 4, behind min_mv 5). Loosen only the numeric limits that shut it out; say what moved.
    A step about size (min_power / min_ratio) keeps its limits: The Gitrog's "cheap big saddlers" named Questing Beast,
    and loosening max_mv to 4 for it let in every 4-mana 4/4. There the example is dropped instead (returns None)."""
    if any(m.get(k) is not None and m.get(k) != [] for k in ("min_power", "max_power", "min_ratio", "min_toughness", "max_toughness", "keywords")):
        return None if not matches({**m, "tags": [], "oracle": [], "cards": []}, ex) else []
    moved = []
    if m.get("min_mv") is not None and ex.cmc < m["min_mv"]:
        moved.append(f"min_mv {m['min_mv']} -> {ex.cmc:g}"); m["min_mv"] = ex.cmc
    if m.get("max_mv") is not None and ex.cmc > m["max_mv"]:
        moved.append(f"max_mv {m['max_mv']} -> {ex.cmc:g}"); m["max_mv"] = ex.cmc
    if m.get("min_power") is not None and ex.power is not None and ex.power < m["min_power"]:
        moved.append(f"min_power {m['min_power']} -> {ex.power:g}"); m["min_power"] = ex.power
    return moved


def _empty(m: dict) -> bool:
    return not (m["tags"] or m["oracle"] or m.get("cards") or any(m.get(k) is not None and m.get(k) != [] for k in LIMITS))


EVADE_TAGS = {"gives-menace", "gives-unblockable", "prevent-blocker", "gives-flying", "gives-trample", "gives-evasion", "evasion"}
EVADE_PHRASES = ("can't block", "can't be blocked", "gains flying", "gains trample", "gains menace", "has menace", "has trample")
SELF_EVASION = ("trample", "flying", "menace", "can't be blocked", "shadow", "horsemanship")


def _commander_does(cmd, m: dict) -> bool:
    """A step whose whole job is getting past blockers, for a commander that already does that itself
    (The Gitrog has trample and haste: a "connect with The Gitrog" step only spends slots)."""
    tags, phrases = set(m.get("tags") or []), m.get("oracle") or []
    if not (tags or phrases) or m.get("cards"):
        return False
    if not (tags <= EVADE_TAGS and all(any(e in p for e in EVADE_PHRASES) for p in phrases)):
        return False
    keywords = [k.strip() for k in (cmd.text or "").lower().split("\n")[0].split(",")]  # the keyword line
    return any(k in SELF_EVASION for k in keywords)


def power_matters(cmd) -> bool:
    """Whether the commander's own rules text counts power (Ghalta's "total power", The Gitrog's "the sacrificed
    creature's power", Goreclaw's "power 4 or greater"). Reminder text aside."""
    return bool(re.search(r"\bpower\b", re.sub(r"\([^)]*\)", "", _norm_text(cmd))))


def validate(cb, raw: dict, known: set[str], cmd=None) -> dict:
    dropped: list[str] = []
    fixed: list[str] = []
    steps = []
    for s in raw.get("steps", [])[:4]:
        m = _clean_match(s.get("match"), known | set(cb.tag_label), dropped)
        if cmd is not None and m.get("min_ratio") is not None and not power_matters(cmd):
            # Power per mana value only matters in power-matters decks (Dec 23). Maelstrom Wanderer's "hasty
            # bombs" step asked for 0.9 and shut out Terror of the Peaks, a card cascade casts for free anyway.
            # min_power stays: Sygg's life bar and finishers like Abuelo's big fliers set it as a floor, not a rate.
            m.pop("min_ratio")
            fixed.append(f"{s.get('label', 'Step')}: min_ratio dropped ({cmd.name}'s text doesn't count power)")
        if _empty(m):
            continue
        need = re.sub(r"^(we )?need to\s+", "", str(s.get("need") or "").strip(), flags=re.I).rstrip(".")[:80]
        win = re.sub(r"^(we )?win with\s+", "", str(s.get("win") or "").strip(), flags=re.I).rstrip(".")[:60]
        ex = cb.find(str(s.get("example") or "")) if s.get("example") else None
        if ex:
            moved = _fit_example(m, ex)
            if moved is None:
                fixed.append(f"{s.get('label', 'Step')}: example {ex.name} dropped (too small for its cost)")
                ex = None
            else:
                fixed += [f"{s.get('label', 'Step')}: {x}" for x in moved]
        if cmd is not None and _commander_does(cmd, m):
            fixed.append(f"{s.get('label', 'Step')}: dropped ({cmd.name} already gets past blockers itself)")
            continue
        steps.append({"label": str(s.get("label", "Step"))[:60], "kind": kind_of(s), "why": str(s.get("why", ""))[:200], "need": need,
                      **({"win": win} if win else {}), "example": ex.name if ex else None,
                      "weight": max(0.3, min(1.5, float(s.get("weight", 1.0)))),
                      "target": max(1, min(20, int(s.get("target", 6)))), "match": m})
    if not steps:
        raise ValueError("Claude's plan had no usable steps")
    avoid = []
    for a in raw.get("avoid", [])[:3]:
        m = _clean_match(a.get("match"), known | set(cb.tag_label), dropped)
        if not _empty(m):
            avoid.append({"label": str(a.get("label", "Avoid"))[:60], "why": str(a.get("why", ""))[:200],
                          "penalty": max(0.3, min(2.0, float(a.get("penalty", 1.0)))), "match": m})
    aside = _set_aside(raw.get("set_aside"))
    theme = raw.get("theme") if raw.get("theme") in THEMES else None
    fcards, dropped_cards = [], []
    for n in (raw.get("fantasy_cards") or [])[:3]:
        c = cb.find(str(n))
        (fcards if c and c.name not in fcards else dropped_cards).append(c.name if c else str(n))
    combos = []
    for cmb in (raw.get("combos") or [])[:4]:
        names = [c.name for n in (cmb.get("cards") or [])[:6] if (c := cb.find(str(n)))]
        if len(names) >= 2:
            combos.append({"cards": names, "how": str(cmb.get("how", "")).strip()[:200]})
    fixed += apply_life_bar(cmd, {"steps": steps})
    fixed += apply_card_bars(cmd, {"steps": steps})
    steps.sort(key=lambda s: s["kind"] == "payoff")  # the order the deck plays: enablers in Claude's order, payoffs last
    return {"fantasy": str(raw.get("fantasy", "")).strip()[:140], "fantasy_cards": fcards,
            "line": str(raw.get("line", "")).strip()[:120], "summary": str(raw.get("summary", ""))[:600], "theme": theme,
            "posture": raw.get("posture") if raw.get("posture") in POSTURES else "midrange",
            "steps": steps, "avoid": avoid, "dropped_tags": sorted(set(dropped)), "dropped_cards": dropped_cards,
            **({"loosened": fixed} if fixed else {}), **({"combos": combos} if combos else {}),
            **({"set_aside": aside} if aside else {})}


def get(cb, cmd, redraft: bool = False, instruction: str | None = None, ps: dict | None = None) -> dict | None:
    """Cached plan, drafting one if missing (or when asked). None if Claude can't be reached.

    ps: a resolved playstyle (playstyle.resolve); its plan is stored apart from the commander's own.
    """
    plan = load(cmd.name, ps)
    if plan and not redraft and not instruction:
        return plan
    import swap

    lessons = list((plan or {}).get("lessons", []))
    if instruction:  # one sent again, after a lost answer say, counts once, as the latest
        lessons = [x for x in lessons if x != instruction.strip()] + [instruction.strip()]
    from common import UserError

    try:
        plan = draft(cb, cmd, lessons, ps)  # a rater's draft is counted there, against the prompt it asks (_count_attempt)
    except UserError:
        raise  # the daily cap, or the plan is being written by another request: said as it is
    except Exception as e:  # noqa: BLE001
        print(f"plan: couldn't draft for {cmd.name}: {e}", file=sys.stderr)
        return load(cmd.name, ps)
    # The draft took minutes: a note rated meanwhile put its lesson on the plan this one replaces.
    with swap.turn():
        meanwhile = [x for x in (load(cmd.name, ps) or {}).get("lessons", []) if x not in lessons]
        plan["lessons"] = [*plan.get("lessons", []), *meanwhile]
        save(cmd.name, plan, ps)
    return plan


# Who had Claude write which plan, and when (UTC): one line per plan a playgroup rater's request drafted. The site
# sets TRANSMUTE_PLAN_WHO (the rater's id) and TRANSMUTE_PLAN_CAP (plans a day) for their requests
# (src/app/api/brew/route.ts). The owner's plans aren't logged or capped.
PLAN_LOG = DATA / "plan-drafts.jsonl"


def plans_today(who: str) -> int:
    if not PLAN_LOG.exists():
        return 0
    today = datetime.now(timezone.utc).date().isoformat()
    n = 0
    for line in PLAN_LOG.read_text(errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        n += row.get("who") == who and str(row.get("at", "")).startswith(today)
    return n


def check_plan_cap(who: str):
    from common import UserError

    cap = int(os.environ.get("TRANSMUTE_PLAN_CAP") or 5)
    if plans_today(who) >= cap:
        raise UserError(f"You\u2019ve had Claude write {cap} new game plans today, which is the daily limit. "
                        "Commanders that already have a plan still build; new ones open again tomorrow (UTC).")


def log_plan(who: str, commander: str, ps=None):
    row = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "who": who, "commander": commander,
           "playstyle": _ps_key(ps)}
    append_row(PLAN_LOG, row, ensure_ascii=False)


def list_sig(cards: list) -> str:
    return hashlib.sha1("\n".join(sorted(c.name for c in cards)).encode()).hexdigest()[:12]


def for_list(cb, cmd, cards: list, key: str) -> dict | None:
    """The plan for a pasted deck, stored apart from the commander's own plan under `key`. Redrafted only when
    the list changes. None if Claude can't be reached (the caller falls back to the commander's plan)."""
    sig = list_sig(cards)
    plan = load(cmd.name, key)
    if plan and plan.get("list_sig") == sig:
        return plan
    import spellbook
    sb = spellbook.find(cmd.name.split(" + "), [c.name for c in cards])
    try:
        plan = draft(cb, cmd, [], deck_cards=cards, known_combos=(sb or {}).get("included"))
    except Exception as e:  # noqa: BLE001
        print(f"plan: couldn't draft from the list for {cmd.name}: {e}", file=sys.stderr)
        return None
    if sb is not None:  # Spellbook's combos are the record; Claude's own guesses stand in only when it can't be reached
        plan["combos"] = [{"cards": c["cards"], "how": c["how"], "spellbook": c["id"]} for c in sb["included"]
                          if all((x := cb.find(n)) and fits(x, cmd.ci) for n in c["cards"])][:8]
        plan["near_combos"] = sb["near"]
        plan["combo_source"] = "spellbook"
    plan["list_sig"] = sig
    save(cmd.name, plan, key)
    return plan


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    cb = cardbase.load()
    cmd = cb.find(args[0])
    plan = get(cb, cmd, redraft="--redraft" in sys.argv)
    print(json.dumps(plan, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
