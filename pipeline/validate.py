#!/usr/bin/env python3
"""Rerun the test commanders after every scoring change.

For each commander in data/testset.json: the readout (deck score, grade, one-line plan),
then a Free build and a Finish build (both saved, so you can open and rate them), next to
your latest 1-5 ratings. Each run is written to data/validation/<timestamp>.json so runs
can be compared.

Usage: python3 pipeline/validate.py [--no-draft]
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
import readiness  # noqa: E402
from common import DATA, load_prefs  # noqa: E402
from ratings import key, latest  # noqa: E402
from shells import build_for  # noqa: E402

TESTSET = DATA / "testset.json"
DEFAULT = [
    {"commander": "Ghalta, Primal Hunger", "level": "easy"},
    {"commander": "Betor, Ancestor's Voice", "level": "medium"},
    {"commander": "Magar of the Magic Strings", "level": "hard"},
]


def load_set() -> list[dict]:
    if not TESTSET.exists():
        TESTSET.write_text(json.dumps({"commanders": DEFAULT, "note": "Add two more of your picks."}, indent=1))
    return json.loads(TESTSET.read_text())["commanders"]


def run(draft: bool = True) -> dict:
    cb, prefs = cardbase.load(), load_prefs()
    last = latest()
    rows = []
    for t in load_set():
        name, ps = t["commander"], t.get("playstyle")
        t0 = time.time()
        r = readiness.check(name, ps, draft=draft, cb=cb, prefs=prefs)
        t_read = time.time() - t0
        row = {"commander": r["commander"]["name"], "level": t.get("level"), "playstyle": ps,
               "readiness": r["readiness"], "grade": r.get("grade"), "line": r["line"],
               "rating_readout": (last.get(key("readout", r["commander"]["name"], r["playstyle"])) or {}).get("score"),
               "seconds_readout": round(t_read, 1)}
        for mode in ("free", "finish"):
            t0 = time.time()
            d = build_for(name, cb=cb, prefs=prefs, playstyle=ps, mode=mode, use_plan=True)
            row[mode] = {"slug": d["slug"], "valid": d["valid"], "errors": d["errors"], "warnings": d["warnings"],
                         "spend": d["spend"], "lands": d["counts"]["land"],
                         "score": d["score"]["score"], "parts": d["score"]["parts"],
                         "baseline": (d.get("baseline") or {}).get("score"),
                         "seconds": round(time.time() - t0, 1),
                         "rating": (last.get(key("deck", r["commander"]["name"], r["playstyle"], mode)) or {}).get("score")}
        rows.append(row)
    out = {"ran": time.strftime("%Y-%m-%d %H:%M"), "rows": rows}
    vdir = DATA / "validation"
    vdir.mkdir(parents=True, exist_ok=True)
    (vdir / f"{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    return out


def main():
    out = run(draft="--no-draft" not in sys.argv)
    for r in out["rows"]:
        print(f"{r['commander']} [{r['level']}]{' as ' + r['playstyle'] if r['playstyle'] else ''}")
        print(f"  readout  {r['readiness']}  {r['grade']}  \"{r['line']}\"  ({r['seconds_readout']}s)  you: {r['rating_readout'] or '-'}")
        for mode in ("free", "finish"):
            m = r[mode]
            ok = "valid" if m["valid"] else "INVALID " + "; ".join(m["errors"])
            gain = f" (free {m['baseline']})" if m["baseline"] is not None else ""
            print(f"  {mode:7}  {ok}, score {m['score']}{gain} {m['parts']}, {m['lands']} lands, buy ${m['spend']:.2f}, {m['seconds']}s  you: {m['rating'] or '-'}")
            for w in m["warnings"]:
                print(f"           ! {w}")
    print(f"\nRate them in the app (home page readouts, and each deck page). Test set: {TESTSET}")


if __name__ == "__main__":
    main()
