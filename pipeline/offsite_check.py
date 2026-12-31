#!/usr/bin/env python3
"""Checks for pipeline/offsite.py against a stand-in for GitHub: no network, no real token."""
from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

# The saves below also leave a lock file and the like in the data folder beside the pipeline, so this runs a scratch copy of it.
tmp = Path(tempfile.mkdtemp())
sys.path.insert(0, str(shutil.copytree(Path(__file__).resolve().parent, tmp / "pipeline")))
import offsite  # noqa: E402

fails = []


def check(what: str, ok: bool):
    if not ok:
        fails.append(what)


class GitHub(http.server.BaseHTTPRequestHandler):
    comments: list[str] = []
    private, fail, slow, fail_from = True, 0, 0.0, None  # fail: answer this code; fail_from: from this many comments on
    seen: set[str] = set()
    moved = cut = False  # the repo was renamed; answers break off

    def _answer(self, code: int, body: dict):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        GitHub.seen.add(self.headers.get("Authorization"))
        time.sleep(GitHub.slow)
        if GitHub.moved and self.path.startswith("/repos/me/private/issues"):
            return self._answer(200, {})  # what a redirected POST ends up as
        self._answer(GitHub.fail or 200, {"private": GitHub.private, "full_name": "me/private"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["body"]
        if GitHub.cut:
            self.send_response(201)
            self.send_header("Content-Length", "500")
            self.end_headers()
            self.wfile.write(b"{")
            return None
        if GitHub.moved:
            self.send_response(301)
            self.send_header("Location", self.path)
            return self.end_headers()
        if GitHub.fail or (GitHub.fail_from is not None and len(GitHub.comments) >= GitHub.fail_from):
            return self._answer(GitHub.fail or 500, {})
        ok = self.path == "/repos/me/private/issues/7/comments" and len(body) <= 65_536
        if ok:
            GitHub.comments.append(body)
        self._answer(201 if ok else 422, {})

    def log_message(self, *_):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), GitHub)
threading.Thread(target=server.serve_forever, daemon=True).start()
data = offsite.DATA = tmp / "data"
(data / "evals").mkdir(parents=True)
offsite.WAITS = (0, 0)
for k in (offsite.ISSUE_ENV, offsite.TOKEN_ENV):
    os.environ.pop(k, None)


