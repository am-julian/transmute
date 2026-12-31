// Who may do what (src/lib/access.ts, src/lib/ratelimit.ts): the owner, a rater, a guest of the public demo, and
// someone signed out. Run by scripts/test.sh. The point of the guest cases: a new /api/brew op is closed to guests
// until someone adds it to GUEST_OPS on purpose, and nothing in GUEST_OPS may write the owner's data or call Claude.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const env = { OWNER_PASSWORD: "owner-password-1", SESSION_SECRET: "s".repeat(40), RATERS: JSON.stringify({ r1: { name: "Rater 1", code: "r1-code-12345" } }) };
Object.assign(process.env, env);
delete process.env.PUBLIC_DEMO;
delete process.env.FLY_APP_NAME;
const access = await import("../src/lib/access.ts");
const { Window } = await import("../src/lib/ratelimit.ts");

let fails = 0;
const check = (what, ok) => {
  if (!ok) {
    fails++;
    console.log(`FAIL ${what}`);
  }
};

const owner = access.viewerFromCookie(access.signIn(env.OWNER_PASSWORD).value);
const rater = access.viewerFromCookie(access.signIn("r1-code-12345").value);
check("the owner's password signs in the owner", owner.kind === "owner");
check("a rater's code signs in that rater", rater.kind === "rater" && rater.id === "r1");
check("a wrong code signs nobody in", access.signIn("not-a-code") === null);
check("signed out, demo off: must sign in", access.viewerFromCookie(undefined).kind === "anonymous");
check("a forged cookie, demo off: must sign in", access.viewerFromCookie("v1.owner.owner.9999999999.nope").kind === "anonymous");

process.env.PUBLIC_DEMO = "1";
const guest = access.viewerFromCookie(undefined);
check("signed out, demo on: a guest", guest.kind === "guest");
check("a forged cookie, demo on: a guest, not the owner", access.viewerFromCookie("v1.owner.owner.9999999999.nope").kind === "guest");
check("the owner is still the owner with the demo on", access.viewerFromCookie(access.signIn(env.OWNER_PASSWORD).value).kind === "owner");
process.env.PUBLIC_DEMO = "true";
check("only PUBLIC_DEMO=1 opens the demo", access.viewerFromCookie(undefined).kind === "anonymous");

// Every op the route knows, read from the route itself.
const route = fs.readFileSync(new URL("../src/app/api/brew/route.ts", import.meta.url), "utf8");
const ops = JSON.parse(route.match(/const OPS = new Set\((\[[^\]]+\])\)/)[1]);
check("the route's op list was read", ops.length > 30);
// Ops that write saved data, rate, or ask Claude. A guest gets none of them, and neither does a rater.
const CLOSED = ["delete_deck", "replace_card", "card_note", "unban_card", "replan", "rate", "add_card", "undo_add", "eval_start",
  "eval_stop", "import_deck", "optimize", "optimize_apply", "rename_deck", "plan_draft", "finish", "core", "commanders"];
