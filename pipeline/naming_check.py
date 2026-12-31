"""Offline checks for deck titles, upgrade links and slugs (pipeline/naming.py), on a scratch deck folder."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import naming  # noqa: E402
import shells  # noqa: E402

fails = []


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


naming.DECKS = d = Path(tempfile.mkdtemp())
G = {"name": "Ghalta, Primal Hunger"}
B = "ghalta-primal-hunger"


def save(slug, **kw):
    x = {"commander": G, "slug": slug, **kw}
    naming.stamp(x, slug)
    (d / f"{slug}.json").write_text(json.dumps(x))
    return x


check("first deck", save(B, build="free")["title"], "Ghalta")
check("second deck", save(f"{B}--v2", build="free")["title"], "Ghalta v2")
u = save(f"{B}--finish", build="finish", budget=100.0)
check("upgrade title", u["title"], "Ghalta $100 Upgrade")
check("upgrade parent", u["parent"], B)
s250 = naming.upgrade_slug(B, 250)
check("second upgrade slug", s250, f"{B}--b250--finish")
check("$250 title", save(s250, build="finish", budget=250.0, deck_type="upgrade", parent=B)["title"], "Ghalta $250 Upgrade")
s0 = naming.upgrade_slug(B, 0)
check("$0 title", save(s0, build="finish", budget=0.0, deck_type="upgrade", parent=B)["title"], "Ghalta $0 Upgrade")
for old, want in (("Ghalta Binder-Only Upgrade", "Ghalta $0 Upgrade"), ("My Binder-Only Upgrade", "My Binder-Only Upgrade")):
    was = {"commander": G, "build": "finish", "budget": 0.0, "deck_type": "upgrade", "parent": B, "title": old}
    check(f"saved as {old!r}", naming.display_title(was, s0), want)
check("a bought upgrade someone named that keeps it", naming.display_title({"commander": G, "build": "finish", "budget": 50.0, "parent": B, "title": "Ghalta Binder-Only Upgrade"}, s250), "Ghalta Binder-Only Upgrade")
check("upgrade_at found", naming.upgrade_at(B, 250), s250)
check("upgrade_at missing", naming.upgrade_at(B, 50), None)
check("upgrades of base", sorted(s for s, _ in naming.upgrades_of(B)), sorted([f"{B}--finish", s250, s0]))
for n, want in enumerate(["Ghalta - Imported", "Ghalta - Imported (1)", "Ghalta - Imported (2)"]):
    s = naming.import_slug(B)
    check(f"import {n} title", save(s, build="imported")["title"], want)
check("import slugs never overwrite", naming.import_slug(B), f"{B}--imported-4")
v2u = save(f"{B}--v2--finish", build="finish", budget=100.0)
check("v2 upgrade", (v2u["title"], v2u["parent"]), ("Ghalta v2 $100 Upgrade", f"{B}--v2"))
naming.rename(f"{B}--v2", "Big Dinos")
check("rename kept on rebuild", (save(f"{B}--v2", build="free"))["title"], "Big Dinos")
check("legacy title from slug", naming.display_title({"commander": G, "build": "finish", "budget": 50}, f"{B}--v3--finish"), "Ghalta v3 $50 Upgrade")
check("legacy upgrade without build field", naming.kind_of({"kind": "deck"}, f"{B}--finish"), "upgrade")
x = {"commander": G, "build": "finish", "budget": 500.0}
naming.stamp(x, s250)
check("budget change retitles an automatic title", x["title"], "Ghalta $500 Upgrade")
check("short name, DFC", naming.short("Avatar Aang // Aang, Master of Elements"), "Avatar Aang")
check("short name, partners", naming.short("Joel, Resolute Survivor + Abby, Merciless Soldier"), "Joel + Abby")
check("slug fits budget upgrade", shells._slug_fits(f"{B}--b250--finish", f"{B}--finish"), True)
check("slug fits not other commander", shells._slug_fits("krenko--b250--finish", f"{B}--finish"), False)
check("version with budget tag", shells.version_of(f"{B}--v2--b250--finish"), 2)

# Ratings from before slugs belong to a commander's first deck of each kind only.
import ratings  # noqa: E402

old = {"legacy|" + ratings.key("deck", G["name"], None, "finish"): {"score": 4}}
check("legacy rating, first upgrade", ratings.deck_rating({"commander": G, "build": "finish"}, f"{B}--finish", {}, old), 4)
check("no legacy rating, $250 upgrade", ratings.deck_rating({"commander": G, "build": "finish"}, s250, {}, old), None)
check("no legacy rating, second import", ratings.deck_rating({"commander": G, "build": "imported"}, f"{B}--imported-2", {}, old), None)

check("legacy rating, older $250 finish deck", ratings.deck_rating({"commander": G, "build": "finish", "budget": 250.0}, f"{B}--finish", {}, old), 4)
check("no legacy rating, first upgrade at $0", ratings.deck_rating({"commander": G, "build": "finish", "budget": 0.0, "deck_type": "upgrade"}, f"{B}--finish", {}, old), None)

check("upgrade_at without a saved base", naming.upgrade_at("nobase-cmd", 250), None)
(d / "nobase-cmd--b250--finish.json").write_text(json.dumps({"build": "finish", "budget": 250.0, "deck_type": "upgrade", "parent": "nobase-cmd"}))
check("upgrade_at finds a sibling when the base isn't saved", naming.upgrade_at("nobase-cmd", 250), "nobase-cmd--b250--finish")

# A new free build doesn't adopt upgrades left from a deleted base.
import common  # noqa: E402

common.DECKS, saved_decks = d, common.DECKS
(d / "orphan-cmd--finish.json").write_text(json.dumps({"build": "finish"}))
check("new build fills in an upgrade's missing base", shells.next_free_slug("orphan-cmd"), "orphan-cmd")
(d / "orphan-cmd.json").write_text("{}")
naming.base_deleted("orphan-cmd")
(d / "orphan-cmd.json").unlink()
check("new build skips a deleted base's slug", shells.next_free_slug("orphan-cmd"), "orphan-cmd--v2")
(d / "style-cmd--blink--finish.json").write_text(json.dumps({"build": "finish", "base_deleted": "style-cmd--blink"}))
check("another playstyle's upgrade doesn't block", shells.next_free_slug("style-cmd"), "style-cmd")
common.DECKS = saved_decks

if fails:
    print("\n".join(fails))
    sys.exit(1)
print("naming_check: all passed")
