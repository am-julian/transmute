// Text sizes stay on the brand's scale (brand/guidelines/04-typography.md). Run by scripts/test.sh.
import fs from "node:fs";

// Not looked at yet (UX audit, section 7), and the ui/ kit's own parts.
const SKIP = /components\/(ui\/|find-home|build-view|archetypes-view|shells-view)/;
const SIZE = /\btext-(xl|[2-9]xl|\[(length:|clamp|calc|\.?\d)[^\]]*\])|\[font-size:[^\]]*\]|\bfontSize\b|\bfont-heading\b/g;
const STARS = "src/components/eval.tsx"; // its half stars are drawn at the H2 size
const files = fs.readdirSync("src", { recursive: true }).map((f) => `src/${f}`).filter((f) => f.endsWith(".tsx") && !SKIP.test(f));
const off = files.flatMap((f) =>
  fs.readFileSync(f, "utf8").split("\n").flatMap((line, i) => (line.match(SIZE) ?? []).filter((s) => !(f === STARS && s === "text-[26px]")).map((s) => `${f}:${i + 1} ${s}`)),
);
if (off.length) {
  console.log(`type_check FAILED: use tm-display, tm-h1, tm-h2, tm-h3, tm-figure, or text-lg, base, sm, xs:\n${off.join("\n")}`);
  process.exit(1);
}
console.log("type_check: all passed");
