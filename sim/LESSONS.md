# When a lesson joins the builder

The owner decided this on Dec 24, 2026. A lesson here is an entry in `data/lessons/_all.json`, which goes into the
prompt for every new deck plan.

**Today every lesson waits for the owner's merge.** The last paragraph says why.

**From Jan 1, 2027 lessons are tested all at once** (`sim/LESSON-TESTS.md`). A round that passes gives one pull request with its lessons,
and the owner merges it. The one-by-one test below stays on hold (`ALLOWED` is 0), and nothing merges itself.

## A lesson PR may merge itself when all of these hold

1. **The test is proven fair.** The check on identical decks (`twins-1`, 300 finished pairs over the 6 decks in its
   `test.json`) ended with its two sides less than 7 points apart. A pair Forge failed on counts as going the
   worst way. If they end 7 or more apart, nothing merges itself until
   The owner decides what to do.
2. **The owner hears about it.** The day's note on `sims/daily` gets a line under a "## Lesson tests" heading, as a numbered item
   that starts in bold: `1. **Merged: <lessons>, +9 points over 600 games.**` The daily email shows every one.
3. **The test was written down first.** Before its first game, a committed file in `data/sims/ab/<name>/` on `sims/daily` holds
   the exact text of the lessons (usually a bundle, since one alone rarely moves a deck enough to measure), at least 6 decks,
   and the commit they're built from. Both sides are rebuilt from that commit, and the lessons are the only difference.
4. **It was played in full, once.** With `pipeline/ab.py`: `--games 150` first, and a bundle that isn't ahead there stops and has
   failed. Then `--games 300`. The result is the one at the first 300 finished pairs. Games that replace ones Forge failed on
   are the only extras. The tool prints a verdict at any count above 300, so its "PASS" alone isn't enough.
5. **It passed.** The side with the lessons won at least 7 points more.
6. **It adds the tested lessons and nothing else.** All of them, word for word. Every lesson already in the file stays the same
   and in order. The PR touches only `data/lessons/_all.json` and one dated note beside it, which gives both win rates and
   links the commit with the games and both reports.
7. **The PR is clean.** `npm test` passes on its last commit (on GitHub too, once CI runs there), its code review is done, and it
   has no conflict with main.

A failed test gets a line under the same heading: `**Failed: ...**`.

## What always waits for the owner

- Code, Forge and AI-rule changes, and this file.
- A lesson that contradicts, narrows or replaces one already there.
- A second lesson test. The lab may write down one (`ALLOWED` in `pipeline/lessontest.py`), and no other until the owner has seen its
  result and raised that number on main (Dec 24). The number is 0 until the study of the Dec 25 losses is in, so that the
  one test gets its lessons.
- Testing a lesson that failed again, alone or in another bundle. A useless lesson passes about 1 test in 25, so tries add up.
- Taking a lesson out, even after a retest says it stopped helping. Lessons from the owner's own notes are never proposed for removal.

A merge also needs a session that is allowed to make one. The owner said yes to that on Dec 24, 2026, for a lesson PR that meets
every condition above and nothing else. `sim/LAB.md` (step 7) tests the proposed lessons and checks every condition with
`pipeline/lessontest.py check`. One thing is still missing: the hourly lab task's prompt forbids opening or merging a pull
request until the owner edits it. Until then a passed test waits in the day's note.
