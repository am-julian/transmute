#!/usr/bin/env bash
# Checks for scripts/site-copy.sh, with stand-ins for fly and curl: "the site" is a folder. No network.
set -uo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export SITE="$tmp/site" CASE=ok TRANSMUTE_COPIES="$tmp/my copies" # a space, as in many people's folders
mkdir -p "$SITE/data/decks" "$SITE/tmp" "$tmp/bin"
echo '{}' >"$SITE/data/decks/a.json"
echo '{"score": 4, "note": "private words"}' >"$SITE/data/ratings.jsonl"

cat >"$tmp/bin/curl" <<'X'
#!/usr/bin/env bash
[ "$CASE" != asleep ]
X
cat >"$tmp/bin/fly" <<'X'
#!/usr/bin/env bash
here() { echo "${1/#\/tmp\//$SITE/tmp/}"; }
case "$1 ${2:-} ${3:-}" in
  "status --json ") [ "$CASE" != signed-out ] && echo '{"Name": "transmute", "Hostname": "transmute.example"}' ;;
  "ssh sftp put") [ "$CASE" != no-ssh ] && cp "$4" "$(here "$5")" ;;
  "ssh sftp get")
    [ "$CASE" != no-download ] || exit 1
    [ ! -e "$5" ] || exit 1 # like the real one
    if [ "$CASE" = cut-off ]; then head -c 200 "$(here "$4")" >"$5"; else cp "$(here "$4")" "$5"; fi ;;
  "ssh console -q")
    cmd="${5//\/tmp\//$SITE/tmp/}"
    [ "$CASE" != no-pack ] || [ "${cmd#python3}" = "$cmd" ] || exit 1
    ${cmd//\/app\/data/$SITE/data} ;;
  *) echo "unexpected: fly $*" >&2; exit 9 ;;
esac
X
chmod +x "$tmp/bin/"*
export PATH="$tmp/bin:$PATH"
fails=0
check() { if ! eval "$2"; then echo "FAIL $1" >&2; fails=1; fi; }
run() { bash scripts/site-copy.sh >"$tmp/out" 2>&1; }
copies() { find "$TRANSMUTE_COPIES" -type f 2>/dev/null | sort | xargs -I{} cksum "{}"; }

run; got=$?
check "a copy is made" '[ $got = 0 ] && [ "$(copies | wc -l)" -eq 1 ]'
file=$(find "$TRANSMUTE_COPIES" -name "transmute-*.tar.gz")
check "it restores to what the site has" 'python3 scripts/backup.py restore "$file" --data "$tmp/back" --apply >/dev/null && diff -r "$SITE/data" "$tmp/back"'
check "only I can read it" '[ -n "$(find "$file" -perm 600)" ]'
check "nobody's words are printed" '! grep -q "private words" "$tmp/out"'
check "nothing is left on the machine" '[ -z "$(ls "$SITE/tmp")" ]'

before=$(copies)
for CASE in signed-out asleep no-ssh no-pack no-download cut-off; do
  run; got=$?
  check "$CASE: it fails, so a deploy after && doesn't run" '[ $got != 0 ]'
  check "$CASE: it says no copy was made" 'grep -q "No copy was made" "$tmp/out"'
  check "$CASE: the earlier copy is as it was, with nothing half-made beside it" '[ "$(copies)" = "$before" ] && [ "$(ls -A "$TRANSMUTE_COPIES" | wc -l)" -eq 1 ]'
done
CASE=ok; sleep 1; run
check "the next one is added beside it" '[ "$(copies | wc -l)" -eq 2 ] && [ "$(copies | grep -cF "$before")" -eq 1 ]'
echo '{"never": [' >"$SITE/data/prefs.json"
sleep 1; run; got=$?
check "a file that's broken on the site: still copied, with a warning last" '[ $got = 0 ] && tail -1 "$tmp/out" | grep -q "^WARNING"'
TRANSMUTE_COPIES=copies run; got=$?
check "a folder inside the repo is refused" '[ $got != 0 ] && [ ! -e copies ]'
[ $fails = 0 ] && echo "site_copy_check: ok"
exit $fails
