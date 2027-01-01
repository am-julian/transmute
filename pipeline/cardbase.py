"""Join ManaBox collection + Scryfall Oracle Cards + Default Cards + Oracle Tags into one table.

Every Commander-legal card is included (owned or not) so the builders can suggest buys and
rank commanders. Result is cached at data/cache/cardbase.pkl and rebuilt when any input changes.

Usage: python3 pipeline/cardbase.py   (prints a short summary)
"""
from __future__ import annotations

import csv
import gzip
import json
import math
import os
import pickle
import re
import shutil
import sys
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from taxonomy import (  # noqa: E402
    COLOR_ORDER,
    NEEDS,
    NOISY_CONTAGIOUS,
    NOISY_PREFIXES,
    NOISY_SELF,
    ROLES,
    THEMES,
)

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SCRYFALL = DATA / "scryfall"
CACHE = DATA / "cache" / "cardbase.pkl"
COLLECTION = DATA / "collection.csv"
# The owner's id on everything they save: their ratings are data/evals/<id>.json. src/lib/access.ts reads the same setting. Changing it on a
# site that is in use hides what the owner saved under the old one.
OWNER = os.environ.get("OWNER_ID", "").strip() or "owner"
# Demo hack (round 6): cards treated as owned without touching the real ManaBox export. Same columns
# (Name is enough; Scryfall ID optional). Delete the file to undo.
DEMO_OWNED = DATA / "demo_owned.csv"


def _collection() -> tuple[str | None, Path]:
    """Whose collection this process reads. TRANSMUTE_COLLECTION is an id (data/collections/<id>.csv) or a
    CSV path; unset or OWNER is the owner's ManaBox export. Each collection has its own card cache, decks folder and
    Collection page; the demo hack only applies to the owner's."""
    v = os.environ.get("TRANSMUTE_COLLECTION", "").strip()
    if not v or v == OWNER:
        return None, COLLECTION
    if v.endswith(".csv") or "/" in v:
        return Path(v).resolve().stem, Path(v).resolve()
    if not re.fullmatch(r"[a-z0-9_-]{1,32}", v):
        raise SystemExit(f"Bad TRANSMUTE_COLLECTION: {v!r}")
    return v, DATA / "collections" / f"{v}.csv"


COLLECTION_ID, _path = _collection()
if COLLECTION_ID:
    COLLECTION = _path
    CACHE = DATA / "cache" / f"cardbase--{COLLECTION_ID}.pkl"
    DEMO_OWNED = DATA / "demo_owned--none.csv"
DECKS = DATA / "decks" / COLLECTION_ID if COLLECTION_ID else DATA / "decks"
COLLECTION_JSON = DATA / (f"collection--{COLLECTION_ID}.json" if COLLECTION_ID else "collection.json")
OVERRIDES = Path(__file__).resolve().parent / "overrides.csv"
CACHE_VERSION = 11  # 9: power; 10: toughness, keywords; 11: flavor and accent-free names
DRAW_REAL = frozenset({"repeatable-draw", "draw-engine", "burst-draw", "repeatable-card-advantage"})


@dataclass
class Card:
    oid: str
    name: str
    ci: str  # color identity in WUBRG order, "" for colorless
    type_line: str
    mana_cost: str
    cmc: float
    text: str
    rank: int | None  # edhrec_rank
    usd: float | None  # cheapest paper printing
    image: str | None
    set: str
    number: str
    layout: str
    is_land: bool  # front face is a land
    mdfc_land: bool  # a spell with a land back face (counts toward lands)
    basic: bool
    can_command: bool
    game_changer: bool
    tags: frozenset[str] = frozenset()  # direct, non-noisy
    rolled: frozenset[str] = frozenset()  # direct + ancestors
    roles: tuple[str, ...] = ()
    themes: dict[str, str] = field(default_factory=dict)  # theme -> "tight" | "broad"
    # ownership
    qty: int = 0
    binders: tuple[str, ...] = ()
    paid: float | None = None
    power: float | None = None  # printed power; None for * or non-creatures
    toughness: float | None = None  # printed toughness; None for * or non-creatures
    keywords: tuple[str, ...] = ()  # Scryfall's keyword list, lowercase ("flying", "haste", "landfall", "ward")
    own_set: str | None = None
    own_number: str | None = None
    own_image: str | None = None
    partners: tuple[str, ...] = ()  # a partner pair: both commanders' names (see CardBase.pair)

    @property
    def owned(self) -> bool:
        return self.qty > 0

    @property
    def trading_only(self) -> bool:
        return self.owned and all(b.lower() == "trading" for b in self.binders)


