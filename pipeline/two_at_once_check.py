"""Two saves at the same moment are both kept: votes, a vote and a card swap, lessons from two notes, one rater's two eval
ratings, two new decks of one commander, and a note rated while the plan is being rewritten. Offline, on a scratch folder.

The first save runs in a process of its own and is held just as it goes to write. The second runs then, in another process.
Where saves take turns the second waits, so the first is let go after a moment whatever the second does."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# The pipeline keeps its data in the folder beside it. Each case runs a copy of it in a scratch folder, so nothing here can
# read or write the real data/, whatever the pipeline comes to save there. No key to the second copy on GitHub either.
HERE = Path(__file__).resolve().parent
ENV = {**{k: v for k, v in os.environ.items() if not k.startswith("FEEDBACK_GITHUB_")}, "TRANSMUTE_NO_CLAUDE": "1"}
SETUP = """
import json, os, sys, time
from pathlib import Path
from types import SimpleNamespace
d, hold = Path(sys.argv[1]) / "data", sys.argv[2]
sys.path.insert(0, str(d.parent / "pipeline"))
import api, cardbase, common, evals, feedback, plan, ratings, readiness, shells, swap
K = SimpleNamespace(name="Krenko", can_command=True, partners=(), oid="k")
cardbase.load = lambda *a, **k: SimpleNamespace(find=lambda n: K)
readiness.readout = lambda *a, **k: {}
shells.build_with = lambda *a, **k: {"commander": {"name": "Krenko"}, "cards": [], "buy_list": [], "valid": True, "moxfield": sys.argv[3]}
write = Path.write_text
def held(p, text, *a, **k):
    if hold != "-" and hold in p.name:
        (d / "held").touch()
        for _ in range(600):
            if (d / "go").exists():
                break
            time.sleep(0.02)
    return write(p, text, *a, **k)
Path.write_text = held
"""
VOTE = "api._run({'op': 'prefs', 'vote': {'key': 'theme:%s', 'value': 1}})"
BAN = "\nwith swap.lock():\n    p = common.load_prefs(); p['never'] = ['Y']; feedback._save_prefs(p)"  # how a swap saves its ban
NOTE = "ratings.rate('deck', 'Krenko', 4, note='%s', scope='%s', playstyle='goad')"
EVAL = "evals.submit('r1', '%s', {'plan': 4, 'cards': 4, 'function': 4, 'fun': 4})"
BUILD = "plan.get = lambda *a, **k: {'steps': []}; shells.build_for('Krenko', new=True)"
REPLAN = "\ndef draft(cb, cmd, lessons, ps):\n    Path.write_text(d / 'drafting', '')\n    return {'steps': [], 'lessons': lessons}\nplan.draft = draft\nplan.get(None, K, redraft=True)"
PLAN_NOTE = "plan.add_lesson('Krenko', 'Fewer taplands')"


def j(d, f):
    return json.loads((d / f).read_text())


CASES = {  # what: (the first, held where, the second, what must be there after)
    "two votes": (VOTE % "a", "prefs.json", VOTE % "b", lambda d: sorted(j(d, "prefs.json")["votes"]) == ["theme:a", "theme:b"]),
    "a swap's ban and a vote": (BAN, "prefs.json", VOTE % "b", lambda d: (j(d, "prefs.json")["never"], sorted(j(d, "prefs.json")["votes"])) == (["Y"], ["theme:b"])),
    "a vote and a swap's ban": (VOTE % "a", "prefs.json", BAN, lambda d: (j(d, "prefs.json")["never"], sorted(j(d, "prefs.json")["votes"])) == (["Y"], ["theme:a"])),
    "two notes for every deck": (NOTE % ("One", "all"), "_all.json", NOTE % ("Two", "all"), lambda d: j(d, "lessons/_all.json")["lessons"] == ["Old", "One", "Two"]),
    "two notes for a playstyle": (NOTE % ("One", "playstyle"), "goad.json", NOTE % ("Two", "playstyle"), lambda d: j(d, "lessons/goad.json")["lessons"] == ["One", "Two"]),
    "one rater's two eval ratings": (EVAL % "x", "r1.json", EVAL % "y", lambda d: sorted(j(d, "evals/r1.json")) == ["x", "y"]),
    "two new decks": (BUILD, "krenko.json", BUILD, lambda d: sorted(j(d, f"decks/{s}.json")["moxfield"] for s in ("krenko", "krenko--v2")) == ["1 First\n", "1 Second\n"]),
    "a note while the plan is rewritten": (REPLAN, "drafting", PLAN_NOTE, lambda d: j(d, "plans/krenko.json")["lessons"] == ["Old", "Fewer taplands"]),
}


def run(what: str) -> str | None:
    """What went wrong, or None."""
    first, where, second, both = CASES[what]
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "data"
        shutil.copytree(HERE, d.parent / "pipeline")
        for f, body in {"evals/state.json": {}, "lessons/_all.json": {"lessons": ["Old"]}, "decks/x.json": {"slug": "x"}, "decks/y.json": {"slug": "y"},
                        "plans/krenko.json": {"commander": "Krenko", "steps": [], "lessons": ["Old"]}}.items():
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            (d / f).write_text(json.dumps(body))

        def start(code, hold, name):
            return subprocess.Popen([sys.executable, "-c", SETUP + code, tmp, hold, f"1 {name}\n"], stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, text=True, env=ENV)

        a = start(first, where, "First")
        while not (d / "held").exists() and a.poll() is None:
            time.sleep(0.02)
        b = start(second, "-", "Second")
        try:
            b.wait(3)
        except subprocess.TimeoutExpired:
            pass  # it waits its turn
        (d / "go").touch()
        errors = [p.communicate(timeout=60)[1] for p in (a, b)]
        if a.returncode or b.returncode or not (d / "held").exists():
            return f"{what}: a save failed: {' '.join(errors)[-400:]}"
        try:
            return None if both(d) else f"{what}: one of the two is gone"
        except (OSError, KeyError):
            return f"{what}: one of the two is gone"


with ThreadPoolExecutor(4) as pool:
    fails = [x for x in pool.map(run, CASES) if x]
if fails:
    sys.exit("two_at_once_check: " + "\n  ".join(["", *fails]))
print("two_at_once_check: ok")
