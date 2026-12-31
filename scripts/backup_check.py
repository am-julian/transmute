#!/usr/bin/env python3
"""Checks for scripts/backup.py on a made-up data folder: what's in a backup, a damaged one, a restore and its undo."""
from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backup  # noqa: E402
import seed_refresh  # noqa: E402

tmp = Path(tempfile.mkdtemp())
fails = 0


def check(name: str, ok: bool):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}", file=sys.stderr)


def put(root: Path, files: dict[str, str]):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def tree(root: Path) -> dict[str, tuple[bytes, int]]:
    return {r: ((root / r).read_bytes(), int((root / r).stat().st_mtime)) for r in backup._files(root)}


def make(data: Path, name: str) -> Path:
    with (tmp / name).open("wb") as fh:
        backup.create(data, fh)
    return tmp / name


def refused(path: Path, **kw) -> bool:
    before = tree(site)
    try:
        backup.restore(path, site, apply=True, **kw)
    except backup.BackupError:
        return tree(site) == before
    return False


# What the live site saves (README, "Copies of the site's data"), and what it doesn't need to keep.
SAVED = {
    "ratings.jsonl": '{"score": 4, "note": "Gerät – läuft"}\n{"score": 2}\n', "feedback.jsonl": '{"note": "too slow"}\n',
    "prefs.json": '{"never": ["Sol Ring"]}', "evals/r1.json": '{"a": {"scores": {"overall": 4}}, "b": {}}',
    "evals/state.json": '{"active": true}', "decks/a.json": "{}", "decks/a.txt": "1 Forest", "decks/r1/b.json": "{}",
    "decks/history/a--1.json": "{}", "plans/a.json": "{}", "plans/history/a--1.json": "{}", "lessons/_all.json": "{}",
    "collection.csv": "Name\n", "collections/r1.csv": "Name\n", "collection--r1.json": "{}", "archetypes.json": "[]",
    "plan-drafts.jsonl": "{}\n", "plan-timings.jsonl": "{}\n", "cache/cardfit/a.json": "{}", "cache/drafting/a.resume.json": "{}",
    ".seeded": "", ".seed-manifest.json": "{}", ".seed-backup/1/decks/a.json": "{}", "something-new.bin": "x",
}
LEFT_OUT = {"scryfall/oracle-cards.jsonl.gz": "x", "cache/cardbase.pkl": "x", "cache/swap.lock": "", "sims/games.jsonl": "{}\n",
            "bench/latest.md": "x", "decks/a.json.tmp": "x", "restore.tar.gz": "x"}
site = tmp / "site"
put(site, SAVED | LEFT_OUT)
for i, rel in enumerate(SAVED):
    os.utime(site / rel, (1_700_000_000 + i, 1_700_000_000 + i))

b1 = make(site, "b1.tar.gz")
manifest, files = backup.load(b1)
check("a backup has everything the site saves, even a kind of file it's never seen", set(files) == set(SAVED))
text = backup.summary(manifest, files)
check("the summary counts", "2 star ratings" in text and "2 eval ratings from 1 rater" in text and "2 decks" in text)
check("and shows nobody's words", "slow" not in text and "r1" not in text)

# A lost volume: a new, empty one.
new = tmp / "new"
new.mkdir()
backup.restore(b1, new, apply=True)
check("an empty folder comes back exactly, times too", tree(new) == {r: v for r, v in tree(site).items() if r in SAVED})

# Later: a new rating, a deck deleted, a deck added, one changed. Then go back.
before = tree(site)
with (site / "ratings.jsonl").open("a") as fh:
    fh.write('{"score": 5}\n')
(site / "decks/a.json").write_text('{"v": 2}')
(site / "decks/a.txt").unlink()
put(site, {"decks/later.json": "{}"})
after = tree(site)
r = backup.restore(b1, site)
check("without --apply it only says what it would do", tree(site) == after and r["remove"] == ["decks/later.json"]
      and set(r["write"]) == {"ratings.jsonl", "decks/a.json", "decks/a.txt"})
r = backup.restore(b1, site, only=["ratings.jsonl"], apply=True)
check("--only touches only that", tree(site) == after | {"ratings.jsonl": before["ratings.jsonl"]})
backup.restore(r["undo"], site, apply=True)
check("and can be undone", tree(site) == after)
r = backup.restore(b1, site, apply=True)
check("a full restore matches the backup, and leaves the rest of the folder alone",
      tree(site) == before and all((site / x).exists() for x in LEFT_OUT))
backup.restore(r["undo"], site, apply=True)
check("a full restore can be undone", tree(site) == after)
# Cut off after its first file, then run again: the undo it names still goes back to before the first run.
real_put, puts = backup._put, []


def cut_off(dst, *rest):
    puts.append(dst.name)
    if len(puts) == 3:  # its own note, the first file, then the machine stops
        raise KeyboardInterrupt
    real_put(dst, *rest)


backup._put = cut_off
try:
    backup.restore(b1, site, apply=True)
    check("the restore was cut off", False)
except KeyboardInterrupt:
    pass
