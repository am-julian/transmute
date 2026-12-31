#!/usr/bin/env bash
# Fast checks for Transmute: pipeline syntax, card rules, TypeScript types, lint. No Claude API calls.
# Used by `npm test` and by the Stop hook in .claude/settings.json.
set -uo pipefail
cd "$(dirname "$0")/.."
failed=()

echo "== python syntax (every pipeline script compiles)"
python3 -m py_compile pipeline/*.py scripts/*.py || failed+=("python syntax")

echo "== links_check (reading card links from game logs, seeded hands)"
python3 pipeline/links_check.py || failed+=("links_check")
echo "== naming_check (deck titles, upgrade links, slugs)"
python3 pipeline/naming_check.py || failed+=("naming_check")
echo "== suggest_check (what the entry box suggests as you type)"
python3 pipeline/suggest_check.py || failed+=("suggest_check")
echo "== lessons (data/lessons/_all.json is a list of different, non-empty lessons)"
python3 -c 'import json
l = json.load(open("data/lessons/_all.json"))["lessons"]
assert l and all(isinstance(x, str) and x.strip() for x in l), "every lesson must be text"
assert len(set(l)) == len(l), "a lesson is in there twice"' || failed+=("lessons")
echo "== swap_check (Replace changes one card; old decks keep their plan)"
python3 pipeline/swap_check.py || failed+=("swap_check")
echo "== collection_check (your own card list: starts as the sample, is never overwritten, never in git)"
python3 pipeline/collection_check.py || failed+=("collection_check")
echo "== upgrade_check (Upgrade: a free deck is never changed by a buy, no upgrade is overwritten)"
python3 pipeline/upgrade_check.py || failed+=("upgrade_check")
echo "== import_check (a pasted list: who leads it, what is refused before Claude is asked)"
python3 pipeline/import_check.py || failed+=("import_check")
echo "== preview_check (the reveal card shows the deck that gets saved)"
python3 pipeline/preview_check.py || failed+=("preview_check")
echo "== bracket_check (the estimated bracket: Wizards' rules, which combos count, each list looked up once)"
python3 pipeline/bracket_check.py || failed+=("bracket_check")
echo "== resume_check (a cut-off plan draft is picked up, not paid for twice)"
python3 pipeline/resume_check.py 2>/dev/null || failed+=("resume_check")

echo "== lab_check (the sim lab: no API credits, exact versions, merged logs)"
python3 pipeline/lab_check.py || failed+=("lab_check")

echo "== strength_check (the north star, who plays, new commanders)"
python3 pipeline/strength_check.py || failed+=("strength_check")

echo "== days_check (hit rate by day, the Claude guardrail)"
python3 pipeline/days_check.py || failed+=("days_check")

echo "== predict_check (blind predictions of each new deck, and their score)"
python3 pipeline/predict_check.py || failed+=("predict_check")

echo "== leaders_check (the commanders that lead the most decks, and picking from them)"
python3 pipeline/leaders_check.py || failed+=("leaders_check")

echo "== split_check (three ways to build: who gets which, what changes, the comparison)"
python3 pipeline/split_check.py || failed+=("split_check")

echo "== recap_check (the sim recap email)"
python3 pipeline/recap_check.py || failed+=("recap_check")
echo "== offsite_check (feedback's second home: a save never waits for it, nothing lost while it's down)"
python3 pipeline/offsite_check.py || failed+=("offsite_check")
echo "== access_check (owner, rater, public-demo guest: who may call and open what)"
node --experimental-strip-types --no-warnings scripts/access_check.mjs || failed+=("access_check")
echo "== type_check (text sizes stay on the brand's scale)"
node scripts/type_check.mjs || failed+=("type_check")
echo "== deck_check (what the deck page says: strengths, what an upgrade changed)"
node --experimental-strip-types --no-warnings scripts/deck_check.mjs || failed+=("deck_check")
echo "== backup_check (a copy of the site's data: nothing missed, a damaged one refused, a restore and its undo)"
python3 scripts/backup_check.py || failed+=("backup_check")
echo "== site_copy_check (bringing a copy home: a failed one never touches the earlier ones)"
bash scripts/site_copy_check.sh || failed+=("site_copy_check")
echo "== blind_check (an eval round: no scores to raters, everything to the owner)"
python3 pipeline/blind_check.py || failed+=("blind_check")
echo "== showcase_check (a guest on the owner's decks: only links that open, none of the owner's own words)"
python3 pipeline/showcase_check.py || failed+=("showcase_check")
echo "== analytics_check (server events: off without a key, listed properties only, never in a request's way)"
node --experimental-strip-types --no-warnings scripts/analytics_check.mjs || failed+=("analytics_check")

echo "== lessonlab_check (lessons tested all at once: the coins, the result, a whole round with made-up games)"
python3 pipeline/lessonlab_check.py || failed+=("lessonlab_check")

echo "== ab_check (A/B tests between two versions of a deck)"
python3 pipeline/ab_check.py || failed+=("ab_check")

echo "== lessontest_check (lesson tests: what may be tested, the result at 300 pairs, the PR's two files)"
python3 pipeline/lessontest_check.py || failed+=("lessontest_check")

echo "== stylelab_check (playstyle tests and the 2027 game budget: the clock, the checks on a deck, the games, a pause)"
python3 pipeline/stylelab_check.py || failed+=("stylelab_check")

if [ -f data/scryfall/oracle-cards.jsonl.gz ]; then
  echo "== rules_check (card rules)"
  python3 pipeline/rules_check.py || failed+=("rules_check")
else
  echo "== rules_check skipped: no card data yet (run: npm run index)" >&2
fi

if [ -d node_modules ]; then
  echo "== typecheck"
  npx --no-install tsc --noEmit || failed+=("typecheck")
  echo "== lint"
  npx --no-install eslint . || failed+=("lint")
else
  echo "== typecheck and lint: node_modules missing, run: npm ci" >&2
  failed+=("node_modules missing (run npm ci)")
fi

if [ ${#failed[@]} -gt 0 ]; then
  echo "FAILED: ${failed[*]}" >&2
  exit 1
fi
echo "All checks passed."
