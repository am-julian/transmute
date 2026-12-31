#!/usr/bin/env python3
"""The commanders that lead the most decks: the list explore.py picks from (Dec 24, 2026).

Until then it took the commanders whose cards are played most in any deck (Scryfall's edhrec_rank), so Ragavan was #2 and
Ms. Bumbleflower wasn't in it. EDHREC's own ranking by decks led may not be copied (its terms: no copies, no automated
queries), so the list comes from Playgroup.gg's public API, whose statistics may be reused with credit and a link (CC BY
4.0, playgroup.gg/legal). What is counted, exactly: `pilot_count`, "distinct owners of an unarchived deck with this
commander". So: players who keep a deck led by it on Playgroup.gg. Not games played (what their "most played" page ranks by).

Asked for once, when the lab first needs it (about 55 small requests, one a second), checked, and saved to
data/sims/explore/leaders.json with its date. From then on that file is the list, and the site isn't asked again. A list
that looks wrong (problems) isn't used: it is kept in leaders-rejected.json with the reason. After a failure the next try is
an hour later. Without a list explore.py waits, see explore.LIST_BY.

Usage: python3 pipeline/leaders.py            what the list holds, or why there is none (asks for it if there is none)
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request

import sim

URL = "https://playgroup.gg/api/public/v1/commanders?limit=100&page={}"
SOURCE = {"source": "Playgroup.gg", "link": "https://playgroup.gg/commanders", "license": "CC BY 4.0",
          "counts": "players who own an unarchived deck led by this commander (pilot_count)"}
FILE, REJECTED = sim.EXPLORE / "leaders.json", sim.EXPLORE / "leaders-rejected.json"
PAGES = 120            # more than it has (54 in Dec 2026): a list without end is an error
PAUSE = 1.1            # seconds between requests: 60 a minute are allowed
TIMEOUT = 30
TRIES = 4              # times one page is asked for before the whole try fails
LONGEST = 300          # seconds the whole list may take: the games wait for this build
AGAIN = 3600           # seconds after a failure before the next try
KEEP = 1000            # commanders saved
# A list is used only if it looks right:
WHOLE = 4000           # commanders the site must give (about 5,400 in Dec 2026): it doesn't sort them, so part of the list isn't the top of it
KNOWN = ("Y'shtola, Night's Blessed", "Edgar Markov", "The Ur-Dragon", "Ms. Bumbleflower")  # favourites everywhere: all but one ...
HIGH = 100             # ... must be this high
FEWEST = 10            # players behind the last place we pick from
USABLE = 0.8           # share of the places we pick from that are commanders we know


def ask(url: str) -> list[dict]:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "transmute-deckbuilder"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.load(r)


def everyone() -> list[dict]:
    """Every commander the site has, or an error: half a list is no list."""
    out: dict[int, dict] = {}
    start = time.time()
    for page in range(1, PAGES + 1):
        for left in reversed(range(TRIES)):
            if time.time() - start > LONGEST:
                raise TimeoutError(f"{LONGEST} seconds are up at page {page}")
            try:
                got = ask(URL.format(page))
                break
            except Exception as e:  # noqa: BLE001  (a busy moment, or a limit: its Retry-After says how long)
                if not left or getattr(e, "code", 0) in (401, 403, 404):
                    raise
                wait = str((getattr(e, "headers", None) or {}).get("Retry-After") or "")
                time.sleep(min(60, int(wait) if wait.isdigit() else 5 * (TRIES - left)) if PAUSE else 0)
        if not isinstance(got, list):
            raise ValueError(f"page {page} isn't a list")
        if not got:
            return list(out.values())
        out |= {x["id"]: {**x, "pilot_count": int(x.get("pilot_count") or 0)} for x in got if isinstance(x, dict) and x.get("id") is not None and x.get("name")}
        time.sleep(PAUSE)
    raise ValueError(f"no end after {PAGES} pages")


def key(name: str) -> str:
    """A name to compare by: no accents, apostrophes of any kind, punctuation or capitals, and & is and."""
    from cardbase import fold

    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"['’‘`´]", "", fold(re.sub(r"[’‘`´]", "'", name)).lower()).replace("&", " and ")).strip()


def ranked(raw: list[dict], cb) -> list[dict]:
    """Most players first (then most games, then the name): place, players, games, and the card it is. `card` is None for a
    pair, a card that can't lead a deck here, or a name we don't know."""
    whole, front, any_card = {}, {}, set()
    for c in cb.cards.values():
        if c.partners:
            continue
        any_card |= {key(c.name), key(c.name.split(" // ")[0])}
        if c.can_command:
            whole[key(c.name)] = front[key(c.name.split(" // ")[0])] = c.name
    out, seen = [], set()
    for x in sorted(raw, key=lambda x: (-x["pilot_count"], -int(x.get("game_played_count") or 0), x["name"])):
        name = x["name"].strip()
        cut = r"\s*(?://|/|\+)\s*" if re.search(r"[/+]", name) else r"\s+(?:&|and)\s+"
        parts = [key(p) for p in re.split(cut, name) if key(p)]
        card = whole.get(key(name)) or front.get(key(name))
        # Two cards: partners, or a commander with a Background.
        pair = not card and len(parts) > 1 and all(p in any_card for p in parts)
        if not card and not pair and "/" in name and " // " in (face := front.get(parts[0] if parts else "") or ""):
            card = face  # a two-faced card whose back we know by another name. A one-faced card and a stranger is no commander alone
        if card and card in seen:  # the same commander twice (two printings, say): its bigger entry counts
            continue
        seen.add(card)
        out.append({"place": len(out) + 1, "name": name, "card": card, "players": x["pilot_count"], "games": int(x.get("game_played_count") or 0),
                    "page": x.get("playgroup_url"), **({"pair": True} if pair else {})})
    return out


def problems(rows: list[dict], places: int) -> list[str]:
    """Why this list can't be right, or nothing. `places` is how many of them we pick from."""
    out = []
    if len(rows) < places:
        return [f"only {len(rows)} commanders"]
    top = {r["card"] for r in rows[:HIGH]}
    if len(low := [k for k in KNOWN if k not in top]) > 1:
        out.append(f"not in the first {HIGH}: {', '.join(low)}")
    if rows[places - 1]["players"] < FEWEST:
        out.append(f"place {places} rests on {rows[places - 1]['players']} players")
    if (n := sum(bool(r["card"]) for r in rows[:places])) < USABLE * places:
        out.append(f"only {n} of the first {places} are commanders we know")
    return out


