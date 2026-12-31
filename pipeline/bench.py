#!/usr/bin/env python3
"""The deck-builder test (bench): build every deck in data/bench/specs.json and check it plays its commander's plan.

Each deck gets the same checks, written with the owner (Dec 21 2026):
  engine bar   an engine card by turn 4 in 90%+ of games, with up to one mulligan (simulated, no Claude)
  steps        within each plan step, every card does that step's job by its own text      (reviewer)
  win          the reviewer names the cards that end the game; more than one               (reviewer)
  deck checks  the yes/no questions in the deck's spec                                      (reviewer)
The reviewer is one Claude call per deck. It also names the engine cards the simulation counts.

Results go to data/bench/runs/<run>/ (one deck JSON + review each) and data/bench/latest.md, with what changed
since the run before, so a fix that breaks another deck shows up.

Usage: python3 pipeline/bench.py [--only "Sygg"] [--redraft] [--run NAME]
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
from common import DATA, slug  # noqa: E402

BENCH = DATA / "bench"
SPECS = BENCH / "specs.json"
RUNS = BENCH / "runs"
BAR = 0.90           # engine card by turn 4 in this share of games
TURN = 4
TRIALS = 20000
REVIEW_MODEL = "opus"

REVIEW = """You are a strong Commander (EDH) player reviewing a deck an automatic builder made. Judge it by how
the cards play, from their own text. Be strict and concrete; name cards.

Commander: {commander}
{cmd_text}

What this deck is meant to do (written by the player):
{plays}

Engine (what counts as an engine card here): {engine}

The builder's plan steps:
{steps}

{shared}

How every deck is graded here, whatever a lesson says:
{always}

Checks for this deck, each yes or no:
{checks}

