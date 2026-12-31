// The deck download (src/lib/deck-list.ts) is the saved deck's list, also when a save died between the deck and its .txt.
// Run by scripts/test.sh.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const route = fs.readFileSync(new URL("../src/app/api/decks/[slug]/export/route.ts", import.meta.url), "utf8");
const lib = new URL("../src/lib/deck-list.ts", import.meta.url);
// Before the fix the route read the .txt itself.
const deckList = fs.existsSync(lib) ? (await import(lib.href)).deckList : (base) => (fs.existsSync(`${base}.txt`) ? fs.readFileSync(`${base}.txt`, "utf8") : null);
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "deck-list-"));
let fails = 0;
const check = (what, files, want) => {
  for (const f of fs.readdirSync(dir)) fs.unlinkSync(path.join(dir, f));
  for (const [f, body] of Object.entries(files)) fs.writeFileSync(path.join(dir, f), body);
  const got = deckList(path.join(dir, "x"));
  if (got !== want) {
    fails++;
    console.log(`FAIL ${what}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
  }
};

const deck = JSON.stringify({ slug: "x", moxfield: "1 New Card\n" });
check("a saved deck", { "x.json": deck, "x.txt": "1 New Card\n" }, "1 New Card\n");
check("a change that died before the .txt", { "x.json": deck, "x.txt": "1 Old Card\n" }, "1 New Card\n");
check("a new deck that died before the .txt", { "x.json": deck }, "1 New Card\n");
check("a list with no deck beside it", { "x.txt": "1 Old Card\n" }, "1 Old Card\n");
check("a deck that can't be read", { "x.json": "{", "x.txt": "1 Old Card\n" }, "1 Old Card\n");
check("no such deck", {}, null);
if (!/deckList\(base\)/.test(route)) {
  fails++;
  console.log("FAIL the download route doesn't use deckList");
}
fs.rmSync(dir, { recursive: true });
if (fails) process.exit(1);
console.log("deck_list_check: ok");
