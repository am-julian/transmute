/** What the deck page says about a deck, worked out from the saved deck: no React, tested by scripts/deck_check.mjs. */

type Bucket = { key: string; part: string; label: string; fill: number; cards: number };

/** "Cheap draw" → "cheap draw", to go in a sentence. A name stays as it is: "Ghalta on the stack". */
function inline(label: string, names: string) {
  const first = label.split(/[\s’']/)[0];
  return names.split(/[\s,’']+/).includes(first) || /^.[A-Z]/.test(first) ? label : label[0].toLowerCase() + label.slice(1);
}

/** The roles a table expects an answer from: with no card at all, one is a weakness whatever the score says. */
const NEEDED: [string, string][] = [["removal", "targeted removal"], ["wipe", "board wipes"], ["protection", "protection"]];

/** Up to two things the deck does well and two it doesn't, from its score, plus the roles above that it has no card for.
 * null without a score (a rater in an eval round gets none). have: how many cards do each role. */
export function strengths(buckets: Bucket[] | null | undefined, have: Record<string, number>, commander = ""): { strong: string[]; weak: string[] } | null {
  if (!buckets?.length) return null;
  const say = (b: Bucket) => inline(b.label, commander);
  const missing = NEEDED.filter(([role]) => have[role] === 0);
  const gone = new Set(missing.map(([role]) => role));
  const strong = buckets
    .filter((b) => b.fill >= 90 && !gone.has(b.key))
    .sort((a, b) => Number(b.part === "plan") - Number(a.part === "plan") || b.cards - a.cards)
    .slice(0, 2)
    .map(say);
  const weak = buckets
    .filter((b) => b.fill < 80 && !gone.has(b.key))
    .sort((a, b) => a.fill - b.fill)
    .slice(0, 2)
    .map(say);
  const once = [...new Set([...weak, ...missing.map(([, words]) => words)])].filter((w) => !strong.includes(w));
  return strong.length || once.length ? { strong: [...new Set(strong)], weak: once } : null;
}

/** The builder's own notes on a target it missed ("Card draw: 9 of 10", 'Step "Go wide": 6 of 8 cards'). */
export const isShortfall = (warning: string) => /^(Step ".*"|[^:]+): \d+ of \d+\b/.test(warning);

type Card = { name: string; buy?: boolean; role?: string | null; usd?: number | null; replaces?: string; steps?: number[]; impact?: number };
type Upgraded<C> = {
  spend: number;
  cards: C[];
  buy_list: C[];
  plan?: { steps: { label: string }[] } | null;
  build?: string;
  /** on_cards: each card says what it replaced, so this list (only the last change) isn't read for it. */
  optimized?: { applied: { in: string; out: string }[]; on_cards?: boolean };
  reviewer_swaps?: { in: string; out: string }[];
};
export type UpgradeRow<C> = { kind: "step" | "support" | "commander"; label: string; cards: C[]; spend: number };

/** What an upgrade changed, by the part of the plan it went to: each card once, under the first step it serves. The rows
 * add up to the deck's own total, so the commander has a row when it's still to buy. An imported list's own cards aren't
 * upgrades, even those still to buy: only what was swapped in since. */
export function upgradeRows<C extends Card>(deck: Upgraded<C>): UpgradeRow<C>[] {
  // Decks saved before each card kept what it replaced say it in these lists.
  const older = new Map((deck.optimized?.on_cards ? [] : [...(deck.reviewer_swaps ?? []), ...(deck.optimized?.applied ?? [])]).map((s) => [s.in, s.out]));
  const imported = deck.build === "imported";
  const paid = new Map(deck.buy_list.map((c) => [c.name, c.usd ?? 0]));
  const rows = new Map<string, UpgradeRow<C>>();
  const put = (key: string, row: Omit<UpgradeRow<C>, "cards" | "spend">, card: C) => {
    const r = rows.get(key) ?? { ...row, cards: [], spend: 0 };
    r.cards.push(card);
    r.spend = Math.round((r.spend + (paid.get(card.name) ?? 0)) * 100) / 100;
    rows.set(key, r);
  };
  const steps = deck.plan?.steps ?? [];
  const changed = deck.cards
    .map((c) => ({ ...c, replaces: c.replaces ?? older.get(c.name) }))
    .filter((c) => c.replaces || (!imported && paid.has(c.name)))
    .sort((a, b) => (b.impact ?? 0) - (a.impact ?? 0));
  for (const c of changed) {
    const i = (c.steps ?? []).find((n) => steps[n]);
    if (i == null) put("support", { kind: "support", label: "Support" }, c);
    else put(String(i), { kind: "step", label: steps[i].label }, c);
  }
  if (!imported) for (const c of deck.buy_list) if (c.role === "commander") put("commander", { kind: "commander", label: "Commander" }, c);
  const order = (key: string) => (key === "support" ? 1000 : key === "commander" ? 1001 : Number(key));
  return [...rows].sort((a, b) => order(a[0]) - order(b[0])).map(([, r]) => r);
}

/** Is the commander the only card to buy? A free build is owned cards only, but its commander needn't be owned.
 * Not for partners ("A + B"): they are one row in the list, but up to two cards to buy. */
export const onlyCommanderToBuy = ({ buy_list: [first, ...rest] }: { buy_list: { name: string; role?: string | null }[] }) =>
  first?.role === "commander" && !rest.length && !first.name.includes(" + ");

export type Trade = { adds?: string[]; loses?: string[]; both?: string[] };
/** Why a swap is better or worse: "Adds to: draw off big power. Loses: a board wipe." */
export function tradeLine({ adds = [], loses = [], both = [] }: Trade, commander = ""): string {
  const list = (words: string[]) => words.map((w) => inline(w, commander)).join(", ");
  if (both.length) return `A stronger card for: ${list(both)}`;
  return [adds.length && `Adds: ${list(adds)}`, loses.length && `Loses: ${list(loses)}`].filter(Boolean).join(" · ");
}

/** A swap's effect in words. Under a point either way is noise, not an upgrade. */
export const verdict = (delta: number) => (delta >= 1 ? "better" : delta <= -1 ? "worse" : "about even");
