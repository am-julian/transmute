"""A save that dies halfway leaves the old file, never half a file: eval ratings and the round, preferences, shared and
playstyle lessons, card ratings. Offline, on a scratch folder.

Each save runs in a process of its own that ends itself (SIGKILL) halfway through writing the file."""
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
ENV = {**{k: v for k, v in os.environ.items() if not k.startswith("FEEDBACK_GITHUB_")}, "TRANSMUTE_NO_CLAUDE": "1"}
SCORES = '{"plan": 4, "cards": 4, "function": 4, "fun": 4}'
SETUP = """
import json, os, signal, sys
from pathlib import Path
from types import SimpleNamespace as Card
sys.path.insert(0, sys.argv[1] + "/pipeline")
import adds, api, cardfit, evals, feedback, plan, playstyle
cardfit.candidates, cardfit._ask = lambda *a: [Card(name="B")], lambda *a: {"B": [2, []]}
write = Path.write_text
def half(p, text, *a, **k):
    write(p, text[: len(text) // 2])
    os.kill(os.getpid(), signal.SIGKILL)
Path.write_text = half
"""
# the file, and the save that replaces it
SAVES = {
    "evals/r1.json": f"evals.submit('r1', 'x', json.loads('{SCORES}'))",
    "evals/state.json": "evals.start()",
    "evals/state.json ": "evals.stop()",
    "evals/state.json  ": "evals.assign({'r1': ['x']})",
    "prefs.json": "api.run({'op': 'prefs', 'vote': {'key': 'theme:goad', 'value': 1}})",
    "prefs.json ": "api.run({'op': 'prefs', 'set': {'use_trading': False}})",
    "prefs.json  ": "feedback._save_prefs({'never': ['Y']})",
    "prefs.json   ": "adds._save({'never': ['Y']})",
    "lessons/_all.json": "plan.add_shared_lesson('A new lesson')",
    "lessons/goad.json": "playstyle.add_lesson('goad', 'A new lesson')",
    "cardfit/krenko.json": "cardfit.path = lambda *a: cardfit.DIR / 'krenko.json'; cardfit.rate(None, Card(name='Krenko'), None, {}, log=lambda *a: None)",
}
OLD = {
    "evals/r1.json": {"y": {"scores": {"plan": 5}, "note": "kept", "ts": 1}},
    "evals/state.json": {"active": False, "order": ["x"]},
    "prefs.json": {"never": ["X"], "votes": {"theme:tokens": 1}},
    "lessons/_all.json": {"lessons": ["An old lesson"]},
    "lessons/goad.json": {"playstyle": "goad", "lessons": ["An old lesson"]},
    "cardfit/krenko.json": {"commander": "Krenko", "plan": "old", "cards": {"A": [3, []]}},
    "decks/x.json": {"slug": "x", "build": "free", "commander": {"name": "X"}},
}

fails = []
for name, save in SAVES.items():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "data"
        shutil.copytree(HERE, d.parent / "pipeline")
        for f, body in OLD.items():
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            (d / f).write_text(json.dumps(body))
        r = subprocess.run([sys.executable, "-c", SETUP + save, tmp], capture_output=True, text=True, env=ENV)
        what = f"{name.strip()} ({save.split('(')[0]})"
        if r.returncode != -signal.SIGKILL:
            fails.append(f"{what}: the save never got to its write: {r.stderr[-300:]}")
            continue
        try:
            got = json.loads((d / name.strip()).read_text())
        except ValueError:
            got = "half a file"
        if got != OLD[name.strip()]:
            fails.append(f"{what}: stopped halfway, it left {got}")

if fails:
    sys.exit("half_written_check: " + "\n  ".join(["", *fails]))
print("half_written_check: ok")