The 99, numbered (# | name | mana value | type | plan steps it was put in | text):
{cards}

First judge every numbered card on its own, one row each, all of them, in order:
  [#, engine, fits, "why"]
  engine: 1 if it is an engine card by the definition above, else 0.
  fits: for a card put in a plan step, 1 if its own text does that step's job in this deck, 0 if it clearly doesn't
        (a 1-point drain in a step that needs 3, a creature that does nothing when blinked in a blink step). Borderline
        cases are 1. For a card in no step, null.
  why: a few words, only when fits is 0; else "".
Lands count as cards: judge a land in a step like any other card.

Return only JSON:
{{"cards": [[1, 0, 1, ""], [2, 1, 0, "why"]],
  "win": {{"how": "how this deck ends the game, in a sentence", "cards": ["cards that end the game"]}},
  "checks": [{{"check": "the check, as given", "pass": true, "why": "one sentence, naming cards"}}],
  "worst": ["up to 5 cards a good player would cut first, with a few words why, as 'Card: why'"],
  "missing": ["up to 5 cards (real, in these colors, any price) a good player would add first, as 'Card: why'"]}}"""
REVIEW_VERSION = 3  # 1: listed misfits and engine cards (noisy: 72-91 misfits on the same decks); 2: a verdict per card;
                    # 3: shared lessons are guidelines a deck can set aside, not rules


KEEP = ("name", "oid", "qty", "cmc", "type", "role", "steps", "buy", "usd", "owned")


def slim(deck: dict) -> dict:
    """What a bench run keeps of a deck: the list and the plan, not the site's images and readouts."""
    cmd = deck.get("commander")
    plan = deck.get("plan") or {}
    return {"commander": cmd.get("name") if isinstance(cmd, dict) else cmd, "spend": deck.get("spend"),
            "score": sc.get("score") if isinstance(sc := deck.get("score"), dict) else sc, "reviewer_swaps": deck.get("reviewer_swaps"),
            "plan": {"summary": plan.get("summary"), "steps": [{"label": s.get("label"), "match": s.get("match")}
                                                               for s in plan.get("steps") or []]},
            "cards": [{k: c[k] for k in KEEP if k in c} for c in deck.get("cards", [])]}


def dump(obj: dict) -> str:
    """JSON with one card per line, so a run is a few hundred lines, not thousands."""
    import re
    return re.sub(r"\{\n\s+(\"name\"[^{}]*?)\n\s+\}", lambda m: "{" + re.sub(r"\n\s+", " ", m.group(1)) + "}",
                  json.dumps(obj, indent=1, ensure_ascii=False))


def load_specs() -> dict:
    return json.loads(SPECS.read_text())


def engine_odds(deck: dict, engine: set[str], trials: int = TRIALS, seed: int = 7) -> dict:
    """Share of games with an engine card in hand by turn TURN (on the play), allowing one mulligan: an opening
    7 without an engine card, or with fewer than 2 or more than 5 lands, goes back for a new 7 and one card to the
    bottom (a spell that isn't an engine card if there is one, else a land)."""
    lib = []
    for d in deck["cards"]:
        if d.get("role") == "commander":
            continue
        kind = "E" if d["name"] in engine else ("L" if d.get("role") == "land" or "Land" in (d.get("type") or "").split("//")[0] else "S")
        lib += [kind] * (d.get("qty") or 1)
    rng = random.Random(seed)
    hit = mull = 0
    for _ in range(trials):
        rng.shuffle(lib)
        hand, rest = lib[:7], lib[7:]
        lands = hand.count("L")
        if "E" not in hand or not 2 <= lands <= 5:
            mull += 1
            rng.shuffle(lib)
            hand, rest = lib[:7], lib[7:]
            drop = "S" if "S" in hand else ("L" if "L" in hand else "E")
            hand = hand.copy()
            hand.remove(drop)
        seen = hand + rest[:TURN - 1]
        hit += "E" in seen
    return {"odds": round(hit / trials, 3), "mulligan_rate": round(mull / trials, 3), "engine_cards": sum(k == "E" for k in lib),
            "pass": hit / trials >= BAR}


def build(cb, name: str, redraft: bool, fresh_since: float = 0.0) -> tuple[dict, dict]:
    import cardfit
    import plan as plans
    from common import load_prefs
    from shells import build_for, with_bans, with_fit

    cmd = cb.find(name)
    if not cmd:
        raise SystemExit(f"No commander {name!r}")
    saved = plans.path_for(cmd.name)
    stale = bool(fresh_since and saved and (not saved.exists() or saved.stat().st_mtime < fresh_since))
    gp = plans.get(cb, cmd, redraft=redraft or stale)
    gp = plans.ensure_posture(cmd, gp)  # sets the deck's ramp, removal and wipe counts (Dec 21)
    print(f"    posture: {gp.get('posture')}", flush=True)
    ngp = plans.narrow(cb, cmd.ci, gp)
    prefs = with_fit(cb, cmd, ngp, with_bans(load_prefs(), cmd.name), use_ratings=False)
    cardfit.rate(cb, cmd, ngp, prefs, None)
    deck = build_for(name, save=False, cb=cb, mode="finish", budget=100)
    return deck, gp


def review(cb, spec: dict, deck: dict, gp: dict, shared: dict) -> dict:
    import plan as plans
    from feedback import run_claude

    cmd = cb.find(spec["commander"])
    labels = {i: st["label"] for i, st in enumerate((deck.get("plan") or gp or {}).get("steps") or [])}
    rows = []
    for d in deck["cards"]:
        if d.get("role") == "commander" or d.get("qty"):
            continue
        c = cb.cards.get(d.get("oid")) or cb.find(d["name"])
        text = (c.text if c else "").replace("\n", " / ")[:380]
        rows.append(f"{len(rows) + 1} | {d['name']} | {d.get('cmc', 0):g} | {d.get('type', '')} | {', '.join(labels.get(i, str(i)) for i in d.get('steps') or []) or '-'} | {text}")
    basics = sum(d.get("qty") or 0 for d in deck["cards"])
    rows.append(f"(plus {basics} basic lands)")
    steps = "\n".join(f"- {s['label']} [{s.get('kind', '')}]: {s.get('need') or s.get('why', '')}" for s in (gp or {}).get("steps") or [])
    prompt = REVIEW.format(commander=cmd.name, cmd_text=cmd.text, plays=spec["plays"], engine=spec["engine"], steps=steps or "(none)",
                           shared=plans.guidelines(), always="\n".join(f"- {x}" for x in shared["checks"]),
                           checks="\n".join(f"- {x}" for x in spec["checks"]), cards="\n".join(rows))
    rv = run_claude(prompt, model=REVIEW_MODEL, timeout=600)
    order = [d["name"] for d in deck["cards"] if d.get("role") != "commander" and not d.get("qty")]
    rv["version"], rv["model"] = REVIEW_VERSION, REVIEW_MODEL
    if isinstance(rv.get("cards"), list):  # v2: decode the per-card rows into the v1 fields grade() reads
        engine, misfits = [], []
        for row in rv["cards"]:
            if not isinstance(row, list) or len(row) < 3 or not isinstance(row[0], int) or not 1 <= row[0] <= len(order):
                continue
            name = order[row[0] - 1]
            if row[1] == 1:
                engine.append(name)
            if row[2] == 0:
                d = next(x for x in deck["cards"] if x["name"] == name)
                misfits.append({"card": name, "step": ", ".join(labels.get(i, str(i)) for i in d.get("steps") or []),
                                "why": row[3] if len(row) > 3 else ""})
        rv["engine"], rv["step_misfits"], rv["judged"] = engine, misfits, len(rv["cards"])
    return rv


def grade(spec: dict, deck: dict, rv: dict) -> dict:
    names = {d["name"] for d in deck["cards"]}
    engine = {n for n in rv.get("engine") or [] if n in names}
    odds = engine_odds(deck, engine)
    misfits = rv.get("step_misfits") or []
    win = rv.get("win") or {}
    win_cards = [n for n in win.get("cards") or [] if n in names]
    checks = rv.get("checks") or []
    # Misfits are a number to push down (hill climbing), not pass/fail: a reviewer always finds a few (Dec 21).
    parts = {"engine": odds["pass"], "win": len(win_cards) >= 2,
             "checks": bool(checks) and all(x.get("pass") for x in checks)}
    return {"archetype": spec["archetype"], "commander": spec["commander"], "pass": all(parts.values()), "parts": parts,
            "misfit_count": len(misfits), "review_version": rv.get("version", 1), "review_model": rv.get("model", "opus"),
            "engine": odds, "misfits": misfits, "win": {"how": win.get("how", ""), "cards": win_cards}, "checks": checks,
            "worst": rv.get("worst") or [], "missing": rv.get("missing") or [], "spend": deck.get("spend"),
            "score": sc.get("score") if isinstance(sc := deck.get("score"), dict) else sc}


def report(results: list[dict], prev: dict | None, run: str) -> str:
    def mark(ok):
        return "pass" if ok else "**fail**"

    lines = [f"# Bench run {run}", "",
             f"{sum(r['pass'] for r in results)}/{len(results)} decks pass every check; "
             f"{sum(r.get('misfit_count', len(r['misfits'])) for r in results)} step misfits in all (push this down). "
             f"Engine bar: an engine card by turn {TURN} in {BAR:.0%} of games, up to one mulligan. Judge: {REVIEW_MODEL}.", "",
             "| Archetype | Commander | Engine by T4 | Misfits | Win | Checks | Spend | Builder score | vs last run |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        p = (prev or {}).get(r["commander"])
        def rank(x):
            return (sum(v for k, v in x["parts"].items() if k != "steps"), -len(x["misfits"]))
        delta = "new" if not p else ("same" if rank(p) == rank(r) else ("**worse**" if rank(p) > rank(r) else "better"))
        if p:
            delta += f" ({len(p['misfits'])}→{len(r['misfits'])} misfits)"
        lines.append(f"| {r['archetype']} | {r['commander']} | {mark(r['parts']['engine'])} {r['engine']['odds']:.0%} "
                     f"({r['engine']['engine_cards']} cards) | {len(r['misfits'])} | "
                     f"{mark(r['parts']['win'])} | {mark(r['parts']['checks'])} | ${r['spend']} | {r['score']} | {delta} |")
    for r in results:
        lines += ["", f"## {r['commander']} ({r['archetype']})", "",
                  f"- Engine: {r['engine']['odds']:.0%} by turn {TURN} with {r['engine']['engine_cards']} engine cards; "
                  f"mulligans {r['engine']['mulligan_rate']:.0%} of games.",
                  f"- Win: {r['win']['how']} ({', '.join(r['win']['cards']) or 'no cards named'})"]
        lines += [f"- Check {mark(x.get('pass'))}: {x.get('check')} — {x.get('why')}" for x in r["checks"]]
        lines += [f"- Misfit: {m.get('card')} in \"{m.get('step')}\": {m.get('why')}" for m in r["misfits"]]
        if r["worst"]:
            lines.append("- Cut first: " + "; ".join(r["worst"]))
        if r["missing"]:
            lines.append("- Add first: " + "; ".join(r["missing"]))
    return "\n".join(lines) + "\n"


def main():
    global REVIEW_MODEL
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="part of a commander name; several, comma-separated")
    ap.add_argument("--redraft", action="store_true", help="redraft each plan instead of using the saved one")
    ap.add_argument("--rereview", help="review the decks of this run again, without rebuilding (to measure noise)")
    ap.add_argument("--fresh-since", type=float, default=0.0, help="redraft plans saved before this unix time")
    ap.add_argument("--run", default=time.strftime("%Y%m%d-%H%M"))
    ap.add_argument("--review-model", default=REVIEW_MODEL, help="judge model (opus, sonnet, ...): vary it now and then to check the judge")
    a = ap.parse_args()
    REVIEW_MODEL = a.review_model
    specs = load_specs()
    decks = [s for s in specs["decks"] if not a.only or any(o.strip().lower() in s["commander"].lower() for o in a.only.split(","))]
    out = RUNS / a.run
    out.mkdir(parents=True, exist_ok=True)
    # compare with the newest earlier run graded by the same reviewer: v1 and v2 misfit counts aren't on one scale
    prev = None
    for p in sorted((p for p in RUNS.iterdir() if p.is_dir() and p.name != a.run and (p / "results.json").exists()),
                    key=lambda p: (p / "results.json").stat().st_mtime, reverse=True):
        rs = json.loads((p / "results.json").read_text())
        if rs and rs[0].get("review_version", 1) == REVIEW_VERSION and rs[0].get("review_model", "opus") == REVIEW_MODEL:
            prev = {r["commander"]: r for r in rs}
            break
    cb = cardbase.load()
    results = []
    old = {r["commander"]: r for r in json.loads((out / "results.json").read_text())} if (out / "results.json").exists() else {}
    for spec in decks:
        t = time.time()
        print(f"... {spec['commander']}", flush=True)
        try:
            if a.rereview:
                saved = json.loads((RUNS / a.rereview / f"{slug(spec['commander'])}.json").read_text())
                deck = saved["deck"]
                import plan as plans
                gp = plans.load(spec["commander"])
            else:
                deck, gp = build(cb, spec["commander"], a.redraft, a.fresh_since)
            rv = review(cb, spec, deck, gp, specs["shared"])
        except Exception as e:  # one deck failing doesn't stop the bench
            import traceback
            print(f"FAILED {spec['commander']}: {e}", flush=True)
            traceback.print_exc()
            continue
        (out / f"{slug(spec['commander'])}.json").write_text(dump({"deck": slim(deck), "review": rv}))
        r = grade(spec, deck, rv)
        old[spec["commander"]] = r
        print(f"    {'PASS' if r['pass'] else 'fail'} {r['parts']} engine {r['engine']['odds']:.0%} ({time.time() - t:.0f}s)", flush=True)
        results = [old[s["commander"]] for s in specs["decks"] if s["commander"] in old]
        (out / "results.json").write_text(json.dumps(results, indent=1))
    md = report(results, prev, a.run)
    (out / "results.md").write_text(md)
    (BENCH / "latest.md").write_text(md)
    print(md)


if __name__ == "__main__":
    main()
