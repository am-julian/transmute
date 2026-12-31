# Architecture decisions

Short records of the decisions that shape Transmute, so the reasoning survives
outside commit messages and chat logs. Format: decision, why, alternative
considered, trade-off, and what would make us revisit. (Written Dec 22, 2026,
from an architecture review; checked against the code Dec 28, 2026.)

## 1. Python builds the deck; Claude writes the plan and judges card fit

Claude reads a commander once and writes a structured plan: usually 3-4 steps,
each a matcher (Oracle tags, rules phrases, printed stats) with a target count.
Python validates the plan (`pipeline/plan.py`) and picks the 100 cards.

Claude can also read each candidate card's rules text, rate its fit 0-3 and say
which steps it really does (`pipeline/cardfit.py`). A rating feeds the score and
replaces the tag match, except in steps about a creature's size, where printed
numbers decide. Python still picks. The bench and the lab (decision 7) rate cards
before they build. The site only uses ratings already stored for a plan, so a new
commander there is built on tags and popularity.

- Why: LLMs are good at judgment (how a commander wins, whether a card does the
  job) and bad at recalling card facts. So Claude judges from the printed text,
  and code owns legality, counts and scores.
- Alternative: prompt an LLM with the collection for a full decklist.
  Rejected: no guarantee it's legal, and no score to compare builds or price a buy.
- Trade-off: plan quality caps deck quality, and ratings vary between
  runs. Mitigated by validation, a second Claude call that reviews the plan's
  rules, lessons from user notes, and re-plan.
- Exception: when the player says why they swapped a card, Claude may choose the
  replacement from a list the builder made.
- Revisit: whether the site should rate cards for new commanders too.

## 2. Scryfall Oracle Tags + curated taxonomy for card understanding

Roles and themes come from Scryfall's tagger data, filtered and extended by
`pipeline/taxonomy.py` and `pipeline/overrides.csv`, with regression cases in
`pipeline/rules_check.py`.

- Why: deckbuilding is function-matching, not similarity. Tags are curated,
  free, and explainable ("in the deck because: repeatable draw").
- Alternative: embeddings over rules text. Rejected: similarity is not function,
  and a cosine cannot be explained to a player.
- Trade-off: tags lag on new sets, taxonomy upkeep is manual, and a card can
  carry the right tag without doing the job (it untaps only Birds). The ratings
  in decision 1 exist for that last one.
- Revisit if: hand fixes grow faster than we can maintain them (then mine
  feedback and game data to propose them).

## 3. Score = distance to the ceiling deck, weakest-link aggregation

A deck scores 0-100 against the best deck the same optimizer builds for that
commander and plan from every commonly played card in print
(`pipeline/deckscore.py`, `pipeline/optimize.py`). The plan is 70% of it, staples
15%, mana 15%. Plan steps combine as a weighted geometric mean.

- Why: the product question is personal ("how close is my collection?"), and
  a deck missing its enablers is not 80% of a deck.
- Alternative: absolute power heuristics (EDHREC averages, bracket guesses).
  Rejected: they don't say how close your collection is, or price an upgrade.
- Trade-off: the optimizer partly grades its own homework. Without ratings, a
  card's quality is its EDHREC popularity, so a high score partly means "plays
  popular cards".