// The six commanders on the demo's front page: a guest can only build one with a stored plan of its own.
const picker = fs.readFileSync(new URL("../src/components/demo-picker.tsx", import.meta.url), "utf8");
const featured = [...picker.match(/FEATURED = \[([\s\S]*?)\];/)[1].matchAll(/"([^"]+)"/g)].map((m) => m[1]);
const plans = new URL("../data/plans/", import.meta.url);
const planned = new Set(fs.readdirSync(plans).filter((f) => f.endsWith(".json") && !f.includes("--")).map((f) => JSON.parse(fs.readFileSync(new URL(f, plans), "utf8")).commander));
check("the demo's front page features six commanders", featured.length === 6);
for (const name of featured) check(`the demo can build ${name}`, planned.has(name));
const anonymous = { kind: "anonymous" };
for (const op of ops) {
  check(`owner may call ${op}`, access.mayCall(owner, op));
  check(`signed out may not call ${op}`, !access.mayCall(anonymous, op));
  check(`a guest's ${op} is listed in GUEST_OPS or refused`, access.mayCall(guest, op) === access.GUEST_OPS.has(op));
  // rate_public is an allowed write, on purpose (Dec 30): stars only, in a file of its own that no plan, lesson
  // or rating of the owner's reads (pipeline/public_ratings.py).
  check(`on the showcase a guest only reads and leaves stars (${op})`, access.mayCall(guest, op, true) === ["deck", "decks", "rate_public"].includes(op));
}
for (const op of CLOSED) {
  check(`${op} is a known op`, ops.includes(op));
  check(`a guest may not call ${op}`, !access.mayCall(guest, op));
}
for (const op of ["eval_state", "eval_submit", "prefs", "card_feedback", "archetypes", "shells", "home", "idle"]) {
  check(`a guest may not call ${op} (the owner's ratings, prefs and exploratory pages)`, !access.mayCall(guest, op));
}
for (const op of access.GUEST_OPS) check(`GUEST_OPS names a real op (${op})`, ops.includes(op));
for (const op of access.GUEST_HEAVY_OPS) check(`a rate-limited op is a guest op (${op})`, access.GUEST_OPS.has(op));
for (const op of access.GUEST_BUILD_OPS) check(`a build counts against the hourly limit (${op})`, access.GUEST_HEAVY_OPS.has(op));
check("a rater still rates in the eval", access.mayCall(rater, "eval_submit"));
for (const [asked, want] of [[undefined, 0], [0, 0], [25, 100], [250, 100], ["50", 100], [-5, 0], ["x", 0], [1e9, 100]]) {
  check(`a guest or rater asking to spend ${asked} gets $${want}`, access.pinnedBudget(asked) === want);
}
{
  const pin = route.indexOf('op === "scout") body.budget = pinnedBudget(body.budget)');
  check("the reveal card's budget is pinned for guests and raters before the pipeline runs", pin > 0 && pin < route.indexOf("await runPipeline("));
}
check("a rater builds and upgrades", access.mayCall(rater, "brew") && access.mayCall(rater, "upgrade") && access.mayCall(rater, "scout"));
// A rater builds, but doesn't edit, delete, re-plan, import or run the eval.
for (const op of CLOSED.filter((op) => !["plan_draft", "finish", "core", "commanders"].includes(op))) {
  check(`a rater may not call ${op}`, !access.mayCall(rater, op));
}
for (const op of access.RATER_HEAVY_OPS) check(`a rate-limited op is a rater op (${op})`, access.RATER_OPS.has(op));

for (const path of ["/", "/decks", "/decks/ghalta-primal-hunger", "/showcase/betor--finish", "/api/brew"]) {
  check(`a guest may open ${path}`, access.guestMay(path));
}
for (const path of ["/collection", "/eval", "/rankings", "/archetypes", "/find", "/build", "/shells", "/api/collection", "/api/bootstrap", "/api/collections", "/decksx"]) {
  check(`a guest may not open ${path}`, !access.guestMay(path));
}

const w = new Window(2, 1000);
check("the limit lets the first hits through", w.take("a", 0) === 0 && w.take("a", 10) === 0);
check("then says how long to wait", w.take("a", 20) === 1);
check("each address has its own count", w.take("b", 20) === 0);
check("and opens again after the window", w.take("a", 1001) === 0);

