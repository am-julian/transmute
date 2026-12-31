#!/usr/bin/env python3
"""Back up what the live site writes, and put a backup back.

  python3 scripts/backup.py create FILE|-              write a backup (- : to stdout)
  python3 scripts/backup.py check FILE                 is this backup whole? Prints what's in it
  python3 scripts/backup.py restore FILE               show what a restore would change; changes nothing
  python3 scripts/backup.py restore FILE --apply       do it
      --only ratings.jsonl evals/                      just these files or folders
  --data DIR                                           the data folder (default: data/ beside this script)

A backup is a .tar.gz of data/, minus SKIP: everything is in unless it can be downloaded or rebuilt, so a new kind of
file the site starts saving is backed up without a change here. manifest.json inside lists every file's checksum.

A restore checks the whole backup before it touches anything, then makes the folder match it: files that differ are
replaced and files the backup doesn't have are removed (a deck deleted on the site stays deleted). First it saves a
backup of what is there now in data/.restore-undo/, so restoring that one undoes it. One that was cut off can be run again:
it finishes, and its undo is still what was there before the first run.

scripts/site-copy.sh runs this on the live site and brings the backup home. How to restore the live site: README,
"Copies of the site's data". The standard library only; tested by scripts/backup_check.py.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import shlex
import sys
import tarfile
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

DATA = Path(__file__).resolve().parent.parent / "data"
UNDO = ".restore-undo"
UNFINISHED = f"{UNDO}/unfinished.json"  # there while a restore runs: which one, and the copy it made first
SEEDS = ".seed-manifest.json"  # seed_refresh.py's record of which version of each code-owned file the folder has
MANIFEST = "manifest.json"
# Left out: downloaded again (Scryfall), rebuilt from it (card caches), the sim lab's results and the bench (in git,
# never written by the site), lost+found (the disk's own), a restore's own files, and half-written temporary files.
SKIP = re.compile(r"^(scryfall|sims|bench|lost\+found|\.restore-undo)/|^cache/[^/]+\.(pkl|lock)$|^restore[^/]*\.tar\.gz$"
                  r"|(^|/)__pycache__/|\.(tmp|part|seed-tmp|restore-tmp)$")


class BackupError(Exception):
    pass


def _files(data: Path) -> list[str]:
    def stop(e: OSError):
        if not isinstance(e, FileNotFoundError):
            raise e  # a folder we can't read must fail the backup, not vanish from it

    out = []
    for root, _, names in os.walk(data, onerror=stop):
        for n in names:
            p = Path(root) / n
            rel = p.relative_to(data).as_posix()
            if not SKIP.search(rel) and p.is_file() and not p.is_symlink():
                out.append(rel)
    return sorted(out)


def _whole(rel: str, body: bytes) -> bool:
    """False for a file caught halfway through being written: JSON that doesn't parse, a log whose last line is cut."""
    if rel.endswith(".jsonl"):
        return not body or body.endswith(b"\n")
    if rel.endswith(".json"):
        try:
            json.loads(body)
        except ValueError:
            return False
    return True


def _read(p: Path, rel: str, tries: int = 6, wait: float = 0.25) -> tuple[bytes, float, bool] | None:
    """The file's bytes, time, and whether it looks whole. The site may be writing it: give it a moment to finish."""
    for i in range(tries):
        try:
            mtime, body = p.stat().st_mtime, p.read_bytes()
        except FileNotFoundError:
            return None  # deleted or renamed since we listed it
        if _whole(rel, body):
            return body, mtime, True
        if i < tries - 1:
            time.sleep(wait)
    return body, mtime, False


def _add(tar: tarfile.TarFile, name: str, body: bytes, mtime: float):
    info = tarfile.TarInfo(name)
    info.size, info.mtime, info.mode = len(body), mtime, 0o600
    tar.addfile(info, io.BytesIO(body))


def create(data: Path, out) -> dict:
    """Write a backup of data to the binary file object out. Returns its manifest."""
    if not data.is_dir():
        raise BackupError(f"there is no data folder at {data}")
    files, damaged = {}, []
    with tarfile.open(fileobj=out, mode="w:gz", format=tarfile.PAX_FORMAT) as tar:
        for rel in _files(data):
            got = _read(data / rel, rel)
            if got is None:
                continue
            body, mtime, whole = got
            if not whole:
                damaged.append(rel)  # still backed up as it is, and reported
            _add(tar, f"data/{rel}", body, mtime)
            files[rel] = hashlib.sha256(body).hexdigest()
        manifest = {"version": 1, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "damaged": damaged, "files": files}
        # Last, so a backup that was cut off has none.
        _add(tar, MANIFEST, json.dumps(manifest, indent=1).encode(), time.time())
    return manifest


