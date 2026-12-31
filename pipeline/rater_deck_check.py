"""A playgroup rater's new deck is marked theirs from its first save: a build that dies right after saving isn't left as
The owner's, and the rater's next try goes over it instead of beside it. Offline: a stand-in builder, a scratch folder.

The build runs in a process of its own that ends itself (SIGKILL) as soon as the deck's file is in place."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

# The pipeline keeps its data in the folder beside it. The build runs a copy of it in a scratch folder, so nothing here can
# read or write the real data/, whatever the pipeline comes to save there. No key to the second copy on GitHub either.
HERE = Path(__file__).resolve().parent
ENV = {**{k: v for k, v in os.environ.items() if not k.startswith("FEEDBACK_GITHUB_")}, "TRANSMUTE_NO_CLAUDE": ""}
RUN = """
import json, os, signal, sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1] + "/pipeline")
import api, cardbase, plan, readiness, shells
cmd = SimpleNamespace(name="Krenko, Mob Boss", can_command=True, partners=())
cardbase.load = lambda *a, **k: SimpleNamespace(find=lambda n: cmd)
plan.get, readiness.readout = lambda *a, **k: {"steps": []}, lambda *a, **k: {}
shells.build_with = lambda *a, **k: {"commander": {"name": cmd.name}, "cards": [], "buy_list": [], "valid": True, "moxfield": "1 Krenko"}
move = os.replace
def once(a, b):
    move(a, b)
    if sys.argv[2] == "stop" and str(b).endswith(".json"):
        os.kill(os.getpid(), signal.SIGKILL)
os.replace = once
print(api._run({"op": "brew", "rater": "r1", "commander": cmd.name})["slug"])
"""
fails = []
with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp) / "data/decks"
    d.mkdir(parents=True)
    shutil.copytree(HERE, Path(tmp) / "pipeline")
    (d / "krenko-mob-boss.json").write_text(json.dumps({"slug": "krenko-mob-boss", "build": "free", "commander": {"name": "Krenko, Mob Boss"}}))

    def brew(how):
        return subprocess.run([sys.executable, "-c", RUN, tmp, how], capture_output=True, text=True, env=ENV)

    r = brew("stop")
    if r.returncode != -signal.SIGKILL:
        fails.append(f"the build never saved: {r.stderr[-400:]}")
    whose = {p.stem: json.loads(p.read_text()).get("creator") for p in sorted(d.glob("*.json"))}
    if whose != {"krenko-mob-boss": None, "krenko-mob-boss--v2": "r1"}:
        fails.append(f"after a build that died once the deck was saved, whose decks they are: {whose}")
    r = brew("finish")
    whose = {p.stem: json.loads(p.read_text()).get("creator") for p in sorted(d.glob("*.json"))}
    if r.returncode or whose != {"krenko-mob-boss": None, "krenko-mob-boss--v2": "r1"}:
        fails.append(f"after the rater tries again: {whose} {r.stderr[-300:]}")

if fails:
    sys.exit("rater_deck_check: " + "\n  ".join(["", *fails]))
print("rater_deck_check: ok")
