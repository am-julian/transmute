#!/usr/bin/env bash
# Claude Code hook. Stop: Claude may not end its turn while `npm test` fails.
#   - Skips when nothing changed since the last green run, or since the session
#     started (so tests that were already red don't block ordinary Q&A turns).
#   - Each block hands the failure back to Claude to fix. It gives up when Claude
#     stops 3 times in a row WITHOUT changing anything (stuck), or after
#     STOP_HOOK_MAX_BLOCKS failing stops since the last green run (default 100).
#   - Giving up isn't silent: Claude is blocked once more and asked for a hand-off
#     (what fails, what it assumed, what it needs from the owner); the next stop is allowed.
# SessionStart (`--baseline`): records the tree as it was when the session began.
cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/..}" || exit 0
input=$(cat)
session=$(printf '%s' "$input" | python3 -c 'import sys,json; print(json.load(sys.stdin).get("session_id") or "x")' 2>/dev/null || echo x)
state="${TMPDIR:-/tmp}/transmute-stop-hook-$session"
mkdir -p "$state"

# Fingerprint of the working tree: HEAD, tracked changes, and untracked files (names and
# contents, any characters in the name). Portable: python3 and git only.
tree=$(python3 - <<'PY' 2>/dev/null
import hashlib, subprocess
run = lambda *a: subprocess.run(a, capture_output=True).stdout
h = hashlib.sha1(run("git", "rev-parse", "HEAD") + run("git", "diff", "HEAD", "--binary"))
for name in run("git", "ls-files", "-z", "--others", "--exclude-standard").split(b"\0"):
    if name:
        h.update(name + b"\0")
        try:
            h.update(open(name, "rb").read())
        except OSError:
            pass
print(h.hexdigest())
PY
)

if [ "${1:-}" = "--baseline" ]; then
  [ -n "$tree" ] && [ ! -f "$state/baseline" ] && echo "$tree" > "$state/baseline"
  exit 0
fi

clear() { rm -f "$state/total" "$state/stuck" "$state/lastfail" "$state/handoff"; }

# A hand-off was requested on the previous stop: let Claude stop, whatever it changed.
if [ -f "$state/handoff" ]; then
  clear
  echo '{"systemMessage":"npm test still fails; Claude wrote a hand-off and stopped. Run npm test to see why."}'
  exit 0
fi

if [ -n "$tree" ]; then
  [ -f "$state/green" ] && [ "$(cat "$state/green")" = "$tree" ] && exit 0
  [ -f "$state/baseline" ] && [ "$(cat "$state/baseline")" = "$tree" ] && exit 0
fi

if out=$(npm test --silent 2>&1); then
  [ -n "$tree" ] && echo "$tree" > "$state/green"
  clear
  exit 0
fi

total=$(( $(cat "$state/total" 2>/dev/null || echo 0) + 1 ))
echo "$total" > "$state/total"
if [ -n "$tree" ] && [ -f "$state/lastfail" ] && [ "$(cat "$state/lastfail")" = "$tree" ]; then
  stuck=$(( $(cat "$state/stuck" 2>/dev/null || echo 1) + 1 ))
else
  stuck=1
fi
echo "$tree" > "$state/lastfail"; echo "$stuck" > "$state/stuck"

max="${STOP_HOOK_MAX_BLOCKS:-100}"
if [ "$stuck" -ge 3 ] || [ "$total" -gt "$max" ]; then
  touch "$state/handoff"
  { echo "npm test still fails and more attempts aren't helping. Stop trying to fix it."
    echo "Before you stop, write a hand-off for the owner: what still fails and why you think so,"
    echo "every assumption you made to keep going, and a numbered list of what you need from them."
    echo "Commit and push your work first. Then stop; you won't be blocked again."
    echo "$out" | tail -25; } >&2
  exit 2
fi
{ echo "npm test failed (block $total of $max since last green; $stuck of 3 stops with no change). Fix it before stopping:"
  echo "$out" | tail -40; } >&2
exit 2
