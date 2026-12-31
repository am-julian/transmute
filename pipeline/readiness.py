#!/usr/bin/env python3
"""The "almost there" finder: how close is my collection to a fun deck for this commander?

Estimate = the share of the game plan's theme slots (enablers and payoffs) that owned cards
in the commander's colors already fill, weighted by step. A step with target 10 and 6 owned
cards that serve it is 60% full. Lands don't count (basics are free; 36+ lands is a build rule).
Readiness measures easy, not fun: your 1-5 ratings carry fun.

For one commander, the readout builds the free deck and reports its score (deckscore.py), so the
number is about the 100 you would actually sleeve up. Playstyle lists rank dozens of commanders, so
they use the quick binder estimate below (basis "estimate") until you open one.

Usage:
  python3 pipeline/readiness.py "Betor, Ancestor's Voice"        # one commander (drafts a plan if missing)
  python3 pipeline/readiness.py --playstyle goad                  # top 50 commanders for a playstyle
  python3 pipeline/readiness.py --playstyle goad "The Ur-Dragon"  # one commander, shaped by a playstyle
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
import plan as plans  # noqa: E402
import playstyle as styles  # noqa: E402
from common import fits, load_prefs, owned_ok, quality  # noqa: E402

TOP = 50
LOW_SCORE = 40


def _step(label, kind, target, weight, match):
    return {"label": label, "kind": kind, "target": target, "weight": weight, "why": "", "match": match}


def generic_plan(cb, cmd, ps: dict | None = None) -> dict | None:
    """A plan with no Claude call: the playstyle's steps plus what the commander's text consumes (NEEDS)."""
    steps = copy.deepcopy(ps["steps"]) if ps else []
    own = 0
    for r in cb.active_needs(cmd):
        if ps and r.get("theme") and r["theme"] == ps.get("theme"):
            own += 1
            continue
        if r["feeds"]:
            m = {"tags": sorted(r["feeds"])}
        elif r.get("type") and r["type"] != "Creature":
            m = {"type": r["type"]}
        else:
            continue
        own += 1
        # With a playstyle, the commander's generic needs are side dishes: half weight.
        steps.append(_step(r["label"].capitalize(), "enabler", 10, r["weight"] * (0.5 if ps else 1.0), m))
    seen, uniq = set(), []
    for s in steps:
        if s["label"] not in seen:
            seen.add(s["label"])
            uniq.append(s)
    if not uniq:
        return None
    labels = [s["label"].lower() for s in uniq]
    head = ps["label"] if ps else uniq[0]["label"]
    rest = labels[1:3] if not ps else [l for l in labels if not l.startswith(ps["label"].lower())][:2]
    line = head + (f", with {' and '.join(rest)}" if rest else "") + "."
    return {"summary": line, "line": line, "fantasy": (ps or {}).get("fantasy"), "theme": (ps or {}).get("theme") or next(
        (r.get("theme") for r in cb.active_needs(cmd) if r.get("theme")), None),
        "steps": uniq, "avoid": [], "lessons": [], "source": "generic", "own_steps": own,
        "playstyle": ps["key"] if ps else None, "playstyle_label": ps["label"] if ps else None}


PLAYABLE_RANK = 15000  # the "best version" of a step is drawn from cards people actually play


class Pool:
    """Owned, usable, non-basic cards per color identity, plus the best cards that exist (cached)."""

    def __init__(self, cb, prefs):
        self.cb, self.prefs = cb, prefs
        never = {n.lower() for n in prefs.get("never", [])}
        self.owned = [c for c in cb.owned() if owned_ok(c, prefs) and not c.basic and c.name.lower() not in never]
        self.playable = [c for c in cb.cards.values() if not c.basic and c.rank and c.rank < PLAYABLE_RANK]
        self._by_ci: dict[str, list] = {}
        self._all_ci: dict[str, list] = {}
        self._best: dict[tuple, list[float]] = {}

    def for_cmd(self, cmd) -> "CmdPool":
        if cmd.ci not in self._by_ci:
            self._by_ci[cmd.ci] = [c for c in self.owned if fits(c, cmd.ci)]
        bans = {n.lower() for n in self.prefs.get("commander_bans", {}).get(cmd.name, [])}
        return CmdPool(self, cmd, [c for c in self._by_ci[cmd.ci] if c.oid != cmd.oid and c.name.lower() not in bans])

    def best(self, cmd, step) -> list[float]:
        """Quality of the best cards in the commander's colors that serve this step, best first."""
        k = (cmd.ci, json.dumps(step["match"], sort_keys=True))
        if k not in self._best:
            if cmd.ci not in self._all_ci:
                self._all_ci[cmd.ci] = [c for c in self.playable if fits(c, cmd.ci)]
            self._best[k] = sorted((quality(c.rank) for c in self._all_ci[cmd.ci] if plans.matches(step["match"], c)), reverse=True)
        return self._best[k]


