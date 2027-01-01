# Guide

How to host it, use it and find your way around the code. Start with the [README](../README.md).

## Hosting on Fly.io

One machine with auto-stop (it sleeps when nobody's using it and wakes in a few seconds), a 1.5 GB VM, and `data/` on a Fly volume. The image is built from `Dockerfile`; Scryfall data downloads once at build time. On its first boot the volume is seeded from the `data/` you deploy from (decks, plans, evals, prefs, collection). After that the volume is the source of truth for what the site writes (ratings, feedback, prefs and votes, eval ratings, uploaded collections), and every boot brings the code-owned data (decks, plans, lessons, eval rounds, `demo_owned.csv`) up to the deployed image: only files the new image changed are copied, never over a newer edit made on the site and never bringing back a file the site deleted, and what they replace is backed up to `data/.seed-backup/` (`scripts/seed_refresh.py`). At most `PIPELINE_CONCURRENCY` (default 3) builds and Claude calls run at once, plus `PIPELINE_FAST_CONCURRENCY` (default 1) quick reads; more requests wait their turn.

**Sign-in.** Everyone signs in on `/login` with a code. Set these as Fly secrets:

- `OWNER_PASSWORD`: yours, full access (8+ characters).
- `OWNER_ID` and `OWNER_NAME` (optional, no secrets, so they can go in `fly.toml` under `[env]`): the id your ratings are saved under (`data/evals/<id>.json`, `owner` unless set) and what the site calls you when a rater is looking ("Only Robin can do that"). Set the id before you save anything: what was saved under another one isn't found.
- `RATERS`: one personal code per rater, e.g. `{"r1": {"name": "Rater 1", "code": "long-random-code"}}` (ids lowercase, not your own id, `owner`, `claude` or `agent`). Raters rate decks on `/eval`, can look around the rest of the app, and can build decks (see *Playgroup rounds* below); their ratings go to `data/evals/<id>.json`. After rating a deck they see Claude's, the blind agent's and the score, never each other's or yours. Changing a saved deck, a setting or the collection returns 403 for them. Remove someone from `RATERS` to sign them out.
- `SESSION_SECRET`: 32+ random characters (`openssl rand -hex 32`). Changing it signs everyone out.
- `ANTHROPIC_API_KEY`: a key from its own Console workspace with a monthly spend limit. With it set, plans and notes go through the API (Sonnet 5.5 for plans, Haiku 5.5 for notes) instead of the `claude` CLI.

With no `OWNER_PASSWORD` the app is open, which is how it runs locally. On Fly it refuses everyone until the secrets are set.

**First deploy** (after `fly auth login`):

```bash
fly launch --no-deploy --copy-config   # pick the app name; keep fly.toml
fly volumes create transmute_data --size 1 --region iad
fly secrets set OWNER_PASSWORD=... SESSION_SECRET=$(openssl rand -hex 32) ANTHROPIC_API_KEY=... RATERS='{...}'
fly deploy --ha=false                   # one machine: the volume belongs to it
```

### Copies of the site's data

What people save on the site (star ratings, card feedback, eval ratings, prefs, decks, plans, uploaded collections) lives on one Fly volume. Bring a copy home each time you deploy:

```bash
bash scripts/site-copy.sh && fly deploy --ha=false
```

It saves one dated file, about 1 MB, in `~/transmute-copies`: outside the repo, because it holds people's typed feedback. It counts only once it has arrived whole, a file that's broken on the site itself gets a warning, earlier copies are never touched, and if the copy fails the deploy doesn't run. It's everything under `data/` except what can be downloaded or rebuilt (`SKIP` in `scripts/backup.py`), so a new kind of file is included by itself. Fly secrets, raters' codes included, aren't in it.

You can lose at most what was saved since the last copy. Fly's own daily snapshots (kept 5 days) are the other net.

**Put a copy back:**

```bash
f=~/transmute-copies/transmute-<date>.tar.gz
python3 scripts/backup.py check $f
# Open the site to wake the machine, then:
fly ssh sftp put $f /app/data/restore.tar.gz
fly ssh console -C "python3 /app/scripts/backup.py restore /app/data/restore.tar.gz"           # shows what would change
fly ssh console -C "python3 /app/scripts/backup.py restore /app/data/restore.tar.gz --apply"   # does it
fly ssh console -C "rm /app/data/restore.tar.gz"
fly machine restart
```

- To bring back only some of it, add `--only`, e.g. `--only ratings.jsonl feedback.jsonl`.
- A restore first saves what was there and prints the command that undoes it.
- If the volume itself is gone: `fly volumes create transmute_data --size 1 --region iad`, `fly deploy --ha=false`, then the steps above.

**Running a rating round:** start it on the site (Eval → Turn eval mode on) or `fly ssh console -C "python3 pipeline/evals.py start"`. Ratings stay on the volume; copy them home with `fly ssh sftp get /app/data/evals/<id>.json`.

**Playgroup rounds (round 6 on):** assign decks per rater with `python3 pipeline/evals.py assign '{"r1": ["slug-a", "slug-b"], ...}'`, then start the round. Each rater sees only their decks and answers five questions (plan, cards, function, upgrades, overall); you see every deck, and `python3 pipeline/evals.py results` prints everyone's ratings. Raters can browse the rest of the app and build decks from your collection to playtest (Transmute and Upgrade, with Claude writing the plan for a new commander, up to `RATER_PLANS_PER_DAY` a day each, default 5). Their decks are saved as theirs ("by r1" in the deck list) and never over yours. Anything that edits a saved deck is greyed out with a hover note (`src/components/locked.tsx`) and refused by `/api/brew` (`RATER_OPS` in `src/lib/access.ts`). `data/demo_owned.csv` marks extra cards as owned for a demo without touching the ManaBox export; delete it to undo.

**More collections:** put another person's list at `data/collections/<id>.csv` (ManaBox columns; `Name`, `Quantity`, `Set code`, `Collector number` are enough; not in git) and the header shows a Collection switch, to you and to the rater with that id only (R1 signs in as `r1`); decks tied to it (`"collection": "R1"`) follow the same rule. Each collection has its own card cache, decks folder (`data/decks/<id>/`) and Collection page (`data/collection--<id>.json`, built by `TRANSMUTE_COLLECTION=<id> python3 pipeline/api.py` with `{"op":"refresh"}`). The eval round's decks always come from `data/decks/`.

**Feedback's second home** (off until it's set up): star ratings, card feedback and eval ratings are also saved, as they come in, to one private GitHub issue (`pipeline/offsite.py`). The files on the volume stay the site's record: if GitHub is slow or down, the save works as always and what's missing goes with the next save or the next start. To set it up: run `bash scripts/feedback-setup.sh owner/repo#12` (it asks for a GitHub token that can only touch this repo's issues), then deploy. The first start also sends everything saved before. `fly ssh console -C "python3 /app/pipeline/offsite.py status"` says what's waiting, e.g. once the token has expired. `python3 pipeline/offsite.py pull --issue owner/repo#12` prints it all as JSON lines, anywhere `gh` is signed in (guests' stars only with `--public`: they are never lessons). An issue holds 2,500 comments, and each save is about one.

**Import and Upgrade:** *Import deck* on the Brew page saves a pasted list exactly as listed (Moxfield, Archidekt, ManaBox or plain lines). The commander is the one the list marks, else the first two rows when they are partners, else the first row. A list that isn't a legal 100 is refused before Claude is asked, with everything wrong with it named (`decklist.check_list`). *Upgrade* on any deck suggests swaps, from the binder first, then buys up to a budget ($0 = binder only), and you can change what each one takes out. Applied swaps keep every other card. A free deck with a card to buy among them stays as it is and an upgraded copy is saved beside it; any other deck changes in place, and its old version goes to `data/decks/history/`. An imported deck gets its own plan, drafted from the list rather than the commander alone, built around the combos [Commander Spellbook](https://commanderspellbook.com) finds in it (`pipeline/spellbook.py`; only card names are sent). Combo pieces are never cut, and Upgrade offers only swaps worth a full point on an imported deck. Tutors count in the score as a copy of the best card they can fetch (Demonic Tutor anything, Chord of Calling a creature). Both are owner-only (`pipeline/decklist.py`).

Known limit: Claude calls still run inside the request, which is stopped after 10 minutes (`PIPELINE_TIMEOUT_SECONDS`), so a brand-new plan can time out. A request that may draft a plan gets the 10 minutes; others keep 280 seconds. A cut-off draft keeps the answers Claude already gave, and the next try picks up from there (`pipeline/plan.py`). Each call's time is logged in `data/plan-timings.jsonl`.

## The public demo

Off unless `PUBLIC_DEMO=1` is set. With it on, someone who isn't signed in is a guest: they can build a commander from
a sample collection (`data/collections/demo.csv`, written by `python3 pipeline/demo_collection.py`), browse the
showcase (your sim-checked builds, read-only, at `/showcase/<slug>`). They can't reach your
collection, the eval, Claude, or anything that changes saved data; `/collection` and `/eval` still ask for a sign-in.

- **No Claude for guests.** They build only commanders whose game plan is already in `data/plans/`. To add one to the
  demo, open it yourself once (that writes its plan) and deploy.
- **Limits** (`src/lib/ratelimit.ts`, all settable, see `.env.example`): 30 readouts and builds per address per hour,
  1,500 a day for everyone, and guests share one pipeline slot of their own (`PIPELINE_GUEST_CONCURRENCY`), so a
  crowd gets "the demo is busy" instead of slowing you down.
- **Going live:** `fly secrets set PUBLIC_DEMO=1 SITE_URL=https://<your address>`. Turning it off again:
  `fly secrets unset PUBLIC_DEMO`.
- Every setting is listed in `.env.example`.

## Using it

- **Reveal** (home, `/`): one box for a commander or a playstyle.
  - **Commander**: a reveal card: the estimated bracket of a free build, and a one-line game plan. The first look takes up to a minute while Claude writes the plan; after that it's cached.
  - **Playstyle** ("goad", "aristocrats", "dragons", any creature type): the top 50 commanders for it, owned first, scored on generic tags in a few seconds. Pick one to see its card in a panel. While the list is open the box builds any commander *as that playstyle* (its own Claude plan, stored apart); **Switch playstyle** closes it.
  - **Transmute** builds the **free build** (owned cards only, always a full legal 100). **Upgrade · up to $100** builds the same deck improved with up to $100 of buys, buy list sorted by plan impact.
  - Every deck is saved under the box as a row (hover to delete).
- **Deck score** (0–100, `deckscore.py`): how good the 100 that was built is. **100 = the best deck the optimizer can build for this plan with every card in print** (your lands kept; cached in `data/cache/ceiling/`). Raw score: **Plan** 70% (per plan step, the deck's best cards for that step next to the best that exist in these colors; steps combine as a geometric mean so one weak link drags it down), **Staples** 15% (ramp, draw, removal, wipes, protection), **Mana** 15% (land count, curve, early plays, top end, colored sources vs. pips). The builder uses it to pick cards. It isn't a power level (a bracket 2 deck can score 100), so the pages don't show it: they name what the deck does well and badly (`src/lib/deck.ts`).
- **Estimated bracket** (2–5, `bracket.py`): the lowest bracket Wizards' rules of Dec 14, 2026 allow the list, and why. 1–3 Game Changers: 3. A fast-mana one, 4–6 of them, a two-card combo or several extra turns: 4. 7 or more, four fast-mana ones, or mass land denial: 5. None of these: 2. In 2 and 3 it may also say which end of the bracket the deck plays at, by its speed (average mana value and ramp) next to the 50 field precons (`bracket_speed.py` makes the cut-offs). Every page shows it as "Estimated bracket", a scale from 1 to 5, with Wizards' names (`NAMES`). A two-card combo counts when Commander Spellbook says it makes something infinite or wins the game, not when it's only a big hit. The deck page names each card behind the bracket. When Wizards changes its list, edit `GAME_CHANGERS`; `rules_check.py` says when Scryfall's flags differ. Hidden from raters during an eval round, like the score.
- **How a deck is built**: the greedy builder (`finish.py`) shapes it (staples that also serve the plan first, then plan steps, then open slots to the plan); then the **guarded swap pass** (`optimize.py`) swaps in owned cards while each swap raises the score. Guards: lands never move, fantasy cards and always-includes are never cut, payoff steps never drop under their minimum.
- **Upgrade**: the same pass on the free deck with cards you'd buy, best score gain per dollar (price floored at $1), up to $100. Each buy shows the card it replaces, biggest gain first.
- **Budget**: *Upgrade* on the deck page asks how much to spend ($0 to $250). Guests and raters get a one-tap upgrade up to $100.
- **Why it's here**: every card carries one line on why it's in the deck (plan steps it serves, staple jobs, your pick or a swap), shown when you hover it in the decklist.
- **Add a card** (`adds.py`): search any card in the colors and pick which of three suggested cuts it replaces, best cut first. Undo takes them out. Below: your priciest owned cards that fit the plan.
- **Deck page** (`/decks/<commander>`):
  - **A story, then the decklist.** Each chapter rises in as you scroll; **Skip to the decklist** jumps straight down.
    1. **The fantasy**: the moment the deck is built to have ("Mill a huge spell, reanimate it face down, connect, and cast it free"), with its **payoffs** as card images. Payoffs are the reason to play the deck; Claude's named fantasy cards come first, tagged if they're to buy or not in this build.
    2. **What it takes**: "To get there, the deck needs N things", one numbered beat per **enabler** step with its strongest cards. A step only flags itself when the deck is genuinely thin on it.
    3. **The support**: ramp, draw, removal, wipes, protection and lands, listing the staples that also push the plan (labelled with the step they push).
    4. **Decklist**: the 100 grouped by card type, Moxfield-style. Hover a line for the card image and its Payoff/Enabler and plan-step tags. Your changes (with Undo) are listed below it.
  - **Re-plan** (in the fantasy panel): tell Claude how to change the plan ("lean into equipment"), or leave it empty to redraft from scratch.
  - **Per card** (hover): **Replace** asks "Why? (optional)". With no reason it drops the card for this commander and pulls in the next-best owned card. With a reason, Claude reads it and decides to replace it, ban it everywhere, or keep it, and may add a lesson to the plan. Everything lands in **Your changes** with Undo.
  - Copy for Moxfield, Copy and open Moxfield, Download .txt, **Upgrade · up to $100** / **Free build** (switch modes), and **Rate this deck** 1–5.
- **Collection** (`/collection`): what's in the box; upload a new ManaBox CSV here to rebuild everything.
- **Exploration** (off the nav, still work by URL): `/archetypes` (themes you're deep in), `/find` (find a home for a card), `/build` (archetype-first core builder), `/shells` (rank up to 20 commanders by how complete their shell is).

## How it works

The Next app is a thin view. The logic is in `pipeline/` (Python), which the app calls through `pipeline/api.py` (JSON on stdin, JSON on stdout).

| File | Does |
|---|---|
| `fetch.py` | Downloads the Scryfall bulk files |
| `taxonomy.py` | Curated layer on top of Oracle tags: noise filters, themes and their sub-roles, deck roles, default targets |
| `overrides.csv` | Hand fixes when a tag is wrong or missing (add or remove a role, add a tag) |
| `cardbase.py` | Joins collection, cards and tags into one cached table (`data/cache/cardbase.pkl`) |
| `archetypes.py` | Scores themes by depth (payoffs, enablers), quality (EDHREC rank) and value; finds where their colors concentrate |
| `core.py` | Archetype, colors, budget and mode produce a ~70-card core: mana base plus role targets, theme-first, with suggested buys inside the budget |
| `commanders.py` | Ranks commanders by how many of your cards they make better (shared rare Oracle tags), owned first, with wider identities marked |
| `finish.py` | Commander plus core produce 100 cards, then validate (size, singleton, color identity, legality, 36 or more lands) and export for Moxfield |
| `home.py` | Find a home for one card, and list valuable cards that aren't in any deck |
| `shells.py` | Ranks up to 20 commanders by how complete their shell is: builds each one's ideal deck as if you owned everything, then scores how much of it (and of its on-plan cards) you own, with cost to finish and an owned-only build check |
| `plan.py` | Commander game plans: Claude (local `claude` CLI, Sonnet) reads the commander once and writes how the deck wins, 3-6 engine steps (enabler or payoff; matched by Oracle tags, rules-text phrases, type and mana-value limits; with target counts) and what to avoid. Broad role tags (`ramp`, `mana-dork`, `draw`, `removal`, …) are rejected in steps so a step names the exact effect. Cached in `data/plans/` (committed); the builder fills steps like role targets, stops a step pulling cards past 1.5× its target, and records which steps each card serves. Falls back to the `NEEDS` table without a plan |
| `swap.py` | One-card changes to a saved deck (Replace, Undo, Add a card): the best other card takes the slot, the other 99 stay, judged by the plan the deck was built with (`data/plans/old/` keeps replaced plans). Re-plan starts over |
| `waitlist.py` | `count`: how many people left an email to hear when Transmute opens (`data/waitlist.jsonl`; the addresses are never printed, and nothing sends email yet) |
| `feedback.py` | Replace (swap, and ban the card for this commander) and notes (Claude reads your reason after the swap, replies, and may pick a card that suits it better); log in `data/feedback.jsonl` |
| `playstyle.py` | Typed playstyle → plan steps: a curated catalog (goad, aristocrats, voltron, blink, …), creature types, then any Oracle tag or rules-text phrase. Playstyle lessons in `data/lessons/` |
| `readiness.py` | The reveal card: the free deck's score and the one-line plan per commander; top 50 for a playstyle (quick binder estimate) |
| `deckscore.py` | Scores a built deck: plan, staples and mana (curve, sources), with the weakest link. For the builder only: the pages don't show it |
| `bracket.py` | The estimated Commander bracket the pages lead with: Wizards' Game Changers, fast mana, two-card combos, extra turns and land denial, read off the list. Combos come from Commander Spellbook, once per list, in the background |
| `adds.py` | Add a card: three suggested cuts, best first, other cards to consider, add and undo |
| `optimize.py` | The guarded swap pass: improves a deck with owned cards (free), bought cards (upgrade), or every card in print (the ceiling that defines 100) |
| `ratings.py` | Your 1–5 ratings of readouts and decks (`data/ratings.jsonl`, not committed); notes become scoped lessons |
| `validate.py` | Reruns the test commanders in `data/testset.json` (readout + free build + upgrade) after a scoring change; runs saved to `data/validation/` |
| `collection.py` | Collection page data |

From the command line:

```bash
python3 pipeline/core.py --theme reanimation --colors BG --budget 100 --out /tmp/core.json
python3 pipeline/commanders.py --core /tmp/core.json
python3 pipeline/finish.py --core /tmp/core.json --commander "Meren of Clan Nel Toth"
python3 pipeline/home.py "Phyrexian Altar"
python3 pipeline/shells.py "Meren of Clan Nel Toth" "Krenko, Mob Boss" "Atraxa, Praetors' Voice"
python3 pipeline/readiness.py --playstyle goad                       # top 50 goad commanders
python3 pipeline/readiness.py --playstyle goad "The Ur-Dragon"       # one commander, as goad
python3 pipeline/validate.py                                         # rerun the test set
python3 pipeline/plan.py "Julian Bashir, Frontier Doctor"            # show the plan (drafts one if missing)
python3 pipeline/plan.py "Julian Bashir, Frontier Doctor" --redraft  # ask Claude again
echo '{"op":"brew","commander":"Kagha, Shadow Archdruid"}' | python3 pipeline/api.py   # what the Build box does
```

Finished decks are saved to `data/decks/<commander>.json` and `.txt` (Moxfield import, commander on the first line).

## Preferences

`data/prefs.json` holds the always-include list (default: Sol Ring, Arcane Signet), the never-include list (Note → "ban everywhere" adds to it), per-commander bans (`commander_bans`, written by Replace and undone by Undo), whether Trading-binder cards are used, and 👍/👎 votes on themes and commanders. Votes change the scores on the next build. Builds from the home page use only cards you own (no buy list).

## Known limits

- Game plans are only as good as Claude's read of the commander. Notes on cards add lessons; "Re-plan" feeds them back. Shells uses cached plans but never drafts new ones (it would take ~15s per commander).
- Commander fit (without a plan) combines shared rare tags (more of the same) with a hand-written `NEEDS` table in `taxonomy.py` (what a commander consumes and which cards feed it, e.g. Meren needs creature cards in the graveyard, so self-mill and discard rank high). Commanders whose needs aren't in the table fall back to tag overlap.
- Moxfield has no public import API. "Copy & open Moxfield" copies the list and opens your decks page; create a deck, choose Import, and paste.
- EDHREC rank measures popularity, not power. Price is a rough proxy.
- The lab picks new commanders from the 1,000 that lead the most decks, the first 500 before the others. That ranking is by [Playgroup.gg](https://playgroup.gg/commanders) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)): players who own a deck led by each commander. It is a snapshot in `data/sims/explore/leaders.json` on `sims/daily`.
- One physical copy can appear in several saved decks.
- Oracle tags lag for brand-new cards. Untagged owned cards are listed on the Archetypes page.
