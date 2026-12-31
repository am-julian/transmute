"""Offline check that a rename and a delete wait their turn (pipeline/api.py): one that ran beside a swap used to lose the
swap's card or the new name, or the swap brought a deleted deck back. A copy of the pipeline, on scratch data."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
keep = tempfile.TemporaryDirectory()
site = Path(keep.name)
shutil.copytree(HERE, site / "pipeline", ignore=shutil.ignore_patterns("__pycache__"))
decks = site / "data" / "decks"
decks.mkdir(parents=True)
sys.path.insert(0, str(site / "pipeline"))
import swap  # noqa: E402

fails = []
deck = {"slug": "test-deck", "title": "Test", "build": "free", "commander": {"name": "Test Commander"}, "cards": [{"name": "Old Card"}]}


def beside_a_swap(req: dict) -> str:
    """Send req while a swap holds the lock and is about to save the deck with another card in it. Returns the deck left."""
    p = decks / "test-deck.json"
    p.write_text(json.dumps(deck))
    p.with_suffix(".txt").write_text("1 Old Card\n")
    with swap.lock():
        other = subprocess.Popen([sys.executable, str(site / "pipeline" / "api.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, env={**os.environ, "TRANSMUTE_NO_CLAUDE": "1"})
        other.stdin.write(json.dumps(req))
        other.stdin.close()
        end = time.time() + 3
        while other.poll() is None and time.time() < end:
            time.sleep(0.05)
        if other.poll() is not None:
            fails.append(f"{req['op']} didn't wait for the swap")
        tmp = p.with_name(".swap.tmp")
        tmp.write_text(json.dumps({**deck, "cards": [{"name": "New Card"}]}))
        tmp.replace(p)
    other.wait(timeout=60)
    return p.read_text() if p.exists() else ""


left = json.loads(beside_a_swap({"op": "rename_deck", "slug": "test-deck", "title": "Big Dinos"}))
if (left["title"], left["cards"]) != ("Big Dinos", [{"name": "New Card"}]):
    fails.append(f"a rename beside a swap: {left['title']!r} with {left['cards']}, not the new name with the new card")
if beside_a_swap({"op": "delete_deck", "slug": "test-deck"}):
    fails.append("a swap brought a deleted deck back")
print("\n".join(["turn_check FAILED:"] + fails) if fails else "turn_check: all passed")
sys.exit(bool(fails))