class CmdPool(list):
    def __init__(self, pool: Pool, cmd, cards):
        super().__init__(cards)
        self.pool, self.cmd = pool, cmd


def score(plan: dict, pool, serving: set[str] | None = None) -> tuple[int, list[dict]]:
    """Per step: owned cards that serve it, and how good the best `target` of them are next to the
    best `target` cards that exist (EDHREC popularity as quality). 100 = you own the best version. serving: filled with the
    ids of the owned cards that serve any step."""
    steps, num, den = [], 0.0, 0.0
    for s in plan["steps"]:
        hits = [c for c in pool if plans.matches(s["match"], c)]
        if serving is not None:
            serving.update(c.oid for c in hits)
        mine = sorted((quality(c.rank) for c in hits), reverse=True)
        n = max(1, s["target"])
        best = pool.pool.best(pool.cmd, s)[:n] if isinstance(pool, CmdPool) else []
        if best:
            # Pad the ideal with weak cards when fewer than target exist, so a niche step can still fill.
            ideal = sum(best) + 0.1 * (n - len(best))
            frac = min(1.0, sum(mine[:n]) / ideal)
        else:
            frac = min(1.0, len(mine) / n)
        num += s["weight"] * frac
        den += s["weight"]
        steps.append({"label": s["label"], "kind": plans.kind_of(s), "have": len(mine), "target": s["target"],
                      "fill": round(100 * frac)})
    return round(100 * num / (den or 1)), steps


def readout(cb, cmd, plan: dict | None, pool, ps: dict | None = None, deck: dict | None = None) -> dict:
    """The reveal card's numbers. With a deck: that deck's score (basis "deck"). Without one (playstyle
    lists, where building 50 decks would be slow): a quick estimate from the binder (basis "estimate")."""
    base = {"commander": {"name": cmd.name, "ci": cmd.ci, "image": cmd.own_image or cmd.image, "owned": cmd.owned,
                          "type": cmd.type_line, "usd": cmd.usd},
            "playstyle": ps["key"] if ps else None, "playstyle_label": ps["label"] if ps else None,
            "source": (plan or {}).get("source", "claude") if plan else None,
            "line": plans.one_line(plan) if plan else "No game plan yet: built from staples and your best cards."}
    if deck is not None and deck.get("score"):
        sc = deck["score"]
        parts = sc["parts"]
        if parts.get("plan") is None:
            # Round 6: with no plan, the score is only staples + mana, which a pile of good cards aces (Niv-Mizzet 98).
            # Show no number until there's a plan to score against.
            return {**base, "readiness": None, "grade": None, "basis": "deck", "parts": parts, "weakest": None,
                    "why": "No score without a game plan: it would only measure staples and mana.", "steps": []}
        what = "the upgraded deck" if deck.get("build") == "finish" else "the deck built from your cards"
        bits = [f"{k} {v}" for k, v in parts.items() if v is not None]
        return {**base, "readiness": sc["score"], "grade": sc["grade"], "basis": "deck", "parts": parts,
                "weakest": sc["weakest"], "why": f"Scores {what}: {', '.join(bits)}.",
                "steps": [{"label": b["label"], "kind": b["kind"], "have": b["cards"], "target": 0, "fill": b["fill"]}
                          for b in sc["buckets"] if b["part"] == "plan"]}
    if not plan:
        return {**base, "readiness": None, "grade": None, "basis": "estimate", "steps": [],
                "line": "No plan yet: its text doesn't match any tagged theme.",
                "why": "Nothing in the generic tags fits this commander."}
    serving: set[str] = set()
    pct, steps = score(plan, pool, serving)
    from deckscore import grade

    return {**base, "readiness": pct, "grade": grade(pct), "basis": "estimate", "steps": steps,
            "theme_owned": len(serving),
            "why": "Quick estimate from your binder. Open it to build and score the real deck."}