def load(path: Path) -> tuple[dict, dict[str, tuple[bytes, float]]]:
    """A backup's manifest and files, after checking all of it. Raises BackupError if anything is off."""
    files, manifest = {}, None
    try:
        raw = gzip.decompress(path.read_bytes())  # all of it: this notices a file that was cut off
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            for m in tar:
                rel = m.name.removeprefix("data/")
                pure = PurePosixPath(rel)
                if not m.isreg() or pure.is_absolute() or ".." in pure.parts or (m.name != MANIFEST and rel == m.name):
                    raise BackupError(f"it holds something a backup never does: {m.name}")
                body = tar.extractfile(m).read()
                if m.name == MANIFEST:
                    manifest = json.loads(body)
                else:
                    files[rel] = (body, m.mtime)
    except (OSError, EOFError, tarfile.TarError, ValueError, zlib.error) as e:
        raise BackupError(f"it can't be read, or it was cut off ({e})") from e
    if manifest is None:
        raise BackupError("it was cut off: the list of files at its end is missing")
    if manifest.get("version") != 1:
        raise BackupError(f"this script doesn't know version {manifest.get('version')} backups")
    if set(files) != set(manifest["files"]):
        raise BackupError("its files don't match its own list")
    wrong = [r for r, (b, _) in files.items() if hashlib.sha256(b).hexdigest() != manifest["files"][r]]
    if wrong:
        raise BackupError(f"{len(wrong)} file(s) don't match their checksum, e.g. {wrong[0]}")
    if not any(r.startswith("decks/") for r in files):
        raise BackupError("it has no decks, so it isn't a backup of the site")
    return manifest, files


def summary(manifest: dict, files: dict[str, tuple[bytes, float]]) -> str:
    """Counts only: people's words don't belong in a terminal or a log."""
    def rows(name: str) -> int:
        return sum(1 for x in files.get(name, (b"", 0))[0].splitlines() if x.strip())

    raters = evals = 0
    for rel, (body, _) in files.items():
        if re.fullmatch(r"evals/[^/]+\.json", rel) and rel != "evals/state.json" and rel not in manifest["damaged"]:
            raters, evals = raters + 1, evals + len(json.loads(body))
    decks = sum(1 for r in files if r.startswith("decks/") and r.endswith(".json") and "/history/" not in r)
    text = (f"Backup from {manifest['at']}: {len(files)} files, {decks} decks, {rows('ratings.jsonl')} star ratings, "
            f"{rows('feedback.jsonl')} feedback entries, {evals} eval ratings from {raters} rater(s).")
    if manifest["damaged"]:
        text += f"\nDamaged on the site (backed up as they are): {', '.join(manifest['damaged'])}"
    return text


def _picked(rel: str, only: list[str]) -> bool:
    return not only or any(rel == o.rstrip("/") or rel.startswith(o.rstrip("/") + "/") for o in only)


def restore(path: Path, data: Path, only: list[str] | None = None, apply: bool = False) -> dict:
    only = [o.removeprefix("./").removeprefix("data/") for o in only or []]
    manifest, files = load(path)
    for o in only:
        if not any(_picked(r, [o]) for r in files):
            raise BackupError(f"the backup has no {o}")
    now = {}
    for rel in _files(data) if data.is_dir() else []:
        if _picked(rel, only):
            now[rel] = hashlib.sha256((data / rel).read_bytes()).hexdigest()
    want = {r: f for r, f in files.items() if _picked(r, only)}
    write = [r for r in want if now.get(r) != manifest["files"][r]]
    remove = [r for r in now if r not in want]
    out = {"write": write, "remove": remove, "same": len(want) - len(write), "undo": None, "between": None, "manifest": manifest, "files": files}
    run = {"backup": hashlib.sha256(path.read_bytes()).hexdigest(), "only": sorted(only)}
    first = _cut_off(data, run) if apply else None  # this same restore was stopped partway: its undo is this one's too
    if not apply or not (write or remove):
        if first:
            out["undo"] = first
            (data / UNFINISHED).unlink()
        return out
    if now:
        undo = data / UNDO / f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S-%f}.tar.gz"
        undo.parent.mkdir(exist_ok=True)
        with undo.open("xb") as fh:
            create(data, fh)
        out["undo"], out["between"] = first or undo, undo if first else None
        _put(data / UNFINISHED, json.dumps({**run, "undo": out["undo"].name}).encode(), time.time())
    try:
        for rel in write:
            _put(data / rel, *want[rel])
        for rel in remove:
            (data / rel).unlink(missing_ok=True)
        if only and SEEDS not in want:
            _seeds(data, files, only)
        (data / UNFINISHED).unlink(missing_ok=True)
    except OSError as e:
        raise BackupError(f"it stopped partway ({e}). Run it again, or go back with: {undo_command(out, only)}") from e
    return out