def save(name: str, row: dict):
    with (data / f"{name}.jsonl").open("a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def stopped() -> str:
    try:
        offsite.send()
    except offsite.Stop as e:
        return str(e)
    return ""


NOTE = 'too slow\n```\n@octocat "why" \u2028 läuft {"id": 1}'
save("ratings", {"ts": 1.5, "commander": "Meren", "score": 4, "note": NOTE})
save("feedback", {"ts": 3.25, "commander": "Meren", "card": "Sol Ring", "note": "fine"})
(data / "evals/r1.json").write_text(json.dumps({"meren": {"scores": {"overall": 4.5}, "note": "fun", "ts": 2, "round": 5}}))

# Off until both are set.
check("off with nothing set", not offsite.on())
os.environ[offsite.ISSUE_ENV] = "me/private#7"
check("off without a token", not offsite.on())
os.environ[offsite.TOKEN_ENV] = "secret-token"
for bad in ("me/private", "https://evil.example/#7", "me/private#7/../../x"):
    os.environ[offsite.ISSUE_ENV] = bad
    check(f"off with a wrong issue ({bad})", not offsite.on())
os.environ[offsite.ISSUE_ENV] = "me/private#7"
os.environ["FEEDBACK_API_URL"] = f"http://127.0.0.1:{server.server_port}"

# Down, refused, or public: nothing is lost, and nothing leaks.
for code in (500, 401, 404):
    GitHub.fail = code
    check(f"a {code} stops it", str(code) in stopped())
GitHub.fail = 0
GitHub.private = False
check("a public repo gets nothing", "isn't private" in stopped() and not GitHub.comments)
GitHub.private = True
state = (data / offsite.SENT).read_text()
check("the last failure is kept, without the token or anyone's words", "isn't private" in state and "secret" not in state and "slow" not in state)

GitHub.moved = True
check("a redirect isn't taken for saved", "200" in stopped())
GitHub.moved, GitHub.cut = False, True
check("an answer that breaks off stops it", "couldn't reach" in stopped())
GitHub.cut = False

check("then all of it goes at once", offsite.send() == 3 and len(GitHub.comments) == 1)
got = offsite.parse(GitHub.comments)
check("and reads back as it was, oldest first", [r["row"].get("note") for r in got] == [NOTE, "fun", "fine"])
check("an eval rating says whose, which deck, which round",
      (got[1]["rater"], got[1]["slug"], got[1]["row"]["round"]) == ("r1", "meren", 5))
check("the old failure is cleared", "failed" not in json.loads((data / offsite.SENT).read_text()))
body = GitHub.comments[0].split("\n")
check("a note can't end the code block or call anyone", body.count("```") == 1 and body[-1] == "```" and all(x.startswith("{") for x in body[3:-1]))
check("nothing is sent twice", offsite.send() == 0 and len(GitHub.comments) == 1)

save("ratings", {"ts": 4, "commander": "Betor", "score": 2})
(data / "ratings.jsonl").open("a").write('{"ts": 5, "sco')
check("only what's new goes, and a half-written line waits", offsite.send() == 1)
(data / "evals/r1.json").write_text(json.dumps({"meren": {"scores": {"overall": 3}, "note": "less fun", "ts": 9}}))
check("a changed eval rating goes again", offsite.send() == 1 and offsite.parse(GitHub.comments)[-1]["row"]["note"] == "less fun")

# Guests' stars go along, at most one comment an hour with at most 50 of them, and never hold up the rest.
for i in range(60):
    save("public-ratings", {"ts": 50 + i, "source": "showcase", "slug": "meren", "score": 4})
save("feedback", {"ts": 49, "note": "with the stars"})
n = len(GitHub.comments)
check("stars go in a comment of their own", (offsite.send(), len(GitHub.comments) - n) == (51, 2))
save("feedback", {"ts": 49.5, "note": "an hour hasn't passed"})
check("the rest of the stars wait, a note doesn't", (offsite.send(), offsite.send(), len(GitHub.comments) - n) == (1, 0, 3))
st = json.loads((data / offsite.SENT).read_text())
(data / offsite.SENT).write_text(json.dumps({**st, "public_at": time.time() - offsite.PUBLIC_EVERY - 1}))
check("an hour later they go", (offsite.send(), offsite.send()) == (10, 0))

# A lot at once, GitHub giving out halfway, and the file of sent ids lost.
(data / "ratings.jsonl").write_text("")
for i in range(120):
    save("ratings", {"ts": 100 + i, "score": 3, "note": "x" * 400})
for i in range(3):
    save("feedback", {"ts": 300 + i, "note": "é\n\"" * 7000})
GitHub.fail_from = len(GitHub.comments) + 2
check("it stops halfway", "500" in stopped())
GitHub.fail_from = None
check("and picks up where it was", 0 < offsite.send() < 123)
total = len(offsite.parse(GitHub.comments))
check("everything arrived", total == 5 + 62 + 123)
(data / offsite.SENT).unlink()
offsite.send()
check("rows sent twice count once", len(offsite.parse(GitHub.comments)) == total)
check("text around the rows, or a changed row, is left out", offsite.parse(['hello\n{"id": "1", "row": {}}\n{oops']) == [])

# The site's side: a save returns at once however slow GitHub is, and the sender goes on by itself.
save("feedback", {"ts": 999, "note": "after the nudge"})
GitHub.slow = 3
n = len(GitHub.comments)
t = time.time()
out = subprocess.run([sys.executable, "-c", "import offsite; offsite.nudge(); print('saved')"], cwd=tmp / "pipeline",
                     capture_output=True, text=True, timeout=20)
took = time.time() - t
check("a save doesn't wait for GitHub", out.stdout == "saved\n" and len(GitHub.comments) == n and took < 2.5)
# While GitHub hangs, a busy hour doesn't pile up: one sends, one waits, the rest leave.
crowd = [subprocess.Popen([sys.executable, "offsite.py", "send"], cwd=tmp / "pipeline", stdout=subprocess.DEVNULL) for _ in range(12)]
time.sleep(1.5)
check("at most one waits behind the one sending", sum(p.poll() is None for p in crowd) <= 2)
for _ in range(300):
    if len(GitHub.comments) > n:
        break
    time.sleep(0.05)
check("and it arrives on its own", offsite.parse(GitHub.comments[n:])[-1]["row"]["note"] == "after the nudge")
for p in crowd:
    p.wait(timeout=20)
GitHub.slow = 0

# The three places that save. A sender that can't even start changes nothing for them.
import evals  # noqa: E402
import feedback  # noqa: E402
import ratings  # noqa: E402

site = tmp / "site"
(site / "evals").mkdir(parents=True)
(site / "decks").mkdir()
(site / "decks/meren.json").write_text('{"name": "Meren", "slug": "meren"}')
ratings.LOG, feedback.LOG = site / "ratings.jsonl", site / "feedback.jsonl"
evals.DATA, evals.DIR, evals.STATE = site, site / "evals", site / "evals/state.json"
nudges = []
real, offsite.nudge = offsite.nudge, lambda: nudges.append(1)
ratings.rate("deck", "Meren", 4)
feedback._log({"commander": "Meren", "note": "x"})
kind = evals._kind(evals._deck("meren"), {})
evals.submit("r1", "meren", {k: 4 for k, _ in evals.CRITERIA[kind]})
check("a star rating, a card note and an eval rating each start it", len(nudges) == 3)
offsite.nudge = real
popen, offsite.subprocess.Popen = offsite.subprocess.Popen, lambda *a, **k: (_ for _ in ()).throw(OSError("no more processes"))
ratings.rate("deck", "Meren", 5)
offsite.subprocess.Popen = popen
check("a rating is saved even if the sender can't start", len(ratings.LOG.read_text().splitlines()) == 2)

check("the token went only in the header", GitHub.seen == {"Bearer secret-token"} and "secret-token" not in "".join(GitHub.comments))
server.shutdown()
shutil.rmtree(tmp, ignore_errors=True)
if fails:
    print("\n".join(f"FAIL {f}" for f in fails), file=sys.stderr)
    sys.exit(1)
print("offsite_check: ok")
