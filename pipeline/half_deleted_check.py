"""Offline check that a delete stopped halfway can be finished (pipeline/api.py, delete_deck). The deck used to go first: its
list to download stayed behind, still served at its address, with no deck on the page left to delete again."""
import os
import signal
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import api  # noqa: E402
import naming  # noqa: E402
import swap  # noqa: E402

keep = tempfile.TemporaryDirectory()
api.DECKS = naming.DECKS = tmp = Path(keep.name)
api.DATA = swap.DATA = tmp
(tmp / "test.json").write_text('{"slug": "test", "commander": {"name": "Test Commander"}, "cards": []}')
(tmp / "test.txt").write_text("1 Test Commander\n")
delete = {"op": "delete_deck", "slug": "test"}
fails = []

pid = os.fork()
if not pid:  # ended by the system right after the first of the two files is gone
    gone, os.unlink = os.unlink, lambda p, *a, **k: (gone(p, *a, **k), str(p).endswith((".json", ".txt")) and os.kill(os.getpid(), signal.SIGKILL))
    api.run(delete)
    os._exit(0)
if not os.WIFSIGNALED(os.waitpid(pid, 0)[1]):
    fails.append("the delete wasn't stopped, so this proves nothing")
left = sorted(p.name for p in tmp.glob("test.*"))
if left != ["test.json"]:
    fails.append(f"stopped halfway, it left {left}: without its deck, nothing on the site can delete that list")
api.run(delete)
if left := sorted(p.name for p in tmp.glob("test.*")):
    fails.append(f"deleting it again left {left}")
print("\n".join(["half_deleted_check FAILED:"] + fails) if fails else "half_deleted_check: all passed")
sys.exit(bool(fails))
