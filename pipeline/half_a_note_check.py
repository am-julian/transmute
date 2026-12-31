"""A note and the lesson it leaves are saved together or not at all: a save that dies between the two is finished by the next
request, once. A rating's note (for every deck, a playstyle, a commander) and a card note. Offline, on a scratch folder.

Each save runs in a process of its own that ends itself (SIGKILL) at the chosen moment."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

# The pipeline keeps its data in the folder beside it. Each save runs a copy of it in a scratch folder, so nothing here can
# read or write the real data/, whatever the pipeline comes to save there. No key to the second copy on GitHub either.
HERE = Path(__file__).resolve().parent
ENV = {k: v for k, v in os.environ.items() if not k.startswith("FEEDBACK_GITHUB_")}
SETUP = """
import io, json, os, signal, sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1] + "/pipeline")
import api, feedback, plan, playstyle, swap
stop = sys.argv[2]
K, NEW = SimpleNamespace(name="Krenko", oid="k", partners=(), type_line="", text="", mana_cost=""), SimpleNamespace(name="New", oid="n", type_line="", text="", mana_cost="")
OLD = SimpleNamespace(name="Old", oid="o", type_line="", text="", mana_cost="")
swap.cards_for = lambda *a: SimpleNamespace(find={"Krenko": K, "New": NEW, "Old": OLD}.get)
swap.saved = lambda s: {"slug": s, "build": "free"}
swap.context = lambda *a: ({"slug": "krenko"}, K, {"steps": []}, {}, None, [NEW], 0, set())
swap.shortlist, feedback.named_cards = lambda *a, **k: [], lambda *a: []
feedback.run_claude = lambda *a, **k: {"pick": None, "reply": "Fair.", "lesson": "The lesson", "lesson_scope": "all"}
def die(f):
    def g(*a, **k):
        if stop == "before the lesson":
            os.kill(os.getpid(), signal.SIGKILL)
        out = f(*a, **k)
        if stop == "after the lesson":
            os.kill(os.getpid(), signal.SIGKILL)
        return out
    return g
if stop != "-":
    plan.add_shared_lesson, plan.add_lesson, playstyle.add_lesson = map(die, (plan.add_shared_lesson, plan.add_lesson, playstyle.add_lesson))
sys.argv = ["api.py"]
api.main()
"""
RATE = {"op": "rate", "kind": "deck", "commander": "Krenko", "slug": "krenko", "score": 4, "note": "The lesson"}
SAVES = {  # what: (the request, its log, where its lesson goes)
    "a rating's note for every deck": ({**RATE, "scope": "all"}, "ratings.jsonl", "lessons/_all.json"),
    "a rating's note for a playstyle": ({**RATE, "scope": "playstyle", "playstyle": "goad"}, "ratings.jsonl", "lessons/goad.json"),
    "a rating's note for a commander": (RATE, "ratings.jsonl", "plans/krenko.json"),
    "a card note": ({"op": "card_note", "commander": "Krenko", "slug": "krenko", "card": "Old", "into": "New", "note": "too slow"}, "feedback.jsonl", "lessons/_all.json"),
}
fails = []
for what, (req, log, lesson) in SAVES.items():
    for stop in ("before the lesson", "after the lesson"):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "data"
            shutil.copytree(HERE, d.parent / "pipeline")
            for f, body in {"lessons/_all.json": {"lessons": ["Old"]}, "lessons/goad.json": {"lessons": ["Old"]},
                            "plans/krenko.json": {"commander": "Krenko", "steps": [], "lessons": ["Old"]}}.items():
                (d / f).parent.mkdir(parents=True, exist_ok=True)
                (d / f).write_text(json.dumps(body))

            def call(r, stop="-"):
                return subprocess.run([sys.executable, "-c", SETUP, tmp, stop], input=json.dumps(r), capture_output=True, text=True, env=ENV)

            r = call(req, stop)
            if r.returncode != -signal.SIGKILL:
                fails.append(f"{what}: it wasn't stopped {stop}: {(r.stdout + r.stderr)[-300:]}")
                continue
            for again in (1, 2):  # the next request, whatever it is, and one more: nothing is finished twice
                r = call({"op": "prefs"})
                if r.returncode:
                    fails.append(f"{what}, stopped {stop}: the next request fails: {r.stdout[-200:]}")
            rows = (d / log).read_text().count("\n") if (d / log).exists() else 0
            got = json.loads((d / lesson).read_text())["lessons"]
            if (rows, got) not in [(0, ["Old"]), (1, ["Old", "The lesson"])]:
                fails.append(f"{what}, stopped {stop}: {rows} rows for the note, lessons {got}")

if fails:
    sys.exit("half_a_note_check: " + "\n  ".join(["", *fails]))
print("half_a_note_check: ok")
