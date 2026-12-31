#!/usr/bin/env python3
"""How good is this deck? Scores the 100 that was built, not the binder it came from.

  score = 70% plan     does the deck execute its game plan? Per step: the quality of the deck's best
                       `target` cards for that step next to the best `target` cards that exist in these
                       colors. Steps combine as a weighted geometric mean, so one weak link in the chain
                       drags the whole plan down instead of being averaged away.
        + 15% staples  the same comparison for ramp, draw, removal, wipes and protection.
        + 15% mana     land count, curve (average mana value, early plays, top end) and colored sources.

Quality is EDHREC popularity (common.quality). Because every comparison is against the best cards that
exist for the same job in the same colors, a deck can only score high by holding the cards people
actually play for that job, and buying a better card moves the score.

Usage: python3 pipeline/deckscore.py <deck-slug>
"""
from __future__ import annotations

import math
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan as plans  # noqa: E402
from common import fits, quality  # noqa: E402
from taxonomy import COLOR_ORDER, DEFAULT_TARGETS, ROLE_ORDER, ROLES  # noqa: E402

PLAYABLE_RANK = 15000  # "the best cards that exist" are drawn from cards people actually play
PARTS = {"plan": 0.7, "staples": 0.15, "mana": 0.15}
ROLE_WEIGHT = {"ramp": 1.2, "draw": 1.2, "removal": 1.0, "wipe": 0.6, "protection": 0.6}
GRADES = [(95, "Tuned"), (88, "Strong"), (78, "Solid"), (65, "Playable"), (0, "Rough")]  # of the best buildable deck (optimize.ceiling)
FLOOR = 0.05
QPOW = 2
# A tutor is a second copy of the best card it can find in the deck, a bit worse for the card and mana it costs.
TUTOR_EFF = 0.8
_COLOR_WORD = {"white": "W", "blue": "U", "black": "B", "red": "R", "green": "G"}


def tutor_scope(c):
    """What a tutor can fetch, from its Oracle tags: a test on a card, or None if it's no tutor (or fetches only lands).
    tutor-card is anything (Demonic Tutor); tutor-creature-green a green creature (Summoner's Pact); tutor-creature-elf an
    Elf; tutor-artifact / -enchantment / -instant / -sorcery by type (Enlightened, Mystical). Mana-value limits are not
    modelled."""
    if c.is_land:
        return None
    tags = [t for t in c.tags if t.startswith("tutor-") and not t.startswith(("tutor-to-", "tutor-land", "tutor-mv"))]
    if not tags:
        return None
    if "tutor-card" in tags:
        return lambda d: not d.is_land
    tests = []
    for t in tags:
        parts = t.split("-")[1:]
        kind = parts[0]
        if kind not in ("creature", "artifact", "enchantment", "instant", "sorcery", "planeswalker", "battle"):
            continue
        word = kind.capitalize()
        sub = parts[1] if len(parts) > 1 else None
        if sub in _COLOR_WORD:
            tests.append(lambda d, w=word, col=_COLOR_WORD[sub]: w in d.type_line and col in (d.ci or ""))
        elif sub and kind == "creature" and sub.isalpha() and sub not in ("legendary", "power", "toughness", "flying", "vanilla", "colorless"):
            tests.append(lambda d, w=sub.capitalize(): "Creature" in d.type_line and w in d.type_line)
        else:
            tests.append(lambda d, w=word: w in d.type_line)
    return (lambda d: not d.is_land and any(t(d) for t in tests)) if tests else None


FIT_FIRST = os.environ.get("TRANSMUTE_FIT_FIRST", "1") == "1"
FIT_BASE = {0: 0.0, 1: 0.25, 2: 0.6, 3: 1.0}  # a step is only "full" when it is full of cards rated 3
FIT_BASE_UNRATED = 0.3
FIT_BASE_LAND = 0.6  # lands aren't rated: a land with a job counts like a good fit


# A plan step's target is what it needs, not where it stops: each card past it still counts, half as much as the one
# before (Dec 24: The Gitrog's eighth land payoff, Field of the Dead, earned nothing and lost to a Swamp), scaled
# by quality. The scale runs from a spell Claude hasn't read (nothing: Omnath's Crash Through only matched the tags; a very
# big one can earn a sliver in a power-per-mana step, and an unread land with the job earns some) up to
# the step's best cards in print (full credit). Blind tests, Dec 24: this beat stopping at the target 48 of 48 (8 decks).
# With no ratings, scaling by popularity made worse decks (lost 45 of 48), so there a target still caps. Counting past the
# staple roles' targets (ramp, wipes...) too was no better on rated decks (22 of 48), so those still cap as well.
PAST_TARGET = 0.5


