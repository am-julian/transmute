"""Offline check: the Collection page's rows and the themes are saved whole or not at all. The system ends the refresh
halfway through writing each (a file-size limit, whose signal kills); before, that left half a file and the page
didn't open, also for anyone who opened it while an upload was writing."""
import json
import resource
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
import api  # noqa: E402
import archetypes  # noqa: E402
import cardbase  # noqa: E402
import collection  # noqa: E402

child = len(sys.argv) > 1
tmp = Path(sys.argv[1] if child else tempfile.mkdtemp())
long = sys.argv[2] if child else ""  # the file that is cut off
rows = lambda name: {"from": "new", "rows": ["made up"] * (5000 if name == long else 5)}  # noqa: E731
api.DATA, api.COLLECTION_ID, api.COLLECTION_JSON = tmp, None, tmp / "collection.json"
cardbase.load = lambda *a, **k: SimpleNamespace(owned=lambda: [])
archetypes.score_themes = lambda **k: rows("archetypes.json")
collection.build = lambda *a, **k: rows("collection.json")

if child:  # the process that is ended
    signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (20_000, 20_000))
    api.run({"op": "refresh"})
    sys.exit()

fails = []
for name in ("archetypes.json", "collection.json"):
    (tmp / name).write_text('{"from": "old"}')
    ended = subprocess.run([sys.executable, __file__, str(tmp), name]).returncode
    if ended != -signal.SIGXFSZ:
        fails.append(f"{name}: the refresh wasn't ended halfway (exit {ended})")
    try:
        if json.loads((tmp / name).read_text()) != {"from": "old"}:
            fails.append(f"{name}: a refresh that was cut off changed it")
    except ValueError as e:
        fails.append(f"{name}: a refresh that was cut off left half a file: {e}")
    api.run({"op": "refresh"})
    if json.loads((tmp / name).read_text())["from"] != "new":
        fails.append(f"{name}: the next refresh didn't go through")
print("\n".join(["refresh_save_check FAILED:"] + fails) if fails else "refresh_save_check: all passed")
sys.exit(bool(fails))
