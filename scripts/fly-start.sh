#!/bin/sh
# Fly start. The volume is mounted at /app/data. On its first boot, copy in the seed baked into the image
# (decks, plans, evals, prefs, collection, Scryfall). After that the volume is the source of truth for everything
# the site writes (ratings, feedback, prefs and votes, eval ratings, uploaded collections): redeploys never
# overwrite those.
set -e
if [ ! -e /app/data/.seeded ]; then
  cp -a /app/seed/. /app/data/
  touch /app/data/.seeded
  echo "fly-start: seeded /app/data from the image"
fi
# Every boot: bring the code-owned data (decks, plans, lessons, card-fit cache, eval rounds, demo_owned.csv, ...)
# up to this image's seed, so re-planned decks reach the site. Only files this image changed are copied, anything
# it overwrites is backed up to data/.seed-backup/, and runtime files are never touched: see scripts/seed_refresh.py.
# A failure here is logged and the site starts on the data it has.
"${PYTHON:-python3}" scripts/seed_refresh.py /app/seed /app/data || echo "fly-start: seed refresh failed; starting with the volume as it is"
# Friends' collections (data/collections/<id>.csv) are gitignored: build any that are missing from the card lists
# kept in the repo (data/collection-sources/<id>/, pipeline/friend_collection.py). An existing one is left alone.
for src in /app/data/collection-sources/*/; do
  id=$(basename "$src")
  [ -d "$src" ] && [ ! -e "/app/data/collections/$id.csv" ] || continue
  mkdir -p /app/data/collections
  "${PYTHON:-python3}" pipeline/friend_collection.py "$id" || echo "fly-start: could not build the $id collection"
done
# Scryfall data: refreshed at boot and daily after that, in the background (scripts/refresh-scryfall.sh).
sh scripts/refresh-scryfall.sh &
# Ratings and feedback that couldn't reach their second home last time (pipeline/offsite.py; off unless it's set up).
"${PYTHON:-python3}" pipeline/offsite.py send &
# Two-card combos of decks nobody has looked up yet, for their estimated bracket (pipeline/bracket.py).
"${PYTHON:-python3}" pipeline/bracket.py combos &
exec npx next start -H 0.0.0.0 -p "${PORT:-8080}"
