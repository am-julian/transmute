"""Offline check that the reveal card shows the deck that gets saved: readiness.check against shells.build_for.

Needs card data (npm run index). Saves nothing and never calls Claude."""
import os
import sys
from pathlib import Path

os.environ["TRANSMUTE_NO_CLAUDE"] = "1"
sys.path.insert(0, str(Path(__file__).parent))
from common import DATA, load_prefs  # noqa: E402

if not (DATA / "scryfall" / "oracle-cards.jsonl.gz").exists():
    print("preview_check skipped: no card data yet (run: npm run index)")
    sys.exit()

import cardbase  # noqa: E402
import plan as plans  # noqa: E402
import readiness  # noqa: E402
import shells  # noqa: E402

fails = []
cb, prefs = cardbase.load(), load_prefs()
names = lambda d: sorted([c["name"] for c in d["cards"]] + [f"{n} {q}" for n, q in (d.get("basics") or {}).items()])  # noqa: E731
seen = {}
real, stored = shells.build_with, plans.load
shells.build_with = lambda *a, **k: seen.setdefault("deck", real(*a, **k))
for name, style, budget, planned in (("Ghalta, Primal Hunger", None, 50, True), ("Rhys the Redeemed", None, 0, False),
                                     ("Joel, Resolute Survivor + Abby, Merciless Soldier", None, 25, True)):
    what = f"{name} {style or ''} ${budget}"
    ps = readiness._resolve(style, cb)
    if planned and not stored(cb.find(name).name, ps):
        fails.append(f"{what}: has no stored plan any more, pick another for this check")
        continue
    plans.load = stored if planned else lambda *a, **k: None  # as if none were stored, whatever is by now
    seen.clear()
    shown = readiness.check(name, style, draft=False, cb=cb, prefs=prefs, budget=budget)
    preview = seen.pop("deck")
    saved = shells.build_for(name, save=False, cb=cb, prefs=prefs, playstyle=style, mode="finish" if budget else "free", budget=budget or None)
    if names(preview) != names(saved):
        fails.append(f"{what}: {len(set(names(preview)) ^ set(names(saved)))} cards differ")
    if shown["spend"] != saved["spend"]:
        fails.append(f"{what}: costs {shown['spend']} on the card, {saved['spend']} once saved")
    if missing := [p for p in cb.find(name).partners[1:] if p not in {c["name"] for c in preview["cards"]}]:
        fails.append(f"{what}: {missing} isn't in it")

print("\n".join(["preview_check FAILED:"] + fails) if fails else "preview_check: all passed")
sys.exit(bool(fails))