@dataclass
class CardBase:
    cards: dict[str, Card]
    by_name: dict[str, str]
    idf: dict[str, float]
    tag_label: dict[str, str]
    theme_slugs: dict[str, dict[str, set[str]]]
    group_slugs: dict[str, list[tuple[str, set[str]]]]
    untagged_owned: list[str]
    unmatched_rows: list[str]
    built_from: dict[str, str]
    role_family: frozenset[str] = frozenset()  # tags that describe a deck role, not a synergy
    printings: dict[str, dict] = field(default_factory=dict)  # owned Scryfall printing id -> details
    needs: list[dict] = field(default_factory=list)  # NEEDS rules with expanded slug sets

    def active_needs(self, cmd: "Card") -> list[dict]:
        return [r for r in self.needs if cmd.tags & r["when"]]

    def feed(self, rules: list[dict], c: "Card") -> tuple[float, str | None]:
        """How much card c feeds a commander's needs, and the strongest reason."""
        total, best, best_w = 0.0, None, 0.0
        for r in rules:
            hit = bool(c.tags & r["feeds"]) if r["feeds"] else False
            if not hit and (r.get("type") or r.get("type_not")):
                tl = c.type_line
                ok = (not r.get("type") or r["type"] in tl) and (not r.get("type_not") or r["type_not"] not in tl)
                ok = ok and not (r.get("nonland") and c.is_land) and not c.is_land
                if ok and r.get("type_tags"):
                    ok = bool(c.rolled & set(r["type_tags"]))
                hit = ok
            if hit:
                total += r["weight"]
                if r["weight"] > best_w:
                    best, best_w = r["label"], r["weight"]
        return total, best

    def owned(self):
        return (c for c in self.cards.values() if c.owned)

    def pair(self, a_name: str, b_name: str) -> Card | None:
        """Two partner commanders as one commander: the colors, rules text and tags of both. Its id is the
        first partner's; the builder puts the second partner in the deck as a forced card, so the list stays 100."""
        a, b = self.find(a_name), self.find(b_name)
        if not a or not b:
            return None
        from dataclasses import replace
        return replace(
            a, name=f"{a.name} + {b.name}", ci=color_key(a.ci + b.ci),
            type_line=f"{a.type_line} + {b.type_line}", cmc=max(a.cmc, b.cmc),
            text=f"{a.name}: {a.text}\n\n{b.name}: {b.text}",
            tags=a.tags | b.tags, rolled=a.rolled | b.rolled, roles=tuple(dict.fromkeys(a.roles + b.roles)),
            themes={**b.themes, **a.themes}, qty=min(a.qty, b.qty),
            usd=(a.usd or 0) + (b.usd or 0) or None, can_command=a.can_command and b.can_command and can_pair(a, b),
            partners=(a.name, b.name))

    def find(self, name: str) -> Card | None:
        if " + " in name:
            return self.pair(*[n.strip() for n in name.split(" + ", 1)])
        key = name.strip().lower()
        oid = self.by_name.get(key)
        if oid:
            return self.cards[oid]
        hits = [oid for n, oid in self.by_name.items() if n.startswith(key)]
        return self.cards[hits[0]] if len(hits) == 1 else None


_PARTNER = re.compile(r"\b(Partner(?:—|-| with )?[^(\n]*|Friends forever|Doctor's companion|Choose a Background)", re.I)


def partner_kind(c: Card) -> str | None:
    """'partner', 'partner—survivors', 'friends forever', 'background', ... or None."""
    if "Background" in c.type_line and "Legendary Enchantment" in c.type_line:
        return "is-background"
    m = _PARTNER.search(c.text or "")
    if not m:
        return None
    k = m.group(1).strip().lower().replace(" - ", "—")
    return "background" if k.startswith("choose a background") else k


def can_pair(a: Card, b: Card) -> bool:
    ka, kb = partner_kind(a), partner_kind(b)
    if not ka or not kb or a.oid == b.oid:
        return False
    if {ka, kb} == {"background", "is-background"}:
        return True
    if ka.startswith("partner with ") or kb.startswith("partner with "):
        return ka == f"partner with {b.name.lower()}" or kb == f"partner with {a.name.lower()}"
    return ka == kb  # plain Partner with plain Partner, Partner—Survivors with Partner—Survivors, ...



