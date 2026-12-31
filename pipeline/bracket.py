#!/usr/bin/env python3
"""A deck's estimated Commander bracket, read off its card list: the lowest bracket Wizards' rules allow it, and why.

The rules are the ones of Dec 14, 2026 (magic.wizards.com, "Commander Brackets Beta Update"):
  1 to 3 Game Changers, none of them fast mana                                    bracket 3
  a fast-mana Game Changer (Ancient Tomb), or 4 to 6 Game Changers                bracket 4
  a two-card combo, or more than one extra turn                                   bracket 4
  7 or more Game Changers, 4 or more fast-mana ones, or mass land denial          bracket 5
A deck with none of these is bracket 2: the lowest one the rules allow it. Bracket 1 is for decks built around a joke or a
theme, so it's never a guess of ours.

In brackets 2 and 3 the estimate may also say which end of the bracket the deck plays at (lean()): how cheap its cards are
and how much ramp it has, next to the 50 precons in the simulated-games field. The builder's own score isn't used: it says
how well a deck does its own plan, not how strong it is at a table (Dec 28).

A two-card combo counts when it never has to stop or wins on the spot, going by what Commander Spellbook says it makes
(ends_games()). Two cards that hit very hard together, or knock out one player, are synergy (Dec 28). Whether the
player meant to put a combo in isn't asked: it counts either way.

Combos come from Commander Spellbook (spellbook.py), asked once per list in a process of its own, so no page waits for
it: until the answer is in, the estimate says the combos aren't checked. Nothing here loads the card base or changes a
deck, and the builder doesn't read it.

Usage:
  python3 pipeline/bracket.py list      every saved deck's bracket and why
  python3 pipeline/bracket.py combos    look up the combos of every saved deck that has no answer yet
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA  # noqa: E402

RULES_DATE = "2026-12-14"
# Wizards' names since that update ("Core", "Upgraded", "Optimized" and "cEDH" are the old ones).
NAMES = {1: "Exhibition", 2: "Battlecruiser", 3: "Clash", 4: "High-Power", 5: "Unlimited"}
# Shortened from Wizards' chart of the same day; 3 is the owner's pick.
SUBTITLES = {1: "Thematic decks that trade power for flavor and novelty",
             2: "Low-pressure, proactive gameplay, with incremental win conditions",
             3: "Dynamic, splashy gameplay, with archetypal win conditions",
             4: "Explosive, powerful gameplay, with abrupt win conditions",
             5: "Fast, intricate gameplay, with thin margins for error"}

# How fast the 50 field precons are: a quarter, half and three quarters of them are at or under each number. Average mana
# value of the nonland cards, and nonland ramp cards. From pipeline/bracket_speed.py, Dec 30, 2026.
PRECON_MV = (3.31, 3.50, 3.69)
PRECON_RAMP = (9.25, 12.50, 15.00)


def _names(text: str) -> frozenset[str]:
    return frozenset(x.strip() for x in text.split(";"))


# Wizards' Game Changers, by its own five groups. drift() says when Scryfall's flags stop matching this list.
GAME_CHANGERS = {
    "disruption": _names(
        "Aura Shards; Braids, Cabal Minion; Cyclonic Rift; Drannith Magistrate; Farewell; Fierce Guardianship; Force of Will; "
        "Glacial Chasm; Grand Arbiter Augustin IV; Humility; Narset, Parter of Veils; Notion Thief; Opposition Agent; "
        "Orcish Bowmasters; Teferi's Protection; Tergrid, God of Fright; The Tabernacle at Pendrell Vale"),
    "tutors": _names(
        "Crop Rotation; Demonic Consultation; Demonic Tutor; Enlightened Tutor; Entomb; Gamble; Gifts Ungiven; Imperial Seal; "
        "Intuition; Mystical Tutor; Natural Order; Survival of the Fittest; Tainted Pact; Vampiric Tutor; Worldly Tutor"),
    "resource advantage": _names(
        "Bolas's Citadel; Field of the Dead; Griselbrand; Jeska's Will; Mana Drain; Necropotence; Rhystic Study; Seedborn Muse; "
        "Smothering Tithe; Sylvan Primordial; The One Ring"),
    "fast mana": _names(
        "Ancient Tomb; Chrome Mox; Gaea's Cradle; Gemstone Caverns; Grim Monolith; Lion's Eye Diamond; Mana Vault; "
        "Mishra's Workshop; Mox Amber; Mox Diamond; Mox Opal; Serra's Sanctum"),
    "combo pieces": _names("Ad Nauseam; Displacer Kitten; Thassa's Oracle; Underworld Breach"),
}
ALL_GAME_CHANGERS = frozenset().union(*GAME_CHANGERS.values())
FAST_MANA = GAME_CHANGERS["fast mana"]

# Cards that give their player an extra turn, read one by one (Dec 28, 2026). Not in here: the ones that give it to an
# opponent (Emrakul, the Promised End) or stop extra turns (Stranglehold).
EXTRA_TURN = _names(
    "Alchemist's Gambit; Alrund's Epiphany; Beacon of Tomorrows; Capture of Jingzhou; Chance for Glory; Emrakul, the Aeons Torn; "
    "Final Fortune; Gonti's Aether Heart; Ichormoon Gauntlet; Kang the Conqueror; Karn's Temporal Sundering; Last Chance; "
    "Lost Isle Calling; Magosi, the Waterveil; Mu Yanling; Nexus of Fate; Notorious Throng; Part the Waterveil; Plea for Power; "
    "Ral Zarek; Regenerations Restored; Rise of the Eldrazi; Savor the Moment; Search the City; Second Chance; Seedtime; "
    "Stitch in Time; Teferi, Master of Time; Teferi, Timebender; Temporal Extortion; Temporal Manipulation; Temporal Mastery; "
    "Temporal Trespass; The Legend of Kuruk; Time Walk; Time Warp; Timestream Navigator; Twice Upon a Time; Ugin's Nexus; "
    "Ultimecia, Time Sorceress; Walk the Aeons; Warrior's Oath; Wormfang Manta")
# These take more than one by themselves: two at once, or again and again. A planeswalker's last ability that might (Ral
# Zarek, Wizards' own example of an unclear case) counts as one.
EXTRA_TURNS = _names(
    "Expropriate; Lighthouse Chronologist; Magistrate's Scepter; Medomai the Ageless; Sage of Hours; "
    "Time Sieve; Time Stretch; Time Vault; Wanderwine Prophets")

# Mass land denial as Wizards defines it: it regularly destroys, exiles, bounces or keeps tapped four or more lands a
# player, or changes what they make. Read one by one (Dec 28, 2026); cards that hit three lands or one
# player's are out, and so is Balance's family, which only evens players out (Magus of the Balance is in a precon).
LAND_DENIAL = _names(
    "Acid Rain; Apocalypse; Armageddon; Back to Basics; Bearer of the Heavens; Bend or Break; Blood Moon; "
    "Boil; Boiling Seas; Boom // Bust; Cataclysm; Catastrophe; Choke; Cleansing; Contamination; Curse of Marit Lage; Death Cloud; "
    "Decree of Annihilation; Desolation Angel; Destructive Force; Devastating Dreams; Devastation; Dimensional Breach; Epicenter; "
    "Fall of the Thran; Flashfires; From the Ashes; Global Ruin; Harbinger of the Seas; Hokori, Dust Drinker; Impending Disaster; "
    "Infernal Darkness; Jokulhaups; Keldon Firebombers; Limited Resources; Magus of the Moon; Mana Breach; "
    "Mana Vortex; Mist of Stagnation; Myojin of Infinite Rage; Naked Singularity; Obliterate; Omen of Fire; "
    "Overburden; Quicksilver Fountain; Ravages of War; Razia's Purification; Reality Twist; Realm Razer; "
    "Rising Waters; Ritual of Subdual; Ruination; Soulscour; Stasis; Static Orb; Stench of Evil; Storm Cauldron; Sunder; "
    "Tectonic Break; Thoughts of Ruin; Tsunami; Upheaval; Urza's Sylex; Wave of Vitriol; Wildfire; Winter Moon; Winter Orb; "
    "Worldfire; Worldpurge; Worldslayer; Zhao, the Moon Slayer")

COMBOS = DATA / "cache" / "combos"  # Spellbook's answer for one exact list, one small file each
LOCK_STALE = 15 * 60
RETRY = 10 * 60  # after Spellbook couldn't be reached, leave it alone this long
RETRY_ONE = 3600  # and a list it had no answer for, this long, so one bad list doesn't hold up the rest
DOWN_AFTER = 3  # lists in a row without an answer: it's down, not the list
FRESH = 90 * 86400  # an answer older than this is asked for again: new cards bring new combos
PAUSE = 1.0  # between two lists: it's a free service


def _front(name: str) -> str:
    return name.split(" // ")[0].strip()


_BY_FRONT = {kind: {_front(n): n for n in names} for kind, names in (
    ("changer", ALL_GAME_CHANGERS), ("turn", EXTRA_TURN), ("turns", EXTRA_TURNS), ("denial", LAND_DENIAL))}


def _in(kind: str, names) -> list[str]:
    return sorted({_BY_FRONT[kind][_front(n)] for n in names if _front(n) in _BY_FRONT[kind]})


def _and(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else f"{', '.join(xs[:-1])} and {xs[-1]}"


def ends_games(combo: dict) -> list[str]:
    """What a combo makes that never has to stop ("Infinite combat phases") or wins on the spot ("Win the game"), in
    Commander Spellbook's words. Empty for the rest: "Near-infinite damage", "Target opponent loses the game" and the like."""
    return [m for m in combo.get("makes") or [] if m.lower().startswith("infinite ") or m.lower() == "win the game"]


