#!/usr/bin/env bash
# Copy what people have saved on the live site to this computer. Run it with each deploy (README, "Copies of the
# site's data"):   bash scripts/site-copy.sh && fly deploy --ha=false
#
# Copies go to ~/transmute-copies (or $TRANSMUTE_COPIES), one dated file each, about 1 MB. Outside the repo on purpose:
# they hold people's typed feedback. A copy gets its name only once it has arrived whole, and earlier ones are
# never touched. A file that was already broken on the site is copied as it is, with a warning. It brings its own backup.py along, so it works whatever version the site runs.
# Needs: fly, signed in (fly auth login). Changes nothing on the site, but wakes it for a few minutes if it's asleep.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
dir="${TRANSMUTE_COPIES:-$HOME/transmute-copies}"
[ "${dir#/}" != "$dir" ] || { echo "site-copy: TRANSMUTE_COPIES must be a full path, outside the repo" >&2; exit 1; }
stop() {
  echo "site-copy: $1" >&2
  echo "No copy was made. Earlier ones in $dir are as they were." >&2
  exit 1
}

FLY=$(command -v fly || command -v flyctl) || stop "flyctl isn't installed: https://fly.io/docs/flyctl/install/"
host=$("$FLY" status --json | python3 -c '
import json, sys
s = json.load(sys.stdin)
print(s.get("Hostname") or (s["Name"] + ".fly.dev" if s.get("Name") else ""))') || stop "couldn't ask Fly about the site. Signed in? (fly auth login)"
[ -n "$host" ] || stop "Fly didn't say what the site's address is"

# Fly's ssh doesn't wake a sleeping machine; opening the site does.
curl --fail --silent --show-error --max-time 60 --retry 4 --retry-delay 5 --retry-all-errors -o /dev/null \
  "https://$host/api/health" || stop "the site didn't answer at https://$host"

name="transmute-$(date +%Y-%m-%d-%H%M%S)"
there="/tmp/$name-$$" # on the machine's own disk, not the volume
mkdir -p "$dir"
part=$(mktemp -d "$dir/.part-XXXXXX")
tidy() {
  rm -rf "$part"
  "$FLY" ssh console -q -C "rm -f $there.py $there.tar.gz" >/dev/null 2>&1 || true
}
trap tidy EXIT

"$FLY" ssh sftp put scripts/backup.py "$there.py" -q >/dev/null || stop "couldn't reach the site's machine"
"$FLY" ssh console -q -C "python3 $there.py create $there.tar.gz --data /app/data" || stop "the site couldn't pack its data"
"$FLY" ssh sftp get "$there.tar.gz" "$part/copy.tar.gz" -q >/dev/null || stop "the download failed"
what=$(python3 scripts/backup.py check "$part/copy.tar.gz") || stop "the copy that arrived isn't whole"
echo "$what"
[ ! -e "$dir/$name.tar.gz" ] || stop "$name.tar.gz is already there"
mv "$part/copy.tar.gz" "$dir/$name.tar.gz"
echo "Saved to $dir/$name.tar.gz"
if [[ "$what" == *Damaged* ]]; then
  echo "WARNING: the damaged file(s) above are broken on the site itself. Put them back from an earlier copy: README, --only." >&2
fi