def color_key(ci) -> str:
    return "".join(c for c in COLOR_ORDER if c in ci)


def _num(v) -> float | None:
    try:
        f = float(v)
        return None if math.isnan(f) else f
    except (TypeError, ValueError):
        return None


def _stat(oc: dict, key: str) -> float | None:
    """Printed power or toughness of the front face (a "*" or "1+*" counts as unknown)."""
    faces = oc.get("card_faces") or []
    raw = oc.get(key, faces[0].get(key) if faces else None)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _power(oc: dict) -> float | None:
    return _stat(oc, "power")


def _jsonl(path: Path):
    with gzip.open(path, "rt") as fh:
        for line in fh:
            yield json.loads(line)


def _image(card: dict) -> str | None:
    if card.get("image_uris"):
        return card["image_uris"].get("normal")
    faces = card.get("card_faces") or []
    if faces and faces[0].get("image_uris"):
        return faces[0]["image_uris"].get("normal")
    return None


def _texts(card: dict) -> tuple[str, str]:
    faces = card.get("card_faces") or []
    if card.get("oracle_text") is not None or not faces:
        text = card.get("oracle_text") or ""
    else:
        text = "\n//\n".join(f.get("oracle_text") or "" for f in faces)
    cost = card.get("mana_cost") or (faces[0].get("mana_cost") if faces else "") or ""
    return text, cost


def _noisy(slug: str, contagious_only=False) -> bool:
    if slug.startswith(NOISY_PREFIXES) or "storyline" in slug:
        return True
    if slug in NOISY_CONTAGIOUS:
        return True
    return not contagious_only and slug in NOISY_SELF


def fold(name: str) -> str:
    """A name without accents: "võx" -> "vox", "lim-dûl" -> "lim-dul"."""
    return unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()


def seed_collection() -> bool:
    """First run: with no collection of your own yet, start from the sample. An existing one is never touched. The copy
    is gitignored, so a list uploaded over it can't be committed by accident (collection_check.py)."""
    sample = DATA / "collections" / "demo.csv"
    if COLLECTION_ID or COLLECTION.exists() or not sample.exists():
        return False
    tmp = COLLECTION.with_name(f".{COLLECTION.name}.{os.getpid()}.tmp")
    shutil.copyfile(sample, tmp)
    try:
        os.link(tmp, COLLECTION)  # all of it or nothing, and never over a list that was uploaded meanwhile
    except FileExistsError:
        return False
    finally:
        tmp.unlink(missing_ok=True)
    return True


def _inputs(collection: Path | None = None) -> dict[str, str]:
    out = {}
    for p in [*([collection] if collection else [COLLECTION, DEMO_OWNED]), OVERRIDES, *sorted(SCRYFALL.glob("*.jsonl.gz"))]:
        if p.exists():
            out[p.name] = f"{p.stat().st_mtime_ns}:{p.stat().st_size}"
    out["version"] = str(CACHE_VERSION)
    out["taxonomy"] = str((Path(__file__).resolve().parent / "taxonomy.py").stat().st_mtime_ns)
    return out


def for_deck(deck: dict, cb: CardBase | None = None) -> CardBase:
    """The cards to change this saved deck with: those of the collection it was built from ("collection": "R1"), or
    this process's own (`cb`, when it's loaded already) for a deck that names none. If that collection isn't here it
    refuses: with another binder, a card would be called owned, or to buy, for the wrong person."""
    label = str(deck.get("collection") or "").strip()
    cid, here = label.lower(), (COLLECTION_ID or OWNER).lower()
    if not cid or cid == here:
        return cb or load()
    path = DATA / "collections" / f"{cid}.csv"
    if not re.fullmatch(r"[a-z0-9_-]{1,32}", cid) or not path.exists():
        raise ValueError(f"This deck was built from {label}'s collection, which isn't available here, so there's no telling "
                         "which cards are owned. The deck wasn't changed.")
    return load(collection=path, cache=DATA / "cache" / f"cardbase--{cid}.pkl")


