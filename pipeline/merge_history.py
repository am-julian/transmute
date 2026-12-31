#!/usr/bin/env python3
"""Git merge driver for data/sims/explore/history.json: two sim runs that both tried new commanders keep both histories. With "styles" at
the end, for data/sims/playstyles/tests.json: both runs' playstyle decks are kept.

Git calls it as: merge_history.py BASE OURS THEIRS, and takes the result from OURS (.gitattributes, pipeline/shift.py)."""
import json
import sys
from pathlib import Path

STAGES = ["trial", "field", "retired", "archived"]  # a build only moves forward


def merge(base: dict, ours: dict, theirs: dict) -> dict:
    decks = dict(ours.get("decks", {}))
    for k, v in theirs.get("decks", {}).items():
        mine, was = decks.get(k), base.get("decks", {}).get(k)
        if mine is None or mine == was:
            decks[k] = v
        elif v != was:  # both changed it: the one further along wins, and keeps what only the other knows
            a, b = sorted((mine, v), key=lambda d: STAGES.index(d["stage"]) if d.get("stage") in STAGES else 0)
            decks[k] = {**a, **b}
    out = {**theirs, **ours, "decks": decks}
    for name in ("attempts", "events"):
        rows: dict[str, dict] = {}
        for x in [*ours.get(name, []), *theirs.get(name, [])]:
            key = json.dumps({k: v for k, v in x.items() if k != "noted"}, sort_keys=True)
            if key not in rows or "noted" in x:  # "noted": already listed in a day's note
                rows[key] = x
        out[name] = sorted(rows.values(), key=lambda x: x.get("date", ""))
    return out


def merge_styles(ours: dict, theirs: dict) -> dict:
    """Commander -> its playstyle test (stylelab.py). A slot goes to the side that built its deck, else to the one that tried more. When both built
    one, the one that was pushed first (theirs) stays."""
    out = dict(theirs)
    for name, t in ours.items():
        if name not in theirs:
            out[name] = t
            continue
        far = lambda s: (bool(s.get("slug")), len(s.get("tried", [])))  # noqa: E731
        a, b = t["slots"], theirs[name]["slots"]
        slots = {k: max((b.get(k, {}), a.get(k, {})), key=far) for k in ("first", "second", "drawn") if k in a or k in b}
        errors = {json.dumps(e, sort_keys=True): e for e in [*theirs[name].get("errors", []), *t.get("errors", [])]}
        out[name] = {**t, **theirs[name], "slots": slots, "errors": sorted(errors.values(), key=lambda e: e["at"]), "last": max(t.get("last", 0), theirs[name].get("last", 0))}
    return out


if __name__ == "__main__":
    base, ours, theirs = (json.loads(t) if (t := Path(p).read_text()).strip() else {} for p in sys.argv[1:4])
    done = merge_styles(ours, theirs) if sys.argv[4:] == ["styles"] else merge(base, ours, theirs)
    Path(sys.argv[2]).write_text(json.dumps(done, indent=1, ensure_ascii=False) + "\n")
