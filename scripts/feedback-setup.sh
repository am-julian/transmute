#!/usr/bin/env bash
# Turn on the second home for ratings and card feedback (README, "Feedback's second home"). Run it from the repo, signed
# in to fly, with the private issue it should use:   bash scripts/feedback-setup.sh owner/repo#12
# It asks for the token without showing it, checks it can write to that issue (one short comment), and sets both as Fly secrets, live from the
# next `fly deploy`. Nothing is saved on this computer. To turn it off:
#   fly secrets unset FEEDBACK_GITHUB_ISSUE FEEDBACK_GITHUB_TOKEN
set -euo pipefail
cd "$(dirname "$0")/.."
issue="${1:-}"
[[ "$issue" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]+$ ]] || { echo "Usage: bash scripts/feedback-setup.sh owner/repo#12" >&2; exit 1; }
FLY=$(command -v fly || command -v flyctl) || { echo "Install flyctl first: https://fly.io/docs/flyctl/install/" >&2; exit 1; }
"$FLY" auth whoami >/dev/null || { echo "Sign in first: fly auth login" >&2; exit 1; }

echo "Make the token on GitHub: Settings > Developer settings > Fine-grained tokens > Generate new token."
echo "  Only select repositories: ${issue%#*}.  Repository permissions: Issues, Read and write.  Nothing else."
read -rsp "Paste it here (it won't show): " token
echo
[[ "$token" =~ ^github_pat_[A-Za-z0-9_]+$ ]] || { echo "That isn't a fine-grained token (they start with github_pat_). Nothing was set." >&2; exit 1; }

get() { printf 'Authorization: Bearer %s\n' "$token" | curl --fail --silent --max-time 30 -H @- "https://api.github.com/repos/$1"; }
private=$(get "${issue%#*}" | python3 -c 'import json, sys; print(json.load(sys.stdin).get("private"))' 2>/dev/null) || { echo "GitHub doesn't let that token see ${issue%#*}. Nothing was set." >&2; exit 1; }
[ "$private" = True ] || { echo "${issue%#*} isn't private. Nothing was set." >&2; exit 1; }
# A real comment: a token that can only read would pass every other test and then never save anything.
saved=$(printf 'Authorization: Bearer %s\n' "$token" | curl --silent --max-time 30 -o /dev/null -w '%{http_code}' -H @- \
  -d '{"body": "Set up. Ratings and card feedback from the site will follow here."}' \
  "https://api.github.com/repos/${issue%#*}/issues/${issue#*#}/comments") || true
[ "$saved" = 201 ] || { echo "That token can't write to $issue (it needs Issues: Read and write). Nothing was set." >&2; exit 1; }

printf 'FEEDBACK_GITHUB_ISSUE=%s\nFEEDBACK_GITHUB_TOKEN=%s\n' "$issue" "$token" | "$FLY" secrets import --stage >/dev/null
echo "Set on Fly. It starts with the next deploy, and first sends everything saved so far."