// The waitlist: open to everyone, says nothing about who is on it, and no route reads it back.
const { cleanEmail, join, MAX_ROWS } = await import("../src/lib/waitlist.ts");
const { waitlistFull } = await import("../src/lib/ratelimit.ts");
for (const bad of ["", "nope", "a@b", "a b@example.com", "a@example.com,b@example.com", `${"x".repeat(250)}@example.com`, "a@exa\nmple.com", 7, null, undefined, { email: "a@example.com" }]) {
  check(`not an address: ${JSON.stringify(bad)?.slice(0, 40)}`, cleanEmail(bad) === null);
}
check("an address is trimmed and lower-cased", cleanEmail("  Ann.Lee+mtg@Example.co.uk ") === "ann.lee+mtg@example.co.uk");
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "waitlist-"));
const list = path.join(dir, "waitlist.jsonl");
check("a new address and a repeat get the same answer", join(list, "a@example.com") === true && join(list, "a@example.com") === true);
check("and it is saved once", fs.readFileSync(list, "utf8").trim().split("\n").length === 1);
fs.appendFileSync(list, '{"email": "cut');
check("a line cut off by a crash loses nobody", join(list, "b@example.com") && fs.readFileSync(list, "utf8").includes('\n{"email":"b@example.com"'));
fs.writeFileSync(list, Array.from({ length: MAX_ROWS }, (_, i) => `{"email":"p${i}@example.com"}\n`).join(""));
check("a full list refuses everyone alike", !join(list, "new@example.com") && !join(list, "p1@example.com"));
check("a list that can't be written refuses everyone alike", !join(dir, "a@example.com"));
fs.rmSync(dir, { recursive: true });
const asks = (ip) => waitlistFull(new Request("https://x.example/api/waitlist", { headers: { "fly-client-ip": ip } }), 0);
check("five an hour from one address", [1, 2, 3, 4, 5].every(() => !asks("203.0.113.7")) && asks("203.0.113.7"));
let let_in = 5;
for (let i = 0; i < 300; i++) if (!asks(`198.51.100.${i}`)) let_in++;
check("and 200 a day from everyone", let_in === 200);
const src = (dir) => fs.readdirSync(new URL(dir, import.meta.url), { recursive: true }).filter((f) => /\.tsx?$/.test(f)).map((f) => [f, fs.readFileSync(new URL(`${dir}/${f}`, import.meta.url), "utf8")]);
const readers = src("../src").filter(([, text]) => /waitlist\.jsonl/.test(text.replace(/\/\*[\s\S]*?\*\//g, ""))).map(([f]) => f);
check(`only the waitlist's own route touches the list (${readers})`, readers.join() === "app/api/waitlist/route.ts");
const joinRoute = fs.readFileSync(new URL("../src/app/api/waitlist/route.ts", import.meta.url), "utf8");
check("and it only takes addresses in", [...joinRoute.matchAll(/export (?:async )?function (\w+)/g)].map((m) => m[1]).join() === "POST");
check("no log of an address", !/console\./.test(joinRoute + fs.readFileSync(new URL("../src/lib/waitlist.ts", import.meta.url), "utf8")));
const { publicRatingFailed, publicRatingLimit } = await import("../src/lib/ratelimit.ts");
const star = (ip, deck, source = "showcase", now = 0) => !publicRatingLimit(new Request("https://x.example/api/brew", { headers: { "fly-client-ip": ip } }), source, deck, now);
check("one rating a deck a day from one address", star("203.0.113.1", "a") && !star("203.0.113.1", "a"));
check("the same slug in the other collection is another deck", star("203.0.113.1", "a", "demo"));
check("30 a day from one address", Array.from({ length: 28 }, (_, i) => star("203.0.113.1", `d${i}`)).every(Boolean) && !star("203.0.113.1", "z"));
let starred = 30;
for (let i = 0; i < 400; i++) if (star(`198.51.100.${i % 250}`, `deck-${i}`)) starred++;
check(`300 a day from everyone (${starred})`, starred === 300);
check("and it opens again the next day", star("203.0.113.1", "a", "showcase", 24 * 3600_000 + 1));
const late = 3 * 24 * 3600_000;
const from = (ip) => new Request("https://x.example/api/brew", { headers: { "fly-client-ip": ip } });
star("203.0.113.9", "a", "showcase", late);
publicRatingFailed(from("203.0.113.9"), "showcase", "a");
check("a rating that wasn't saved can be tried again", star("203.0.113.9", "a", "showcase", late));
for (let i = 0; i < 29; i++) star("203.0.113.9", `e${i}`, "showcase", late);
check("a refused rating doesn't use up its deck", !star("203.0.113.9", "b", "showcase", late) && publicRatingLimit(from("203.0.113.9"), "showcase", "b", late).error.startsWith("That"));
check("the route gives a failed one back", /catch \(error\) \{\s*if \(body\.op === "rate_public"\) publicRatingFailed\(/.test(route));
check("a rater can't leave a public rating", !access.mayCall(rater, "rate_public"));
{
  const at = route.indexOf("publicRatingLimit(request");
  check("the limit is checked before the pipeline runs", at > 0 && at < route.indexOf("await runPipeline("));
}
const PUBLIC_RATINGS = /public[-_]ratings/;
const pipe = new URL("../pipeline/", import.meta.url);
const stars_in = fs.readdirSync(pipe).filter((f) => f.endsWith(".py") && !f.endsWith("_check.py") && PUBLIC_RATINGS.test(fs.readFileSync(new URL(f, pipe), "utf8")));
check(`only the op, its file and the feedback issue touch public ratings (${stars_in})`, stars_in.sort().join() === "api.py,offsite.py,public_ratings.py");
check("the public ratings aren't in git", fs.readFileSync(new URL("../.gitignore", import.meta.url), "utf8").includes("/data/public-ratings.jsonl\n"));
check("the list isn't in git", fs.readFileSync(new URL("../.gitignore", import.meta.url), "utf8").includes("/data/waitlist.jsonl\n"));
check("nor in the feedback issue", !/waitlist/.test(fs.readFileSync(new URL("../pipeline/offsite.py", import.meta.url), "utf8")));

if (fails) process.exit(1);
console.log("access_check: ok");