def past_credit(b: dict, v: float) -> float:
    """What a card of quality v is worth to a bucket that has its target, before the halving."""
    zero = b.get("zero")  # the quality that earns nothing; None: nothing past the target counts
    best = b["ideal"] / b["n"]
    if zero is None or best <= zero:
        return 0.0
    return v * max(0.0, min(1.0, (v - zero) / (best - zero)))


def step_fill(b: dict, qs: list[float]) -> tuple[float, float]:
    """(fill 0-1 of the target, credit past it) for one bucket's card qualities, best first."""
    if not b["ideal"]:
        return 1.0, 0.0
    past = sum(past_credit(b, v) * PAST_TARGET ** k for k, v in enumerate(qs[b["n"]:], 1))
    return min(1.0, sum(qs[: b["n"]]) / b["ideal"]), past / b["ideal"]


def q(rank) -> float:
    return quality(rank) ** QPOW


def grade(score: int) -> str:
    return next(g for lo, g in GRADES if score >= lo)


class Scorer:
    """Scores card lists for one commander and plan. Bucket membership, per-card features and the
    'best that exists' ideals are computed once, so the optimizer can score thousands of trial decks.

    ceiling: the raw score of the best deck the optimizer can build with every card in print
    (optimize.ceiling). Shown scores are raw / ceiling, so 100 = that deck. None = show raw."""

    def __init__(self, cb, cmd, plan: dict | None, exclude: set[str] | None = None, ratings: dict | None = None):
        """ratings: cardfit.load() (name -> (fit, steps)). A rated card's quality is scaled by its fit and it
        belongs to the plan steps Claude named; fit 0 is left out entirely."""
        self.cb, self.cmd, self.plan = cb, cmd, plan
        self.ratings = ratings or {}
        self.ceiling: float | None = None
        self.past_target = True  # saved with the score, so a deck keeps the rule its ceiling was made with
        self.offset = 0.0  # keeps a saved deck on the scale it was saved with (adds._context)
        self.steps = (plan or {}).get("steps") or []
        self.buckets: list[dict] = []
        rt = self.ratings
        for i, s in enumerate(self.steps):
            m = s["match"]
            # A size step ("cheap big bodies") is arithmetic, not judgment: its rule decides membership, whatever the
            # card-fit rater said (it counted The Gitrog's Questing Beast, a 4-mana 4/4, and left out Topiary Stomper).
            sized = m.get("min_power") is not None or m.get("min_ratio") is not None
            self.buckets.append({"key": f"step{i}", "part": "plan", "label": s["label"], "kind": plans.kind_of(s),
                                 "n": max(1, int(s["target"])), "w": float(s.get("weight", 1.0)),
                                 "scale": (lambda c, r=m["min_ratio"]: max(1.0, min(2.0, (c.power or 0) / max(c.cmc, 1) / r)))
                                 if m.get("min_ratio") else None,
                                 "test": lambda c, m=m, i=i, sized=sized: plans.matches(m, c) if sized or c.name not in rt
                                 else (i in rt[c.name][1])})
        for r in ROLE_ORDER:
            if not plans.role_targets(plan)[r][0]:
                continue  # a posture can cut a role to zero (aggro wants no wipes): no bucket, no score for it
            self.buckets.append({"key": r, "part": "staples", "label": ROLES[r]["label"], "kind": "role",
                                 "n": plans.role_targets(plan)[r][0], "w": ROLE_WEIGHT[r],
                                 "test": lambda c, r=r: r in (land_roles(c) if c.is_land else c.roles)})
        self.way = plans.WAY or {}  # another way to build that the sim lab is trying (split.py), or nothing
        if want := self.way.get("want"):
            self.buckets.append({"key": want["key"], "part": "staples", "label": want["label"], "kind": "role", "n": want["n"], "w": want["w"],
                                 "test": want["test"]})
        self.playable = [c for c in cb.cards.values() if not c.basic and c.rank and c.rank < PLAYABLE_RANK
                         and fits(c, cmd.ci) and c.oid != cmd.oid and c.name.lower() not in (exclude or ())
                         and self.fit_mult(c) > 0]
        for b in self.buckets:
            b["zero"] = FIT_BASE_UNRATED if b["part"] == "plan" and self.ratings and FIT_FIRST else None
            best = sorted((self.value(c) * self.scale(b, c) for c in self.playable if b["test"](c)), reverse=True)[: b["n"]]
            # Pad when fewer than n exist, so a niche step can still fill with what there is.
            b["ideal"] = sum(best) + 0.01 * (b["n"] - len(best)) if best else b["n"] * 0.01
        self._plan_idx = [i for i, b in enumerate(self.buckets) if b["part"] == "plan"]
        self._role_idx = [i for i, b in enumerate(self.buckets) if b["part"] == "staples"]
        self._member: dict[str, tuple[int, ...]] = {}
        self._feat: dict[str, tuple] = {}
        self._scope: dict[str, object] = {}
        self._reach: dict[tuple[str, str], bool] = {}

    def scope(self, c):
        if c.oid not in self._scope:
            self._scope[c.oid] = tutor_scope(c)
        return self._scope[c.oid]

    def tutor_copy(self, t, i: int, cards: list, full: bool) -> float:
        """What tutor t counts for in bucket i: a slightly worse copy of the best card there it can fetch from cards."""
        sc, b, m = self.scope(t), self.buckets[i], 0.0
        if sc is None:
            return 0.0
        for d in cards:
            if d is t or i not in self.member(d):
                continue
            k = (t.oid, d.oid)
            if k not in self._reach:
                self._reach[k] = bool(sc(d))
            if self._reach[k]:
                m = max(m, self.value(d) * self.scale(b, d))
        return min(m * TUTOR_EFF, self.value(t)) if full else m * TUTOR_EFF

    def _tutors(self, cards: list, got: list[list[float]]):
        """Each tutor joins the one bucket where a copy of the best card it can fetch there helps most. Past a
        target the copy is worth no more than the tutor itself: a core tutor adds consistency, an unread one nothing."""
        wplan = sum(self.buckets[i]["w"] for i in self._plan_idx) or 1
        wrole = sum(self.buckets[i]["w"] for i in self._role_idx) or 1
        for t in cards:
            if self.scope(t) is None:
                continue
            best = None
            for i, b in enumerate(self.buckets):
                m = self.tutor_copy(t, i, cards, len(got[i]) >= b["n"])
                if not m:
                    continue
                qs = sorted(got[i], reverse=True)
                before = sum(step_fill(b, qs))
                after = sum(step_fill(b, sorted(qs + [m], reverse=True)))
                if b["part"] == "plan":
                    gain = PARTS["plan"] * b["w"] / wplan * (math.log(max(FLOOR, after)) - math.log(max(FLOOR, before)))
                else:
                    gain = PARTS["staples"] * b["w"] / wrole * (after - before)
                if gain > 0 and (best is None or gain > best[0]):
                    best = (gain, i, m)
            if best:
                got[best[1]].append(best[2])

    @staticmethod
    def scale(b: dict, c) -> float:
        """How much one card counts in a bucket: 1, or for a power-per-mana step, more the bigger it is for its cost
        (Hunted Horror, a 2-mana 7/7, counts double next to a 4-mana 5/5)."""
        return b["scale"](c) if b.get("scale") else 1.0

    def fit_mult(self, c) -> float:
        import cardfit
        r = self.ratings.get(c.name)
        if r is None:
            return cardfit.UNRATED if self.ratings and not c.is_land else 1.0
        return cardfit.FIT_MULT[r[0]]

    def value(self, c) -> float:
        """Card quality for this deck. Rated (cardfit): how well it does this deck's job first, popularity only as a
        tiebreak. Popularity alone made a step "full" with mediocre staples: The Gitrog's step counted Topiary
        Stomper (popular) at 5x Rotting Regisaur, so the builder saw no reason to buy the stronger saddler (Dec 21).
        Unrated plans keep popularity."""
        if not self.ratings or not FIT_FIRST:
            return q(c.rank) * self.fit_mult(c)
        r = self.ratings.get(c.name)
        base = FIT_BASE[r[0]] if r else (FIT_BASE_LAND if c.is_land else FIT_BASE_UNRATED)
        return base * (0.75 + 0.25 * quality(c.rank))

    def member(self, c) -> tuple[int, ...]:
        if c.oid not in self._member:
            self._member[c.oid] = tuple(i for i, b in enumerate(self.buckets) if b["test"](c))
        return self._member[c.oid]

    def feat(self, c) -> tuple:
        """(quality, buckets, is_land, counts_as_land, mana value, pips by color, colors it makes, cheap ramp)."""
        f = self._feat.get(c.oid)
        if f is None:
            ci = self.cmd.ci
            pips = {col: 0 for col in ci}
            if not c.is_land:
                for sym in re.findall(r"\{([^}]+)\}", c.mana_cost or ""):
                    for col in ci:
                        if col in sym:
                            pips[col] += 1
            landish = c.is_land or c.mdfc_land
            f = (self.value(c), self.member(c), c.is_land, landish, plans.cast_cost(c), pips,
                 tuple(_land_colors(c, ci)) if landish else (),
                 not c.is_land and c.cmc <= 2 and "ramp" in c.roles)
            self._feat[c.oid] = f
        return f

    def _compute(self, cards: list, basics: int):
        got: list[list[float]] = [[] for _ in self.buckets]
        ci = self.cmd.ci
        pips = {col: 0 for col in ci}
        sources = {col: 0 for col in ci}
        mvs, n_land, ramp, real, all_ramp = [], basics, 0, basics, 0
        for c in cards:
            v, mem, is_land, landish, cmc, pp, made, cheap_ramp = self.feat(c)
            ramp += cheap_ramp
            for i in mem:
                got[i].append(v * self.scale(self.buckets[i], c))
            if landish:
                n_land += 1 if is_land else 0.5  # a spell with a land back is half a land
                real += is_land
                for col in made:
                    sources[col] += 1
            if not is_land:
                mvs.append(cmc)
                all_ramp += "ramp" in c.roles
                for col, n in pp.items():
                    pips[col] += n
        self._tutors(cards, got)
        fills, reach = [], []  # reach: the fill plus what the cards past the target add
        for b, qs in zip(self.buckets, got):
            qs.sort(reverse=True)
            fill, past = step_fill(b, qs)
            fills.append(fill)
            reach.append(fill + past)
        if self._plan_idx:
            wsum = sum(self.buckets[i]["w"] for i in self._plan_idx)
            plan = math.exp(sum(self.buckets[i]["w"] * math.log(max(FLOOR, reach[i])) for i in self._plan_idx) / wsum)
        else:
            plan = None
        staples = (sum(self.buckets[i]["w"] * reach[i] for i in self._role_idx)
                   / sum(self.buckets[i]["w"] for i in self._role_idx))

        # Mana. Land count: 36-39 is right; off by one costs 15%. Curve: average mana value up to 3.0
        # is fine, 0 by 4.5. Early plays: 12+ cards at 2 or less. Top end: up to 8 cards at 5+, each one
        # past that costs 12% (now 5 free, by what a card really costs to cast: plan.TOP_END, plan.cast_cost) (eval round 1: "5+ should really be wincons"). Cheap ramp: 10 rocks, dorks
        # and land ramp at 2 or less, one more per point of commander mana value past 4.
        # Colored sources against pip demand: a third of the pips wants ~14 sources.
        avg = sum(mvs) / len(mvs) if mvs else 0.0
        early = sum(1 for v in mvs if v <= 2)
        top = sum(1 for v in mvs if v >= 5)
        land_s = max(0.0, 1 - 0.15 * max(0, 36 - n_land, n_land - 40))
        fine, heavy = self.way.get("curve", (3.0, 1))  # the average that is fine, and how much the curve weighs
        avg_s = max(0.0, min(1.0, (fine + 1.5 - avg) / 1.5))
        early_s = min(1.0, early / 12)
        top_free, top_cost = plans.top_end(self.plan)
        top_s = max(0.0, 1 - top_cost * max(0, top - top_free))
        ramp_want = 10 + max(0, int(self.cmd.cmc) - 4) + self.way.get("ramp_want", 0)
        ramp_s = min(1.0, ramp / ramp_want)
        if free := self.way.get("ramp_free"):  # (ramp cards, cost of each one past that)
            ramp_s = max(0.0, ramp_s - free[1] * max(0, all_ramp - free[0]))
        total_pips = sum(pips.values())
        if basics and ci:  # basics were split by pips (core.basic_split); spread them the same way
            for col in ci:
                sources[col] += round(basics * pips[col] / total_pips) if total_pips else basics // len(ci)
        want = {col: min(18, round(8 + 18 * pips[col] / total_pips)) for col in ci if pips[col]}
        color_s = (sum(min(1.0, sources[col] / want[col]) for col in want) / len(want)) if want else 1.0
        mana = (land_s + heavy * avg_s + early_s + top_s + ramp_s + 2 * color_s) / (6 + heavy)

        parts = {"plan": plan, "staples": staples, "mana": mana}
        live = {k: v for k, v in parts.items() if v is not None}  # no plan: staples and mana carry it
        raw = 100 * sum(PARTS[k] * v for k, v in live.items()) / sum(PARTS[k] for k in live)
        curve = {"lands": real, "avg_mv": round(avg, 2), "early": early, "top": top, "ramp": ramp,
                 "ramp_want": ramp_want,
                 "pips": pips, "sources": sources, "want": want, "mvs": mvs}
        return raw, parts, fills, got, curve

    def raw(self, cards: list, basics: int = 0) -> float:
        """Just the number, for the optimizer's trial swaps."""
        return self._compute(cards, basics)[0]

    def shown(self, raw: float) -> int:
        raw += self.offset
        return max(0, min(100, round(100 * raw / self.ceiling))) if self.ceiling else min(100, round(raw))

    def stop_at_targets(self):
        """Score by the rule from before Dec 24: nothing past a step's target counts. For decks saved under it."""
        self.past_target = False
        for b in self.buckets:
            b["zero"] = None

    # ---- the score ----
    def score(self, cards: list, basics: int = 0) -> dict:
        """cards: the 99's Card objects (nonbasics; commander excluded). basics: how many basic lands."""
        raw, parts, fills, got, curve = self._compute(cards, basics)
        rows = [{"key": b["key"], "part": b["part"], "label": b["label"], "kind": b["kind"],
                 "cards": len(qs), "fill": round(100 * f)} for b, qs, f in zip(self.buckets, got, fills)]
        hist = [0] * 8  # 0,1,...,6,7+
        for v in curve.pop("mvs"):
            hist[min(7, int(v))] += 1
        curve["hist"] = hist
        curve["types"] = _types(cards, basics)
        total = self.shown(raw)
        weakest = min(rows, key=lambda r: (r["fill"], r["part"] != "plan"))
        return {"score": total, "raw": raw + self.offset, "ceiling": self.ceiling, "past_target": self.past_target, "grade": grade(total),
                "parts_raw": {k: (100 * v if v is not None else None) for k, v in parts.items()},  # can pass 100
                "parts": {k: (min(100, round(100 * v)) if v is not None else None) for k, v in parts.items()},
                "buckets": rows, "weakest": weakest, "curve": curve}


