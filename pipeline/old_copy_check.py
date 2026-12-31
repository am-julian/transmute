"""An upgrade in place keeps the version it replaces in decks/history/, the only way back. It used to write that copy straight
into its file, so one that was cut off left half a deck there, and two in the same second kept only the later one."""
import json
import time
from pathlib import Path

import undo_bench as bench

SLUG = "ghalta-primal-hunger--finish"
cb, decks = bench.start(SLUG)
fails, path, hist = [], decks / f"{SLUG}.json", decks / "history"
now = lambda: json.loads(path.read_text())  # noqa: E731
upgrade = lambda into, out: bench.decklist.apply(SLUG, [{"in": into, "out": out}], 100, cb)  # noqa: E731


same = lambda got, want: len(got) == len(want) and all(w in got for w in want)  # noqa: E731


def kept(what):
    out = []
    for p in sorted(hist.glob("*.json")):
        try:
            out.append(json.loads(p.read_text()))
        except ValueError:
            fails.append(f"{what}: {p.name} can't be read")
    return out


real_time, time.strftime = time.strftime, lambda f, *a: "20261231-120000" if f == "%Y%m%d-%H%M%S" else real_time(f, *a)
first = now()
upgrade("Garruk's Packleader", "Garruk's Uprising")
second = now()
upgrade("Toski, Bearer of Secrets", "Skullclamp")
got = kept("two in one second")
if not same(got, [first, second]):
    fails.append(f"two upgrades in one second: {len(got)} old copy, want both versions")

real_write = Path.write_text


def cut_off(self, text, *a, **k):
    if self.parent == hist:
        real_write(self, text[: len(text) // 2])
        raise KeyboardInterrupt  # stopped halfway through the copy
    return real_write(self, text, *a, **k)


third, Path.write_text = now(), cut_off
try:
    upgrade("Garruk's Uprising", "Toski, Bearer of Secrets")
    fails.append("the upgrade wasn't cut off")
except KeyboardInterrupt:
    pass
Path.write_text = real_write
if not same(kept("after one that was cut off"), [first, second]) or now() != third:
    fails.append("an upgrade that was cut off changed the deck or its old copies")
upgrade("Garruk's Uprising", "Toski, Bearer of Secrets")
if not same(kept("made again"), [first, second, third]):
    fails.append("made again: the version before it isn't kept")
bench.done("old_copy_check", fails)
