import fs from "fs";

/**
 * A saved deck's list as text, for the download. From the deck itself (<slug>.json): its .txt is written after it, so a save
 * that dies in between leaves the .txt a version behind, or missing. The .txt is for a list with no deck beside it.
 * base: the deck's file without its ending. Null when there's neither.
 */
export function deckList(base: string): string | null {
  try {
    const { moxfield } = JSON.parse(fs.readFileSync(`${base}.json`, "utf8")) as { moxfield?: unknown };
    if (typeof moxfield === "string" && moxfield) return moxfield;
  } catch {}
  try {
    return fs.readFileSync(`${base}.txt`, "utf8");
  } catch {
    return null;
  }
}