def _cut_off(data: Path, run: dict) -> Path | None:
    """The undo copy of a run of this same restore that was cut off in the last day, or None."""
    try:
        if time.time() - (data / UNFINISHED).stat().st_mtime > 86400:
            return None  # people have used the site since: going back to before that run would lose what they saved
        was = json.loads((data / UNFINISHED).read_bytes())
        undo = data / UNDO / Path(was.pop("undo")).name
    except (OSError, ValueError, KeyError):
        return None
    return undo if was == run and undo.exists() else None


def _put(dst: Path, body: bytes, mtime: float):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".restore-tmp")
    tmp.write_bytes(body)
    os.utime(tmp, (mtime, mtime))  # seed_refresh.py compares times to tell a site edit from the code's copy
    os.replace(tmp, dst)


def _seeds(data: Path, files: dict[str, tuple[bytes, float]], only: list[str]):
    """After --only: take the restored files' lines in seed_refresh.py's record from the backup too. Otherwise it
    thinks the code's newer version of them is already here, and the next start never brings it."""
    if SEEDS not in files or not (data / SEEDS).exists():
        return
    then, cur = json.loads(files[SEEDS][0]), json.loads((data / SEEDS).read_bytes())
    new = {r: h for r, h in cur.items() if not _picked(r, only)} | {r: h for r, h in then.items() if _picked(r, only)}
    if new != cur:
        _put(data / SEEDS, json.dumps(new, indent=1, sort_keys=True).encode(), time.time())


def undo_command(result: dict, only: list[str] | None) -> str:
    if not result["undo"]:
        return "nothing to undo, the folder was empty"
    picked = f" --only {shlex.join(only)}" if only else ""  # so what people saved elsewhere since stays
    return f"backup.py restore {result['undo']} --apply{picked}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("create", "check", "restore"):
        p = sub.add_parser(name)
        p.add_argument("file")
        if name != "check":
            p.add_argument("--data", type=Path, default=DATA)
        if name == "restore":
            p.add_argument("--only", nargs="+", default=[])
            p.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    try:
        if a.cmd == "create":
            if a.file == "-":
                create(a.data, sys.stdout.buffer)
            else:
                with open(a.file, "xb") as fh:  # never over an older backup
                    create(a.data, fh)
        elif a.cmd == "check":
            print(summary(*load(Path(a.file))))
        else:
            r = restore(Path(a.file), a.data, a.only, a.apply)
            print(summary(r["manifest"], r["files"]))
            verb = ("Replaced or added", "removed") if a.apply else ("Would replace or add", "remove")
            print(f"{verb[0]} {len(r['write'])} file(s), {verb[1]} {len(r['remove'])}; {r['same']} already match.")
            for sign, rels in (("+", r["write"]), ("-", r["remove"])):
                for rel in rels[:20]:
                    print(f"  {sign} {rel}")
                if len(rels) > 20:
                    print(f"  {sign} ... and {len(rels) - 20} more")
            if r["undo"]:
                print(f"To undo: {undo_command(r, a.only)}")
                if r["between"]:
                    print(f"An earlier run of this restore was cut off, so that goes back to before it. What was there just now: {r['between']}")
            elif not a.apply and (r["write"] or r["remove"]):
                print("Nothing changed yet. Add --apply to do it.")
    except (BackupError, OSError) as e:
        print(f"backup: {a.cmd} failed: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
