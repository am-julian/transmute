# Forge

The lab plays its games in [Forge](https://github.com/Card-Forge/forge), an open-source rules engine under the GNU General Public License, version 3. Forge itself isn't in this repo: `pipeline/sim.py setup` downloads the commit in `forge-commit.txt` and builds it.

These files are changes to Forge or are compiled into it, so they are under the same licence (`forge/LICENSE`):

- `forge/`, `forge-patches/`, `ai-code-edits.json`, `ai-patches.json`
- `TransmuteSim.java`

The Python pipeline and the site run Forge as a separate program. They are under the GNU Affero General Public License, version 3, in the repo's main folder (`../LICENSE`).