- Evidence so far is thin (one rater, December's blind rounds). On free decks the
  score followed the human ratings: r = 0.54 on 12 decks, then 1.00 on 5 after
  changes to the scorer. On upgrades it didn't (0.11 and 0.09, 5 decks each): they
  all scored 98-100, so it can't tell them apart. Six stock precons scored 26-57,
  opposite to their reputation, so it is not a power level.
- Since Dec 28, 2026 the pages show an estimated Commander bracket instead
  (`pipeline/bracket.py`: Wizards' rules, read off the list). This score still
  picks the cards, but no page shows it: it isn't how strong a deck is.
- Revisit if: games show that higher-scored builds don't win more.

## 4. One guarded swap optimizer for free / upgrade / ceiling

Greedy builder for shape (`pipeline/finish.py`), then hill-climbing swaps with
guards: the land count is fixed (a land swaps only for a land), signature and
combo cards are protected, payoff steps keep a minimum. Upgrade ranks buys by
score gain per dollar (price floored at $1).

- Why: the upgrade is the free deck plus buys, so every buy is explainable
  ("replaces X, +1.8 points, $12"), which is the actual user decision.
- Alternative: exact optimization (integer programming). Rejected: the score is a
  heuristic, so exactness would be false precision, and swaps are fast enough to
  rebuild while the player waits.
- Trade-off: local optima. Acceptable while the score itself is approximate.
- Revisit if: the score proves accurate enough that the last few points matter.

## 5. Files as the database; one Fly machine

App state is JSON/CSV under `data/`; production is one auto-stopping Fly machine
with a volume seeded from the image (`Dockerfile`, `fly.toml`,
`scripts/fly-start.sh`). A new deploy updates decks and plans but not what the
site collects, like ratings and uploads (`scripts/seed_refresh.py`).

There are access levels but no accounts (`src/lib/access.ts`): the owner, raters
with a personal code, and guests of a public demo that is off by default. Guests
build from a sample collection, can look at a read-only showcase of the owner's
decks, and never reach Claude. Usage analytics go to Amplitude, only when a key is
set.

- Why: one user, then a playgroup. Files are diffable, git-friendly, readable by
  the AI pair-programmer, and need no database to run.
- Alternative: Postgres + accounts from day one. Rejected as premature.
- Trade-off: little protection from two writers at once, and no horizontal scale
  (the volume is per-machine by design). Replacing or adding a card takes a lock,
  and builds are written atomically.
- Backups: `scripts/site-copy.sh` copies everything the site saves to the owner's
  computer before a deploy, and `scripts/backup.py` puts a copy back. Once set up,
  ratings and card feedback also go to a private GitHub issue as they come in
  (`pipeline/offsite.py`). By default Fly also takes daily volume snapshots and
  keeps them 5 days. A nightly copy off Fly was built and dropped: waking the
  machine for it costs money. So a lost volume can still lose changes since the
  last deploy or snapshot, except ratings and feedback.
- Still owed: the same protection from two writers for everything else (Optimize
  swaps, renames, preferences, ratings, plans).
- Revisit when: friends' collections become accounts. Then state moves to
  Postgres and the pipeline becomes a worker.

## 6. Python pipeline behind a JSON subprocess seam; Next as thin view

Logic lives in Python modules with CLIs and one dependency, Anthropic's client.
Next.js spawns `pipeline/api.py` per request, JSON in/out (`src/lib/pipeline.ts`).
A few run at once and the rest queue. Guests have their own slots and a short
queue, then "busy", so a crowd can't block the owner.

- Why: the domain is data-crunching over Scryfall bulk files; each module is
  independently runnable, so the bench and the lab reuse the web app's builder.
- Alternative: full TypeScript, or a separate FastAPI service. Rejected: TS
  fights the data tooling; a service adds ops for one machine.
- Trade-off: process spawn + cache reload per request, and a JSON contract
  nothing checks across the seam. Claude still runs inside the request: one that
  may write a plan gets 10 minutes, others 280 seconds. A plan that is cut off
  keeps Claude's finished answers, and the next try resumes.
- Revisit if: people start waiting in line. Then plans become background jobs,
  and the seam is where it splits.

## 7. Evaluation as a first-class subsystem

Fixed test commanders (`pipeline/validate.py`), an LLM-judge bench with noise runs
(`pipeline/bench.py`), blind human rating rounds (`pipeline/evals.py`), and the
lab: 4-player games in Forge, an open-source rules engine, in shifts around the
clock (`sim/LAB.md`).

The lab asks whether Transmute understands deckbuilding, so it builds from any
card in print within the limits precons keep. A commander counts once its deck is
90% sure to be at least as strong as the median of 50 fixed precons
(`pipeline/strength.py`). Some commanders also get a control deck of simply the
most played cards. A tested lesson passes if it wins at least 7 points more over
300 games a side (`sim/LESSONS.md`).

- Why: the product is a quality claim, and an AI writes most of the code.
  Without measurement, scoring tweaks are superstition.
- Alternative: ship and eyeball. Rejected: does not catch regressions at
  current commit velocity.
- Trade-off: large surface area, and the games are only as good as Forge's AI,
  which misplays some cards. At 90%, some counted decks are just lucky. The lab
  also tests decks from any card, so it says less about a free build from one
  collection.
- Not settled: the lessons in use came from ratings, notes and reading lost
  games; none has been through the 300-game test yet. The lab was also meant to
  calibrate the deck score. The first comparison (Dec 28, 2026) found no link between 30% of the score and
  wins across 50 precons ([evals.md](evals.md)), so the score is only used inside one deck.
- Revisit on Dec 31, 2026, the lab's decision point: the lab keeps its time only
  if it plays a few hundred games a day and its results change the builder or the
  score in a way we can name. If not, it shrinks to maintenance.