def land_roles(c) -> set[str]:
    """The staple jobs a land does, from its tags (Gaea's Cradle ramps, Otawara removes, War Room draws, Talon Gates
    protects). Making colored mana is not one: every land does that."""
    t = c.tags
    out = set()
    if t & {"ramp", "adds-multiple-mana"}:
        out.add("ramp")
    if "spot-removal" in t or any(x.startswith("removal-") and x != "removal-land" for x in t):
        out.add("removal")
    if t & {"draw-engine", "repeatable-pure-draw", "repeatable-draw"}:
        out.add("draw")
    if any(x.startswith("protects-") and x != "protects-self" for x in t):
        out.add("protection")
    return out


def _land_colors(c, ci: str) -> set[str]:
    """Colors a land (or MDFC back) can make, from its rules text and basic land types."""
    text = (c.text or "").lower()
    if "any color" in text or "any one color" in text or "of any type" in text:
        return set(ci)
    out = {col for col in ci if "{" + col.lower() + "}" in text}
    for col, typ in zip("WUBRG", ["plains", "island", "swamp", "mountain", "forest"]):
        if col in ci and typ in c.type_line.lower():
            out.add(col)
    return out


def _types(cards: list, basics: int) -> dict[str, int]:
    order = ["Creature", "Planeswalker", "Instant", "Sorcery", "Artifact", "Enchantment", "Battle", "Land"]
    out = {t: 0 for t in order}
    for c in cards:
        front = c.type_line.split("//")[0]
        t = next((t for t in order if t in front), None)
        if t:
            out[t] += 1
    out["Land"] += basics
    return {k: v for k, v in out.items() if v}


def score_deck(cb, cmd, plan: dict | None, deck_cards: list[dict], scorer: Scorer | None = None) -> dict:
    """Score a built deck's card dicts (as finish() returns them)."""
    scorer = scorer or Scorer(cb, cmd, plan)
    cards = [cb.cards[d["oid"]] for d in deck_cards if not d.get("qty") and d["oid"] in cb.cards]
    basics = sum(d.get("qty") or 0 for d in deck_cards)
    return scorer.score(cards, basics)


def main():
    import json

    import cardbase
    from common import DECKS

    cb = cardbase.load()
    d = json.loads((DECKS / f"{sys.argv[1]}.json").read_text())
    cmd = cb.find(d["commander"]["name"])
    s = score_deck(cb, cmd, plans.narrow(cb, cmd.ci, plans.load(cmd.name, None)), d["cards"])
    print("(raw: no ceiling applied; the app's numbers divide by the cached ceiling)")
    print(f"{cmd.name}: {s['score']} {s['grade']}  parts {s['parts']}")
    for b in s["buckets"]:
        print(f"  {b['fill']:3}  {b['part']:7} {b['label']}  ({b['cards']} cards)")
    print("  curve", s["curve"])


if __name__ == "__main__":
    main()
