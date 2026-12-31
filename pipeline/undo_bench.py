"""Where the undo checks (undo_*_check.py, old_copy_check.py) run: a copy of the pipeline in a scratch folder. The pipeline
keeps its data in the folder beside it, so nothing here can read or write the real data/, whatever it comes to save there.

The decks and cards come from undo_bench.json.gz: three sample decks, put together from the lab's (any card in
print, nobody's collection), and cards of their colors with their real names, types, costs and prices. Which cards are owned is made up. So the checks need no card data and don't change when a deck does."""
from __future__ import annotations

import csv
import gzip
import json
import os
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
_scratch = tempfile.TemporaryDirectory()  # removed when the check ends
ROOT = Path(_scratch.name).resolve()  # as the pipeline sees it: a Mac reaches its temporary folder through a link
shutil.copytree(HERE, ROOT / "pipeline", ignore=shutil.ignore_patterns("__pycache__"))
(ROOT / "data").mkdir()
# The owner's own collection, no Claude, and no key to the second copy on GitHub, whatever the shell has set.
for k in [k for k in os.environ if k.startswith("FEEDBACK_GITHUB_") or k in ("TRANSMUTE_COLLECTION", "TRANSMUTE_SITE", "ANTHROPIC_API_KEY")]:
    del os.environ[k]
os.environ["TRANSMUTE_NO_CLAUDE"] = os.environ["TRANSMUTE_NO_API"] = "1"
sys.path.insert(0, str(ROOT / "pipeline"))
import adds  # noqa: E402,F401
import cardbase  # noqa: E402
import common  # noqa: E402
import decklist  # noqa: E402,F401
import feedback  # noqa: E402,F401
from taxonomy import ROLES  # noqa: E402

if common.DATA != ROOT / "data":
    sys.exit("undo_bench: the pipeline isn't running on its scratch copy")


def start(*slugs: str):
    """(card data, folder of deck copies) for these decks, with nothing replaced or banned yet."""
    has = json.loads(gzip.decompress((HERE / "undo_bench.json.gz").read_bytes()))
    data, tags = ROOT / "data", defaultdict(set)
    for d in ("decks", "plans", "scryfall", "cache/cardfit"):
        (data / d).mkdir(parents=True)
    for s in slugs:
        (data / "decks" / f"{s}.json").write_text(json.dumps(has["decks"][s]))
        (data / "decks" / f"{s}.txt").write_text(has["decks"][s]["moxfield"])
    for folder, files in (("plans", has["plans"]), ("cache/cardfit", has["cardfit"])):  # what the builder knows of their commanders
        for name, body in files.items():
            (data / folder / name).write_text(json.dumps(body))
    keys = ("oid", "name", "ci", "type", "cost", "cmc", "rank", "usd", "roles", "owned")
    cards = [dict(zip(keys, c)) for c in has["cards"]]
    for c in cards:
        for r in c["roles"]:
            tags[ROLES[r]["include"][0]].add(c["oid"])

    def dump(name, rows):
        with gzip.open(data / "scryfall" / f"{name}.jsonl.gz", "wt") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in rows)

    dump("oracle-tags", [{"id": t, "slug": t, "label": t, "taggings": [{"oracle_id": o} for o in sorted(ids)]} for t, ids in sorted(tags.items())])
    dump("oracle-cards", [{"oracle_id": c["oid"], "name": c["name"], "legalities": {"commander": "legal"}, "type_line": c["type"], "mana_cost": c["cost"],
                           "cmc": c["cmc"], "color_identity": list(c["ci"]), "oracle_text": "", "edhrec_rank": c["rank"], "prices": {"usd": c["usd"]}}
                          for c in cards])
    dump("default-cards", [])
    with (data / "collection.csv").open("w", newline="") as fh:
        rows = csv.writer(fh)
        rows.writerows([("Name", "Quantity", "Binder Name"), *((c["name"], 1, "Binder") for c in cards if c["owned"])])
    return cardbase.load(), data / "decks"


def names(deck: dict) -> Counter:
    return Counter(c["name"] for c in deck["cards"] for _ in range(c.get("qty") or 1))


def done(name: str, fails: list[str]):
    print("\n".join([f"{name} FAILED:"] + fails) if fails else f"{name}: all passed")
    sys.exit(bool(fails))