def read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):  # not there, or damaged: as good as none
        return None


def load() -> dict | None:
    got = read(FILE)
    return got if isinstance(got, dict) and got.get("commanders") else None


def failed() -> dict | None:
    """The last try, if it brought no list: {at, why}."""
    got = read(REJECTED)
    return got if isinstance(got, dict) and got.get("why") and not load() else None


def get(cb, places: int, log=print) -> dict | None:
    """The saved list, else a new one from the site, else None (see failed)."""
    if got := load():
        return got
    last = failed()
    if last and time.time() - last.get("at", 0) < AGAIN:
        return None
    rows: list[dict] = []
    try:
        raw = everyone()
        rows = ranked(raw, cb)
        why = "; ".join(([f"only {len(raw)} commanders came"] if len(raw) < WHOLE else []) + problems(rows, places))
    except Exception as e:  # noqa: BLE001  (whatever it is, the games go on)
        why = f"{type(e).__name__}: {e}"[:300]
    found = {**SOURCE, "asked": time.strftime("%Y-%m-%d", time.gmtime()), "commanders": rows[:KEEP]}
    path, text = (REJECTED, {"at": round(time.time()), "why": why, **found}) if why else (FILE, found)
    if got := load():  # someone else saved it meanwhile: the first one stays
        return got
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(text, indent=0, ensure_ascii=False) + "\n")
    os.replace(tmp, path)
    log(f"leaders: no list of the commanders that lead the most decks: {why}" if why else
        f"leaders: saved the commanders that lead the most decks ({len(rows)} on {SOURCE['source']}, the first {len(found['commanders'])} kept)")
    return None if why else found


if __name__ == "__main__":
    import cardbase
    import explore

    got = get(cardbase.load(), explore.POOL)
    if not got:
        sys.exit(f"No list: {failed()['why']}")
    first = got["commanders"][:explore.POOL]
    print(f"{got['source']}, {got['asked']}: {len(got['commanders'])} commanders. Of the first {len(first)}, {sum(bool(r.get('pair')) for r in first)} are pairs and "
          f"{sum(not r['card'] and not r.get('pair') for r in first)} aren't commanders we know. Last place: {first[-1]['players']} players.")
    for r in first[:20]:
        print(f"  {r['place']:>3} {r['name']:<45} {r['players']}")