def showcase(gp: dict | None, deck: dict, n: int = 2) -> list[dict]:
    """The cards fanned behind the commander on the reveal card: the plan's own picks that made the deck, then its
    payoffs that do the most."""
    if not gp:
        return []
    cards = {c["name"]: c for c in deck["cards"] if not c.get("qty") and c.get("image")}
    payoffs = {i for i, s in enumerate(gp["steps"]) if plans.kind_of(s) == "payoff"}
    best = sorted((c for c in cards.values() if payoffs & set(c.get("steps") or [])), key=lambda c: -(c.get("impact") or 0))
    names = dict.fromkeys([*(x for x in gp.get("fantasy_cards") or [] if x in cards), *(c["name"] for c in best)])
    return [{"name": x, "image": cards[x]["image"]} for x in list(names)[:n]]


def check(name: str, ps_text: str | None = None, draft: bool = True, cb=None, prefs=None, pool=None, budget: float = 0) -> dict:
    """One commander's readout: builds the deck (about half a second) and scores it. budget: what may be spent on cards
    nobody owns, as the upgrade build does; 0 is the free deck. draft=True asks Claude for a plan if there isn't one yet."""
    import bracket
    from shells import build_with, deck_prefs, mark_partner

    cb = cb or cardbase.load()
    cmd = cb.find(name)
    if not cmd:
        raise ValueError(f"Couldn't find \"{name}\". Check the spelling, or it isn't Commander-legal.")
    if not cmd.can_command:
        raise ValueError(f"{cmd.name} can't be a commander.")
    ps = _resolve(ps_text, cb)
    # As shells.build_for does it, so this is the deck Reveal saves: with no plan and no playstyle, it builds without one.
    prefs = deck_prefs(prefs or load_prefs(), cmd)
    gp = plans.get(cb, cmd, ps=ps) if draft else plans.load(cmd.name, ps)
    if not gp and ps:
        gp = generic_plan(cb, cmd, ps)
    deck = build_with(cb, cmd, gp, prefs, "finish", budget=budget) if budget else build_with(cb, cmd, gp, prefs, "free")
    mark_partner(deck, cmd)
    gp = gp or generic_plan(cb, cmd, ps)
    bracket.look_now(deck)
    return {**readout(cb, cmd, gp, None, ps, deck=deck), "bracket": bracket.of(deck), "budget": budget,
            "spend": deck.get("spend"), "fantasy": (ps or {}).get("fantasy"), "showcase": showcase(gp, deck)}


def _resolve(ps_text, cb):
    if not ps_text:
        return None
    if isinstance(ps_text, dict):
        return ps_text
    ps = styles.resolve(ps_text, cb)
    if not ps:
        from common import UserError

        raise UserError(f"No results found for \u201c{ps_text}\u201d. Please try another commander or playstyle, like one of these.",
                        [v["label"] for v in styles.CATALOG.values()])
    return ps


def for_playstyle(text: str, limit: int = TOP, cb=None, prefs=None) -> dict:
    """Top commanders for a playstyle, owned first. Uses saved Claude plans where they exist, else generic."""
    cb = cb or cardbase.load()
    prefs = prefs or load_prefs()
    ps = _resolve(text, cb)
    pool = Pool(cb, prefs)
    cands = [c for c in cb.cards.values() if c.can_command and styles.commander_hits(c, ps)]
    rows = []
    for cmd in cands:
        gp = plans.load(cmd.name, ps) or generic_plan(cb, cmd, ps)
        r = readout(cb, cmd, gp, pool.for_cmd(cmd), ps)
        r["rank"] = cmd.rank
        r["fantasy"] = ps.get("fantasy")  # a generic plan's line is its step labels joined: the card says this instead
        rows.append(r)
    rows.sort(key=lambda r: (not r["commander"]["owned"], -(r["readiness"] or 0), r["rank"] or 10**9))
    return {"playstyle": {"key": ps["key"], "label": ps["label"], "source": ps["source"]},
            "matched": len(rows), "owned_matched": sum(1 for r in rows if r["commander"]["owned"]),
            "readouts": rows[:limit]}


def main():
    args = sys.argv[1:]
    ps = None
    if "--playstyle" in args:
        i = args.index("--playstyle")
        ps = args[i + 1]
        args = args[:i] + args[i + 2:]
    if args:
        rows = [check(args[0], ps)]
    else:
        out = for_playstyle(ps)
        print(f"{out['playstyle']['label']}: {out['matched']} commanders ({out['owned_matched']} owned)", file=sys.stderr)
        rows = out["readouts"]
    if sys.stdout.isatty():
        for r in rows:
            own = "owned" if r["commander"]["owned"] else "     "
            print(f"{r['readiness'] if r['readiness'] is not None else '--':>3}  {r['basis']:8}  {own}  "
                  f"{r['commander']['name']:42} {r['line']}")
    else:
        print(json.dumps(rows, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
