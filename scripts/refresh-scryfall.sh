#!/bin/sh
# Keep the live card data current (new sets, prices). Run in the background by scripts/fly-start.sh: once at boot,
# then every 24 hours while the machine is up. fetch.py skips files under a day old, so a boot soon after the last
# refresh costs nothing. When it downloads (about 90 MB), every collection's card base and Collection page are
# rebuilt; deck builds in the meantime still read the old cache until the new one is written.
cd "$(dirname "$0")/.." || exit 0
PY="${PYTHON:-python3}"
while :; do
  # The card cache is keyed on the bulk files' times and sizes (cardbase._inputs), so any download means a rebuild.
  before=$(ls -l --time-style=+%s data/scryfall/*.jsonl.gz 2>/dev/null)
  if nice -n 10 "$PY" pipeline/fetch.py; then
    if [ "$before" != "$(ls -l --time-style=+%s data/scryfall/*.jsonl.gz 2>/dev/null)" ]; then
      nice -n 10 "$PY" pipeline/api.py refresh >/dev/null && echo "refresh-scryfall: rebuilt the owner's collection"
      for csv in data/collections/*.csv; do
        [ -e "$csv" ] || continue
        id=$(basename "$csv" .csv)
        TRANSMUTE_COLLECTION="$id" nice -n 10 "$PY" pipeline/api.py refresh >/dev/null && echo "refresh-scryfall: rebuilt $id"
      done
    fi
  else
    echo "refresh-scryfall: download failed; keeping the current card data"
  fi
  [ "$1" = "--once" ] && exit 0
  sleep 86400
done