backup._put = real_put
check("a restore that was cut off is half done", tree(site) not in (before, after))
r = backup.restore(b1, site, apply=True)
check("running it again finishes it", tree(site) == before)
backup.restore(r["undo"], site, apply=True)
check("and its undo goes back to before the first run", tree(site) == after)
backup.restore(b1, site, apply=True)
r = backup.restore(b1, site, apply=True)
check("a finished restore leaves nothing for the next one to pick up", r["undo"] is None)
backup.restore(sorted((site / backup.UNDO).glob("*.tar.gz"))[-1], site, apply=True)
check("undo files don't pile into backups", not any(x.startswith(backup.UNDO) for x in backup._files(site)))
check("--only a folder means that folder", backup.restore(b1, site, only=["data/decks/"])["remove"] == ["decks/later.json"])
check("--only something it doesn't have is refused", refused(b1, only=["ratings"]))

# Backups that must be refused before anything changes.
raw = b1.read_bytes()
for n in (0, 100, len(raw) // 2, len(raw) - 20):
    (tmp / "cut.tar.gz").write_bytes(raw[:n])
    check(f"a backup cut off at {n} bytes is refused", refused(tmp / "cut.tar.gz"))
(tmp / "page.tar.gz").write_text("<html>Sign in</html>")
check("a web page is refused", refused(tmp / "page.tar.gz"))


def forged(name: str, change) -> Path:
    items = {f"data/{r}": b for r, (b, _) in files.items()}
    m = json.loads(json.dumps(manifest))
    change(items, m)
    with tarfile.open(tmp / name, "w:gz") as tar:
        for k, v in [*items.items(), (backup.MANIFEST, json.dumps(m).encode())]:
            backup._add(tar, k, v, 1)
    return tmp / name


check("a changed file is refused", refused(forged("f1.tar.gz", lambda i, m: i.update({"data/ratings.jsonl": b"{}\n"}))))
check("a missing file is refused", refused(forged("f2.tar.gz", lambda i, m: i.pop("data/ratings.jsonl"))))
check("a path outside the folder is refused", refused(forged("f3.tar.gz", lambda i, m: i.update({"data/../../x": b"x"}))))
(tmp / "nothing").mkdir()
check("a backup with no decks is refused", refused(make(tmp / "nothing", "empty.tar.gz")))

# A file caught mid-write: wait for the rest. One that stays broken is kept and reported.
half = site / "evals/r1.json"
whole = half.read_text()
half.write_text(whole[:10])
t = threading.Timer(0.3, half.write_text, [whole])
t.start()
m, f = backup.load(make(site, "b2.tar.gz"))
t.join()
check("a file being written is read once it's whole", f["evals/r1.json"][0].decode() == whole and not m["damaged"])
half.write_text(whole[:10])
m, f = backup.load(make(site, "b3.tar.gz"))
check("one that stays broken is kept as it is and named", m["damaged"] == ["evals/r1.json"] and "Damaged" in backup.summary(m, f))

# A new volume, for real: Fly seeds it from the image, someone restores, the machine restarts (scripts/fly-start.sh).
seed, live = tmp / "seed", tmp / "live"
put(seed, {"decks/a.json": '{"code": 1}', "decks/gone.json": "{}", "plans/a.json": "{}"})
shutil.copytree(seed, live)
(live / ".seeded").touch()
seed_refresh.refresh(seed, live)
os.utime(live / "decks/a.json", (time.time() + 60, time.time() + 60))
(live / "decks/a.json").write_text('{"site": 1}')
(live / "decks/gone.json").unlink()
put(live, {"ratings.jsonl": '{"score": 5}\n'})


def saved(root: Path) -> dict:
    """tree(), without the time of the seed's own record, which every start writes again."""
    return {r: v[0] if r == seed_refresh.MANIFEST else v for r, v in tree(root).items()}


b4, was = make(live, "b4.tar.gz"), saved(live)
shutil.rmtree(live)
shutil.copytree(seed, live)
(live / ".seeded").touch()
seed_refresh.refresh(seed, live)
backup.restore(b4, live, apply=True)
seed_refresh.refresh(seed, live)
check("after a restore, the next start keeps the site's edits and deletions", saved(live) == was)

# The code moved on since the backup, and only some folders are restored: the next start still brings the code's news.
b5 = make(live, "b5.tar.gz")
put(seed, {"plans/a.json": '{"code": 2}', "plans/new.json": "{}"})
os.utime(seed / "plans/a.json", (time.time() + 120, time.time() + 120))
seed_refresh.refresh(seed, live)
updated = tree(live)
r = backup.restore(b5, live, only=["plans/", "decks/", "ratings.jsonl"], apply=True)
check("(the old plans are back)", (live / "plans/a.json").read_text() == "{}" and not (live / "plans/new.json").exists())
check("the undo command keeps to what was restored", backup.undo_command(r, ["plans/"]).endswith("--apply --only plans/"))
seed_refresh.refresh(seed, live)
check("after --only, the next start brings the code's newer files back, and only those",
      {k: v for k, v in tree(live).items() if not k.startswith(".seed")} == {k: v for k, v in updated.items() if not k.startswith(".seed")})

# A restore that can't finish says how to go back.
(live / "ratings.jsonl").unlink()
(live / "ratings.jsonl").mkdir()
(live / "ratings.jsonl/x").write_text("in the way")
try:
    backup.restore(b5, live, apply=True)
    check("a restore that can't finish is an error", False)
except backup.BackupError as e:
    check("a restore that can't finish names its undo", ".restore-undo/" in str(e))

out = io.BytesIO()
try:
    backup.create(tmp / "no-such-folder", out)
    check("no data folder is an error", False)
except backup.BackupError:
    pass

shutil.rmtree(tmp, ignore_errors=True)
if fails:
    sys.exit(1)
print("backup_check: ok")
