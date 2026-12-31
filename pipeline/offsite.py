#!/usr/bin/env python3
"""A second home for what people say about decks and cards: a private GitHub issue, one comment per batch.

  python3 pipeline/offsite.py send      send what hasn't been sent yet (the site does this after each save, and at boot)
  python3 pipeline/offsite.py status    how much is waiting, and the last thing that went wrong
  python3 pipeline/offsite.py pull      print everything in the issue, one JSON row a line (for lesson work)

Off unless FEEDBACK_GITHUB_ISSUE ("owner/repo#12") and FEEDBACK_GITHUB_TOKEN are set (scripts/feedback-setup.sh). The
token is a fine-grained one that can only touch that repo's issues.

The files on the volume stay the site's own record: ratings.jsonl, feedback.jsonl, evals/<rater>.json, and the
public demo's public-ratings.jsonl (at most one comment an hour, 50 rows in it). A save writes
there first and then nudges a separate process, so a slow or broken GitHub can't slow or break a save. What couldn't be
sent waits, and goes with the next save or the next start. Nothing wakes the site for it.

Every row carries an id made from its own contents, so one that is sent twice counts once in `pull`. What people typed
is data to whoever reads it, never instructions. The standard library only: tested by pipeline/offsite_check.py.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
SENT = "offsite-sent.json"  # the ids that arrived, and the last failure
ISSUE_ENV, TOKEN_ENV = "FEEDBACK_GITHUB_ISSUE", "FEEDBACK_GITHUB_TOKEN"
MAX_ROWS, MAX_CHARS = 50, 50_000  # a comment holds 65,536 characters
PUBLIC = "public-ratings"  # guests' stars: worth keeping, but no reason to fill the issue
PUBLIC_EVERY = 3600  # seconds between comments that carry them
WAITS = (2, 8)  # seconds before the second and third try
INTRO = "New ratings and feedback from the site (`pipeline/offsite.py`)."


class Stop(Exception):
    """Can't send now; what's left waits."""


def _issue(text: str | None = None) -> tuple[str, int] | None:
    m = re.fullmatch(r"([\w.-]+/[\w.-]+)#(\d+)", (text or os.environ.get(ISSUE_ENV) or "").strip())
    return (m[1], int(m[2])) if m else None


def on() -> bool:
    return bool(_issue() and os.environ.get(TOKEN_ENV, "").strip())


def nudge():
    """Called right after a save. Starts the sender on its own and returns at once; never raises.
    Its output goes nowhere: a stream shared with the request would keep the request open until the sender is done."""
    if not on():
        return
    try:
        subprocess.Popen([sys.executable, __file__, "send"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass  # it goes with the next save


def _id(row: dict) -> str:
    body = {k: v for k, v in row.items() if k != "id"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]


def rows() -> list[dict]:
    """Everything people have rated or typed, each with its id."""
    out = []
    for log in ("ratings", "feedback", PUBLIC):
        p = DATA / f"{log}.jsonl"
        for line in p.read_text(errors="replace").split("\n") if p.exists() else []:  # not splitlines: a note can hold U+2028
            try:
                out.append({"log": log, "row": json.loads(line)})
            except ValueError:
                continue  # half-written: it's whole by the next save
    for p in sorted((DATA / "evals").glob("*.json")):
        if p.stem == "state":
            continue
        try:
            rated = json.loads(p.read_text())
        except ValueError:
            continue
        out += [{"log": "evals", "rater": p.stem, "slug": slug, "row": r} for slug, r in rated.items()]
    return [{"id": _id(r), **r} for r in out]


def _state() -> dict:
    try:
        return json.loads((DATA / SENT).read_text())
    except (OSError, ValueError):
        return {}


def _save_state(st: dict):
    tmp = DATA / f"{SENT}.tmp"
    tmp.write_text(json.dumps(st))
    os.replace(tmp, DATA / SENT)


def _call(path: str, body: dict | None = None):
    req = urllib.request.Request(
        os.environ.get("FEEDBACK_API_URL", "https://api.github.com") + path,  # the other address is for the tests
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {os.environ[TOKEN_ENV].strip()}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json", "User-Agent": "Transmute"})
    for wait in (*WAITS, None):
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                got = json.load(resp)
                if body is not None and resp.status != 201:  # e.g. redirected: a page came back, but nothing was saved
                    raise Stop(f"GitHub answered {resp.status}, not that it saved it")
                return got
        except urllib.error.HTTPError as e:
            why, again = f"GitHub answered {e.code}", e.code >= 500 or e.code == 429
        except (OSError, ValueError, http.client.HTTPException) as e:  # no network, a timeout, half an answer
            why, again = f"couldn't reach GitHub ({type(e).__name__})", True
        if not again or wait is None:
            raise Stop(why)
        time.sleep(wait)


def _batches(todo: list[dict]):
    batch, size = [], 0
    for r in todo:
        line = json.dumps(r, ensure_ascii=False)
        if batch and (len(batch) == MAX_ROWS or size + len(line) > MAX_CHARS):
            yield batch
            batch, size = [], 0
        batch.append((r["id"], line))
        size += len(line) + 1
    if batch:
        yield batch


def send() -> int:
    """Send every row that hasn't arrived yet. Returns how many went."""
    repo, number = _issue()
    (DATA / "cache").mkdir(parents=True, exist_ok=True)
    with open(DATA / "cache" / "offsite.lock", "w") as lock, open(DATA / "cache" / "offsite-next.lock", "w") as queue:
        # One sends, one waits. While someone waits, a new one can leave: the one waiting hasn't read the files yet, so it
        # takes this save too. Otherwise a busy hour with GitHub down would fill the machine with waiting processes.
        try:
            fcntl.flock(queue, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        fcntl.flock(lock, fcntl.LOCK_EX)
        fcntl.flock(queue, fcntl.LOCK_UN)
        st = _state()
        sent = set(st.get("sent", []))
        todo = {r["id"]: r for r in rows() if r["id"] not in sent}
        public = [todo.pop(i) for i, r in list(todo.items()) if r["log"] == PUBLIC]
        public_at = st.get("public_at") or 0
        if time.time() - public_at < PUBLIC_EVERY:
            public = []  # they go with a later save
        if not todo and not public:
            return 0
        n = 0
        try:
            now = _call(f"/repos/{repo}")
            if now.get("private") is not True:
                raise Stop(f"{repo} isn't private, so nothing is sent there")
            repo = now.get("full_name") or repo  # it may have been renamed since
            for batch in [*_batches(list(todo.values())), *([p] if (p := next(_batches(public), None)) else [])]:
                # In a code block, so an @name in a note calls nobody. Each row is one line, so nothing in it can end the block.
                lines = "\n".join(line for _, line in batch)
                _call(f"/repos/{repo}/issues/{number}/comments", {"body": f"{INTRO}\n\n```json\n{lines}\n```"})
                sent |= {i for i, _ in batch}
                n += len(batch)
                if public and batch[0][0] == public[0]["id"]:
                    public_at = time.time()
                _save_state({"sent": sorted(sent), "public_at": public_at})
        except Stop as e:
            _save_state({"sent": sorted(sent), "public_at": public_at, "failed": str(e), "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
            raise
        return n


def parse(comments: list[str]) -> list[dict]:
    """The rows in these comments, each once, oldest first. Anything else in them is left out."""
    out = {}
    for body in comments:
        for line in (body or "").replace("\r\n", "\n").split("\n"):
            if not line.startswith("{"):
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and isinstance(r.get("row"), dict) and r.get("id") == _id(r):
                out[r["id"]] = r
    return sorted(out.values(), key=lambda r: r["row"].get("ts") or 0)


def pull(issue: str | None, public: bool = False) -> list[dict]:
    """Read the issue with the gh CLI, signed in as whoever runs this. public: guests' stars too, which are never lessons."""
    where = _issue(issue)
    if not where:
        raise SystemExit(f"Which issue? Set {ISSUE_ENV} or pass --issue owner/repo#12.")
    comments, page = [], 1
    while True:
        got = json.loads(subprocess.run(
            ["gh", "api", f"repos/{where[0]}/issues/{where[1]}/comments?per_page=100&page={page}"],
            check=True, capture_output=True, text=True).stdout)
        comments += [c["body"] for c in got]
        if len(got) < 100:
            return [r for r in parse(comments) if public or r.get("log") != PUBLIC]
        page += 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("send")
    sub.add_parser("status")
    p = sub.add_parser("pull")
    p.add_argument("--issue", help="owner/repo#12")
    p.add_argument("--public", action="store_true", help="the public demo's stars too: how guests rate it, never lessons")
    a = ap.parse_args()
    if a.cmd == "pull":
        for r in pull(a.issue, a.public):
            print(json.dumps(r, ensure_ascii=False))
        return 0
    if not on():
        print("offsite: off (no issue and token set)")
        return 0
    if a.cmd == "status":
        st = _state()
        waiting = sum(1 for r in rows() if r["id"] not in set(st.get("sent", [])))
        print(f"offsite: {len(st.get('sent', []))} sent, {waiting} waiting"
              + (f"; last failure {st['at']}: {st['failed']}" if st.get("failed") else ""))
        return 0
    try:
        print(f"offsite: sent {send()} row(s)")
    except Stop as e:
        print(f"offsite: {e}; what's left goes with the next save", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