def load(rebuild: bool = False, collection: Path | None = None, cache: Path | None = None) -> CardBase:
    """This process's collection, or another one's CSV with its own cache (for_deck)."""
    if not collection:
        seed_collection()
    inputs, cache = _inputs(collection), cache or CACHE
    if cache.exists() and not rebuild:
        try:
            with open(cache, "rb") as fh:
                cb = pickle.load(fh)
            if getattr(cb, "built_from", None) == inputs:
                return cb
        except Exception:  # stale or incompatible cache: rebuild
            pass
    cb = build(inputs, collection)
    cache.parent.mkdir(parents=True, exist_ok=True)
    # Write then rename, so a build running alongside (the daily Scryfall refresh) never reads half a cache.
    tmp = cache.with_suffix(f".{os.getpid()}.part")
    with open(tmp, "wb") as fh:
        pickle.dump(cb, fh, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(cache)
    return cb


def on_hand() -> CardBase | None:
    """The saved card data, however old, or None: for a page that can do without it and mustn't wait for a build."""
    try:
        return pickle.loads(CACHE.read_bytes())
    except Exception:  # not there, or saved by other code
        return None


def _load_overrides() -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not OVERRIDES.exists():
        return out
    with open(OVERRIDES, newline="") as fh:
        for row in csv.DictReader(r for r in fh if not r.startswith("#")):
            name = (row.get("card") or "").strip().lower()
            if not name:
                continue
            o = out.setdefault(name, {"add_role": set(), "remove_role": set(), "add_tag": set()})
            for k in o:
                v = (row.get(k) or "").strip()
                if v:
                    o[k].add(v)
    return out


def build(inputs: dict[str, str], collection: Path | None = None) -> CardBase:
    log = lambda *a: print(*a, file=sys.stderr)  # noqa: E731
    log("cardbase: loading oracle tags")
    tags = list(_jsonl(SCRYFALL / "oracle-tags.jsonl.gz"))
    by_id = {t["id"]: t for t in tags}
    by_slug = {t["slug"]: t for t in tags}

    def poisoned(t) -> bool:
        if _noisy(t["slug"]):
            return True
        seen, stack = {t["id"]}, list(t.get("parent_ids") or [])
        while stack:
            pid = stack.pop()
            if pid in seen or pid not in by_id:
                continue
            seen.add(pid)
            if _noisy(by_id[pid]["slug"], contagious_only=True):
                return True
            stack.extend(by_id[pid].get("parent_ids") or [])
        return False

    clean = {t["slug"]: t for t in tags if not poisoned(t)}
    parents: dict[str, set[str]] = defaultdict(set)
    for t in clean.values():
        for pid in t.get("parent_ids") or []:
            if pid in by_id and by_id[pid]["slug"] in clean:
                parents[t["slug"]].add(by_id[pid]["slug"])

    anc_cache: dict[str, frozenset[str]] = {}

    def ancestors(slug: str) -> frozenset[str]:
        if slug in anc_cache:
            return anc_cache[slug]
        out, stack = set(), list(parents.get(slug, ()))
        while stack:
            s = stack.pop()
            if s not in out:
                out.add(s)
                stack.extend(parents.get(s, ()))
        anc_cache[slug] = frozenset(out)
        return anc_cache[slug]

    def expand(slugs, exclude=()) -> set[str]:
        def desc(slug):
            if slug not in by_slug:
                return set()
            out, stack, seen = set(), [by_slug[slug]], set()
            while stack:
                t = stack.pop()
                if t["id"] in seen:
                    continue
                seen.add(t["id"])
                out.add(t["slug"])
                stack.extend(by_id[c] for c in (t.get("child_ids") or []) if c in by_id)
            return out

        acc = set().union(*[desc(s) for s in slugs]) if slugs else set()
        ex = set().union(*[desc(s) for s in exclude]) if exclude else set()
        return acc - ex

    theme_slugs = {
        k: {"tight": expand(v["tight"], v["exclude"]), "broad": expand(v["broad"], v["exclude"])}
        for k, v in THEMES.items()
    }
    group_slugs = {k: [(label, expand(sl)) for label, sl in v["groups"]] for k, v in THEMES.items()}
    role_slugs = {k: expand(v["include"], v["exclude"]) for k, v in ROLES.items()}
    role_bans = {k: set().union(*[expand([b]) for b in v["ban_tags"]]) if v["ban_tags"] else set() for k, v in ROLES.items()}

    direct: dict[str, set[str]] = defaultdict(set)
    for slug, t in clean.items():
        for tg in t.get("taggings") or []:
            direct[tg["oracle_id"]].add(slug)
    overrides = _load_overrides()

    log("cardbase: loading collection")
    rows = list(csv.DictReader(open(collection or COLLECTION, newline="")))
    if not collection and DEMO_OWNED.exists():
        rows += list(csv.DictReader(open(DEMO_OWNED, newline="")))
    owned_ids = {r["Scryfall ID"] for r in rows if r.get("Scryfall ID")}

    log("cardbase: scanning default cards (printings)")
    min_usd: dict[str, float] = {}
    printing: dict[str, dict] = {}
    flavor_names: dict[str, str] = {}  # a printing's own name (Star Trek, Marvel, Secret Lair) -> the card
    for card in _jsonl(SCRYFALL / "default-cards.jsonl.gz"):
        oid = card.get("oracle_id") or (card.get("card_faces") or [{}])[0].get("oracle_id")
        if not oid:
            continue
        for fn in [card.get("flavor_name"), *(f.get("flavor_name") for f in card.get("card_faces") or [])]:
            if fn:
                flavor_names.setdefault(fn.lower(), oid)
        if card["id"] in owned_ids:
            pz = card.get("prices") or {}
            large = (card.get("image_uris") or {}).get("large") or \
                ((card.get("card_faces") or [{}])[0].get("image_uris") or {}).get("large")
            printing[card["id"]] = {"oid": oid, "set": card.get("set", "").upper(), "number": card.get("collector_number", ""),
                                    "image": _image(card), "image_large": large, "set_name": card.get("set_name", ""),
                                    "rarity": card.get("rarity", ""), "usd": _num(pz.get("usd")),
                                    "usd_foil": _num(pz.get("usd_foil")) or _num(pz.get("usd_etched"))}
        if "paper" in (card.get("games") or []):
            p = card.get("prices") or {}
            usd = _num(p.get("usd")) or _num(p.get("usd_foil")) or _num(p.get("usd_etched"))
            if usd is not None and (oid not in min_usd or usd < min_usd[oid]):
                min_usd[oid] = usd

    log("cardbase: loading oracle cards")
    cards: dict[str, Card] = {}
    for oc in _jsonl(SCRYFALL / "oracle-cards.jsonl.gz"):
        oid = oc.get("oracle_id")
        if not oid or (oc.get("legalities") or {}).get("commander") != "legal":
            continue
        if oc.get("layout") in {"token", "double_faced_token", "emblem", "art_series", "planar", "scheme", "vanguard"}:
            continue
        text, cost = _texts(oc)
        type_line = oc.get("type_line") or ""
        faces = oc.get("card_faces") or []
        front_type = faces[0].get("type_line", type_line) if faces else type_line
        back_land = len(faces) > 1 and "Land" in (faces[1].get("type_line") or "")
        is_land = "Land" in front_type
        lower = text.lower()
        can_command = ("Legendary" in front_type and "Creature" in front_type) or "can be your commander" in lower
        if "Legendary" in front_type and "Spacecraft" in front_type:
            can_command = can_command or "can be your commander" in lower
        dtags = frozenset(direct.get(oid, ()))
        ov = overrides.get(oc["name"].lower()) or {}
        if ov.get("add_tag"):
            dtags = dtags | frozenset(ov["add_tag"])
        rolled = frozenset(dtags.union(*[ancestors(s) for s in dtags])) if dtags else frozenset()
        roles: list[str] = []
        if not is_land:
            for role in ROLES:
                if dtags & role_slugs[role] and not (dtags & role_bans[role]):
                    roles.append(role)
            # A rock or land-fetcher that draws once when you sacrifice it (Mind Stone, Commander's Sphere,
            # Solemn) is ramp, not a card-draw slot: draw only counts if it draws repeatedly or in a burst.
            if "ramp" in roles and "draw" in roles and not (rolled & DRAW_REAL):
                roles.remove("draw")
        for r in ov.get("remove_role", ()):
            if r in roles:
                roles.remove(r)
        for r in ov.get("add_role", ()):
            if r not in roles and r in ROLES:
                roles.append(r)
        basic = "Basic" in type_line and "Land" in type_line
        themes = {}
        for th, sl in theme_slugs.items():
            if basic and THEMES[th]["exclude_basics"]:
                continue
            if dtags & sl["tight"]:
                themes[th] = "tight"
            elif dtags & sl["broad"]:
                themes[th] = "broad"
            elif THEMES[th].get("broad_type") and THEMES[th]["broad_type"] in front_type and not is_land:
                themes[th] = "broad"
        cards[oid] = Card(
            oid=oid,
            name=oc["name"],
            ci=color_key(oc.get("color_identity") or []),
            type_line=type_line,
            mana_cost=cost,
            cmc=float(oc.get("cmc") or 0),
            power=_power(oc),
            toughness=_stat(oc, "toughness"),
            keywords=tuple(sorted({str(k).lower() for k in oc.get("keywords") or []})),
            text=text,
            rank=oc.get("edhrec_rank"),
            usd=min_usd.get(oid, _num((oc.get("prices") or {}).get("usd"))),
            image=_image(oc),
            set=(oc.get("set") or "").upper(),
            number=oc.get("collector_number") or "",
            layout=oc.get("layout") or "",
            is_land=is_land,
            mdfc_land=(not is_land) and back_land,
            basic=basic,
            can_command=can_command,
            game_changer=bool(oc.get("game_changer")),
            tags=dtags,
            rolled=rolled,
            roles=tuple(r for r in ["ramp", "wipe", "removal", "draw", "protection"] if r in roles),
            themes=themes,
        )

    by_name: dict[str, str] = {}
    for c in cards.values():
        by_name.setdefault(c.name.lower(), c.oid)
        if " // " in c.name:
            by_name.setdefault(c.name.split(" // ")[0].lower(), c.oid)
    for c in list(cards.values()):  # "Vox" for "Võx": pasted lists often lose accents
        for n in {c.name.lower(), c.name.split(" // ")[0].lower()}:
            by_name.setdefault(fold(n), c.oid)
    for fn, oid in flavor_names.items():
        if oid in cards:
            by_name.setdefault(fn, oid)

    log("cardbase: joining collection")
    unmatched = []
    paid: dict[str, list[float]] = defaultdict(list)
    binders: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        pr = printing.get(r.get("Scryfall ID", ""))
        oid = pr["oid"] if pr else by_name.get(r["Name"].lower())
        if not oid or oid not in cards:
            unmatched.append(r["Name"])
            continue
        c = cards[oid]
        c.qty += int(r.get("Quantity") or 1)
        binders[oid].add(r.get("Binder Name") or "")
        p = _num(r.get("Purchase price"))
        if p is not None:
            paid[oid].append(p)
        if pr and c.own_set is None:
            c.own_set, c.own_number, c.own_image = pr["set"], pr["number"], pr["image"]
    for oid, bs in binders.items():
        cards[oid].binders = tuple(sorted(bs))
        cards[oid].paid = max(paid[oid]) if paid[oid] else None

    # IDF over rolled tags across legal cards: rare shared tags mean real synergy.
    df: dict[str, int] = defaultdict(int)
    for c in cards.values():
        for s in c.rolled:
            df[s] += 1
    n = len(cards)
    idf = {s: math.log(n / d) for s, d in df.items()}

    untagged = sorted(c.name for c in cards.values() if c.owned and not c.tags and not c.basic)
    labels = {s: (t.get("label") or s) for s, t in clean.items()}
    log(f"cardbase: {n} legal cards, {sum(1 for c in cards.values() if c.owned)} owned, "
        f"{len(set(unmatched))} unmatched names, {len(untagged)} owned cards with no tags")
    roots = ["removal", "tutor", "ramp", "mana-producer", "draw", "card-advantage", "protection", "counterspell",
             "sweeper", "cost-reducer", "extra-land", "mill-opponent"]
    theme_any = set().union(*[v["tight"] | v["broad"] for v in theme_slugs.values()])
    role_family = frozenset(expand(roots) - theme_any)
    needs = [{**r, "when": expand(r["when"]), "feeds": expand(r.get("feeds", []))} for r in NEEDS]
    return CardBase(cards, by_name, idf, labels, theme_slugs, group_slugs, untagged, sorted(set(unmatched)), inputs,
                    role_family, printing, needs)


if __name__ == "__main__":
    import cardbase as _self  # pickle the classes under their module name, not __main__

    cb = _self.load(rebuild="--rebuild" in sys.argv)
    for name in ["Sol Ring", "Arcane Signet", "Path to Exile", "Swords to Plowshares", "Brainstorm", "Ponder",
                 "Toxic Deluge", "Eternal Witness", "Meren of Clan Nel Toth", "Julian Bashir, Frontier Doctor"]:
        c = cb.find(name)
        if c:
            print(f"{c.name:34} ci={c.ci or 'C':5} rank={c.rank} ${c.usd} own={c.qty} roles={c.roles} themes={c.themes}")
    print("unmatched:", cb.unmatched_rows[:10])
    print("untagged owned:", len(cb.untagged_owned), cb.untagged_owned[:10])
