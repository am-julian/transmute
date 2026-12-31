// What the deck page says about a deck (src/lib/deck.ts). Run by scripts/test.sh.
import fs from "node:fs";

const { isShortfall, onlyCommanderToBuy, strengths, tradeLine, upgradeRows, verdict } = await import("../src/lib/deck.ts");
let fails = 0;
const check = (what, got, want) => {
  if (JSON.stringify(got) !== JSON.stringify(want)) {
    fails++;
    console.log(`FAIL ${what}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
  }
};

const b = (key, part, label, fill, cards) => ({ key, part, label, fill, cards });
const all = { removal: 5, wipe: 2, protection: 1 };
const deck = [
  b("step0", "plan", "Discounts and spell rewards", 60, 4), b("step1", "plan", "Overrun effects", 95, 3), b("step2", "plan", "Cheap draw", 92, 9),
  b("ramp", "staples", "Ramp", 100, 14), b("wipe", "staples", "Board wipes", 40, 1), b("step3", "plan", "Go wide", 85, 8),
];
check("plan steps lead the strengths, most cards first; the lowest leads the weaknesses", strengths(deck, all),
  { strong: ["cheap draw", "overrun effects"], weak: ["board wipes", "discounts and spell rewards"] });
check("a role with no card is a weakness, said once", strengths(deck, { ...all, wipe: 0, protection: 0 })?.weak, ["discounts and spell rewards", "board wipes", "protection"]);
check("and never a strength too", strengths([b("removal", "staples", "Targeted removal", 95, 0)], { ...all, removal: 0 }), { strong: [], weak: ["targeted removal"] });
check("nothing under 80: no weakness", strengths([b("step0", "plan", "Go wide", 80, 8), b("step1", "plan", "Drain", 90, 8)], all), { strong: ["drain"], weak: [] });
check("nothing to say, no block", strengths([b("step0", "plan", "Go wide", 85, 8)], all), null);
check("no scores, no block, even with a role missing", [strengths(undefined, { wipe: 0 }), strengths([], { wipe: 0 })], [null, null]);
check("a name keeps its capital", strengths([b("step0", "plan", "Ghalta on the stack", 95, 8), b("step1", "plan", "ETB triggers", 95, 3)], all, "Ghalta, Primal Hunger")?.strong, ["Ghalta on the stack", "ETB triggers"]);

const notes = { "Card draw: 9 of 10": true, "Ramp: 3 of 8 (pool or budget too thin)": true, 'Step "Win: fast": 6 of 8 cards': true, "Only 34 lands (minimum 36)": false,
  "Left out Maze's End: not enough lands with different names": false, "Not found or not Commander-legal: Foo": false, "Plan: no payoff": false };
for (const [w, want] of Object.entries(notes)) check(`a shortfall? ${w}`, isShortfall(w), want);

const up = {
  spend: 9.35, plan: { steps: [{ label: "Beaters" }, { label: "Draw" }] },
  cards: [
    { name: "A", buy: true, usd: 1.1, replaces: "X", steps: [1, 0], impact: 1 }, { name: "B", buy: true, usd: 2.2, steps: [0], impact: 1 },
    { name: "C", replaces: "Y", steps: [0], impact: 3 }, { name: "D", buy: true, usd: 0.05, steps: [], replaces: "Swamp" }, { name: "E", steps: [0] },
    { name: "F", steps: [1] }, { name: "Partner", buy: true, usd: 5 },
  ],
  buy_list: [{ name: "Boss", role: "commander", usd: 6 }, { name: "A", usd: 1.1 }, { name: "B", usd: 2.2 }, { name: "D", usd: 0.05 }],
  optimized: { applied: [{ in: "F", out: "Z" }] },
};
const rows = upgradeRows(up);
check("each card once, under its first step, support and the commander last", rows.map((r) => [r.label, r.cards.map((c) => c.name)]),
  [["Beaters", ["C", "B"]], ["Draw", ["A", "F"]], ["Support", ["D"]], ["Commander", ["Boss"]]]);
check("the rows add up to the deck's total", Math.round(100 * rows.reduce((s, r) => s + r.spend, 0)) / 100, up.spend);
check("an older deck's swaps are read from its list", rows[1].cards[1].replaces, "Z");
check("a card put back isn't an upgrade: once the cards say it, the list isn't read",
  upgradeRows({ ...up, optimized: { ...up.optimized, on_cards: true } }).flatMap((r) => r.cards.map((c) => c.name)).includes("F"), false);
check("an imported list's own cards to buy aren't upgrades, what was swapped in is", upgradeRows({ ...up, build: "imported" }).map((r) => r.cards.map((c) => c.name)),
  [["C"], ["A", "F"], ["D"]]);
for (const f of fs.readdirSync(new URL("../data/decks/", import.meta.url)).filter((f) => f.endsWith("finish.json"))) {
  const d = JSON.parse(fs.readFileSync(new URL(`../data/decks/${f}`, import.meta.url), "utf8"));
  const sum = upgradeRows(d).reduce((s, r) => s + r.spend, 0);
  check(`${f}: the rows add up to its one total`, Math.abs(sum - d.spend) < 0.011, true);
}

check("only the commander to buy: alone in the list, not with other cards, not another card, not an empty list, not partners",
  [[up.buy_list[0]], up.buy_list, [up.buy_list[1]], [], [{ name: "Boss + Partner", role: "commander" }]].map((buy_list) => onlyCommanderToBuy({ buy_list })),
  [true, false, false, false, false]);
check("a swap's trade", [tradeLine({ adds: ["a sacrifice outlet"], loses: ["a board wipe"] }), tradeLine({ both: ["Go wide"] }), tradeLine({})],
  ["Adds: a sacrifice outlet · Loses: a board wipe", "A stronger card for: go wide", ""]);
check("a fifth of a point is noise", [0.2, 1, -0.9, -1, 0].map(verdict), ["about even", "better", "about even", "worse", "about even"]);

if (fails) process.exit(1);
console.log("deck_check: ok");