def speed(cards: list[dict]) -> tuple[float, int] | None:
    """(average mana value, ramp cards) of a list's nonland cards, commander left out. None for a list with no such cards."""
    spells = [c for c in cards if "Land" not in (c.get("type") or "").split(" // ")[0] and c.get("cmc") is not None]
    if not spells:
        return None
    return sum(c["cmc"] for c in spells) / len(spells), sum("ramp" in (c.get("roles") or []) for c in spells)


def lean(low: int, pace: tuple[float, int] | None) -> str | None:
    """Which end of its bracket a deck may play at, "high" or "low", or None when its speed doesn't say. Both measures have
    to agree. Precons are bracket 2, so a bracket 3 deck no faster than the middle one is at its low end; there is
    nothing of bracket 3 to call one fast by."""
    if not pace or low not in (2, 3):
        return None
    mv, ramp = pace
    if low == 3:
        return "low" if mv >= PRECON_MV[1] and ramp <= PRECON_RAMP[1] else None
    return ("high" if mv < PRECON_MV[0] and ramp > PRECON_RAMP[2] else
            "low" if mv > PRECON_MV[2] and ramp < PRECON_RAMP[0] else None)


def estimate(names, combos: list[dict] | None = None, pace: tuple[float, int] | None = None) -> dict:
    """The bracket of a list (its commander among the names): the lowest one Wizards' rules allow it. combos: its two-card
    combos ({"cards", "makes", "id"}), None if they haven't been looked up. Only the ones that end games count. pace: speed().
    {"low", "name", "subtitle", "title", "lean", "line", "counts", "reasons", "combos_checked"}: counts are what the rules
    count, one row each ("n" is None for combos nobody has looked up); reasons are what puts it above bracket 2."""
    changers = _in("changer", names)
    fast = [n for n in changers if n in FAST_MANA]
    reasons: list[dict] = []

    def why(kind, at, short, text, cards):
        reasons.append({"kind": kind, "bracket": at, "short": short, "text": text, "cards": cards})

    if fast:
        why("fast_mana", 5 if len(fast) >= 4 else 4, f"fast mana ({_and(fast)})",
            "Only bracket 5 allows four or more fast-mana Game Changers." if len(fast) >= 4 else
            "Even one fast-mana Game Changer starts a deck at bracket 4. Sol Ring isn't one.", fast)
    n = len(changers)
    if n > len(fast) or n >= 7:  # when every one of them makes fast mana, the line above has said it all
        at, text = ((5, "Only bracket 5 allows seven or more Game Changers.") if n >= 7 else
                    (4, "Four to six Game Changers start a deck at bracket 4.") if n >= 4 else
                    (3, "One to three Game Changers start a deck at bracket 3."))
        why("game_changers", at, f"{n} Game Changer{'s' if n > 1 else ''}", text, changers)
    pairs, seen = [], set()
    for c in combos or []:
        key = frozenset(c["cards"])
        if key not in seen and (makes := ends_games(c)):
            seen.add(key)
            pairs.append({"cards": list(c["cards"]), "makes": makes[:3], "id": c.get("id")})
    if pairs:
        why("combo", 4, "two cards that together can loop forever or win on the spot" if len(pairs) == 1 else
            f"{len(pairs)} pairs of cards that can loop forever or win on the spot",
            "Two cards that together can loop forever or win on the spot start a deck at bracket 4.", sorted({x for p in pairs for x in p["cards"]}))
    many, one = _in("turns", names), _in("turn", names)
    if many or len(one) > 1:
        why("extra_turns", 4, "more than one extra turn", "More than one extra turn starts a deck at bracket 4.", sorted(many + one))
    if denial := _in("denial", names):
        why("land_denial", 5, "a way to destroy, return or shut off many lands at once", "Destroying, returning or shutting off many lands at once is only allowed in bracket 5.", denial)

    reasons.sort(key=lambda r: -r["bracket"])
    low = max((r["bracket"] for r in reasons), default=2)
    end = lean(low, pace)
    if low > 3:
        top = [r for r in reasons if r["bracket"] == low]
        both = {"fast_mana", "game_changers"} <= {r["kind"] for r in top}  # the fast-mana ones are among the Game Changers
        line = f"It has {_and([r['short'] for r in top if not (both and r['kind'] == 'fast_mana')])}."
    else:
        line = f"This deck has {n} Game Changer{'' if n == 1 else 's'}" + (
            f", but may play at the {end} end of Bracket {low}." if end else f" and should play like other Bracket {low} decks.")
    return {"low": low, "name": NAMES[low], "subtitle": SUBTITLES[low], "title": f"Bracket {low}", "lean": end, "line": line,
            "counts": [{"label": "Game Changers", "n": n, "cards": changers},
                       {"label": "Intentional Extra Turns", "n": len(many) + len(one), "cards": sorted(many + one)},
                       {"label": "Two-Card Combos", "n": None if combos is None else len(pairs), "combos": pairs},
                       {"label": "Mass Land Denial", "n": len(denial), "cards": denial}],
            "reasons": reasons, "combos_checked": combos is not None}


