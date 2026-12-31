"""Offline check: a deck's top mark (optimize.ceiling) is kept whole or not at all. The system ends the process halfway
through writing it (a file-size limit, whose signal kills); before, that left half a file and every deck of that
commander and plan failed to score from then on."""
import resource
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
import optimize  # noqa: E402

optimize.CEILING_DIR = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp())
best = [SimpleNamespace(name=f"Made-up card {i}", is_land=False) for i in range(100)]
optimize.improve = lambda *a, **k: (best, [], 0.0)
optimize.protected = lambda *a: set()
scorer = SimpleNamespace(ratings={}, way={}, playable=[], raw=lambda cards, basics: 42.0)


def ceiling() -> float:
    return optimize.ceiling(scorer, SimpleNamespace(name="Test Commander"), None, best, 0, {})


if len(sys.argv) > 1:  # the process that is ended
    signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1000, 1000))
    ceiling()
    sys.exit()

fails = []
ended = subprocess.run([sys.executable, __file__, str(optimize.CEILING_DIR)]).returncode
if ended != -signal.SIGXFSZ:
    fails.append(f"the save wasn't ended halfway (exit {ended})")
try:
    if (ceiling(), ceiling()) != (42.0, 42.0):  # worked out, then read back
        fails.append("the top mark is wrong after a save that was cut off")
except ValueError as e:
    fails.append(f"a save that was cut off left half a file, and the deck can't be scored: {e}")
print("\n".join(["ceiling_check FAILED:"] + fails) if fails else "ceiling_check: all passed")
sys.exit(bool(fails))