# ---- The combos of a list, looked up once ------------------------------------------------------------------------------

def _cards(deck: dict) -> tuple[list[str], list[str]]:
    """A deck's commanders and its other cards, by name."""
    commanders = ((deck.get("commander") or {}).get("name") or "").split(" + ")
    return commanders, [c["name"] for c in deck.get("cards") or []]


def _combo_file(commanders: list[str], cards: list[str]) -> Path:
    text = "\n".join([*sorted(commanders), "--", *sorted(set(cards) - set(commanders))])
    return COMBOS / f"{hashlib.sha1(text.encode()).hexdigest()[:16]}.json"


def saved_combos(commanders: list[str], cards: list[str]) -> list[dict] | None:
    """The two-card combos in this exact list, or None if nobody has asked yet."""
    try:
        return json.loads(_combo_file(commanders, cards).read_text())["combos"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _age(p: Path) -> float:
    try:
        return time.time() - p.stat().st_mtime
    except OSError:
        return float("inf")


def _due(commanders: list[str], cards: list[str]) -> bool:
    """Nobody has asked about this list, or not for a long time. One that just got no answer waits RETRY_ONE."""
    p = _combo_file(commanders, cards)
    if _age(p.with_suffix(".failed")) < RETRY_ONE:
        return False
    return saved_combos(commanders, cards) is None or _age(p) > FRESH


def look_up(commanders: list[str], cards: list[str], within: float | None = None) -> list[dict] | None:
    """Ask Commander Spellbook and keep the answer. None if it can't be reached. A combo that needs some third card
    (a sacrifice outlet, say) isn't a two-card one. within: seconds for the whole lookup, for a page that waits. Running
    out of those says nothing about the list, so it isn't marked as one with no answer."""
    import spellbook

    p = _combo_file(commanders, cards)
    got = spellbook.find(commanders, cards, every=True, within=within)
    if got is None:
        if within is not None:
            return None
        p.parent.mkdir(parents=True, exist_ok=True)
        p.with_suffix(".failed").touch()
        return None
    p.with_suffix(".failed").unlink(missing_ok=True)
    out = [{"cards": c["cards"], "makes": c["makes"], "id": c["id"]} for c in got["included"]
           if len(set(c["cards"])) == 2 and not c["needs"]]
    _write(p, {"at": time.strftime("%Y-%m-%d"), "combos": out})
    return out


def _write(p: Path, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    os.replace(tmp, p)


def _saved_decks():
    """(path, deck) of every saved deck, the other collections' too. Not the old versions kept in history/."""
    for p in sorted((DATA / "decks").rglob("*.json")):
        if "history" in p.relative_to(DATA / "decks").parts[:-1]:
            continue
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and (d.get("commander") or {}).get("name") and d.get("cards"):
            yield p, d


def check_all(log=print) -> int:
    """Look up every saved deck that has no answer yet, one process at a time. Returns how many it looked up."""
    COMBOS.mkdir(parents=True, exist_ok=True)
    lock, down = COMBOS / ".lock", COMBOS / ".down"
    if lock.exists() and _age(lock) > LOCK_STALE:
        lock.unlink(missing_ok=True)
    try:
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        return 0
    done = asked = missed = 0
    try:
        for p, d in _saved_decks():
            commanders, cards = _cards(d)
            if not _due(commanders, cards):
                continue
            if asked:
                time.sleep(PAUSE)
            asked += 1
            lock.touch()
            found = look_up(commanders, cards)
            if found is None:
                missed += 1
                log(f"bracket: {p.stem}: no answer from Commander Spellbook")
                if missed == DOWN_AFTER:
                    down.touch()
                    log("bracket: Commander Spellbook looks down; trying again later")
                    break
                continue
            missed = 0
            down.unlink(missing_ok=True)
            done += 1
            log(f"bracket: {p.stem}: {len(found)} two-card combo(s)")
    finally:
        lock.unlink(missing_ok=True)
    return done


def nudge():
    """Start the lookup on its own and return at once; never raises. Only for the site's own requests (src/lib/pipeline.ts
    sets TRANSMUTE_SITE): a check or a command line never reaches out by itself."""
    if os.environ.get("TRANSMUTE_SITE") != "1":
        return
    if _age(COMBOS / ".down") < RETRY:
        return
    try:
        subprocess.Popen([sys.executable, __file__, "combos"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass  # the next page load tries again


def of(deck: dict) -> dict:
    """A deck's bracket as the pages show it."""
    commanders, cards = _cards(deck)
    return estimate([*commanders, *cards], saved_combos(commanders, cards), speed(deck.get("cards") or []))


NOW = 5.0  # seconds a page waits for a new deck's combos
RETRY_NOW = 300  # after a miss, seconds before a page waits again


def look_now(deck: dict):
    """Look up a deck that isn't saved yet, while the reveal card waits: a few seconds at most, and nothing is lost if it
    fails. Like nudge(), only for the site's own requests.

    The lookup runs in a thread that's left behind when the time is up: a socket's own timeout starts again at every
    read, so a slow answer could hold the page far longer. After a miss, nobody waits again for a few minutes."""
    import threading

    slow = COMBOS / ".slow"
    try:
        commanders, cards = _cards(deck)
        if (os.environ.get("TRANSMUTE_SITE") != "1" or _age(COMBOS / ".down") < RETRY or _age(slow) < RETRY_NOW
                or not _due(commanders, cards)):
            return
        got = []

        def ask():
            try:
                got.append(look_up(commanders, cards, within=NOW))
            except Exception as e:  # noqa: BLE001
                print(f"bracket: lookup failed: {e!r}", file=sys.stderr)

        t = threading.Thread(target=ask, daemon=True)
        t.start()
        t.join(NOW)
        if not got or got[0] is None:
            COMBOS.mkdir(parents=True, exist_ok=True)
            slow.touch()
    except Exception as e:  # noqa: BLE001  the deck is built: never lose it over its combos
        print(f"bracket: lookup failed: {e!r}", file=sys.stderr)


def drift(cb) -> list[str]:
    """How Scryfall's Game Changer flags differ from the list above, in words. Empty when they match."""
    ours = {_front(n) for n in ALL_GAME_CHANGERS}
    flagged = {_front(c.name) for c in cb.cards.values() if c.game_changer}
    if not flagged:
        return []  # card data without the flag
    return ([f"Scryfall flags {n}, the list in bracket.py doesn't have it" for n in sorted(flagged - ours)]
            + [f"the list in bracket.py has {n}, Scryfall doesn't flag it" for n in sorted(ours - flagged)])


def main():
    if sys.argv[1:] == ["combos"]:
        print(f"{check_all()} deck(s) looked up")
    elif sys.argv[1:] == ["list"]:
        for p, d in _saved_decks():
            if p.parent == DATA / "decks":
                b = of(d)
                print(f"{p.stem}\t{b['title']}\t{b['line']}{'' if b['combos_checked'] else ' (combos not checked)'}\t"
                      + "; ".join(f"{r['kind']}: {', '.join(r['cards'])}" for r in b["reasons"]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
