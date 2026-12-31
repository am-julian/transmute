// The server's Amplitude events (src/lib/analytics-server.ts). Run by scripts/test.sh. No network: fetch is replaced.
// The promises checked: nothing is sent without a key; only listed properties go out, never anything typed or the
// owner's binder names, ratings or notes; a guest gets no id of ours, and the address sent is the visitor's own, never
// one they made up or this server's; a send can't slow or break a request.
import fs from "node:fs";

delete process.env.AMPLITUDE_API_KEY;
delete process.env.AMPLITUDE_SERVER_ZONE;
const { serverEvent, sendServerEvent, resultCommander, visitorIp, PROPERTIES, SERVER_EVENTS } = await import("../src/lib/analytics-server.ts");

let fails = 0;
const check = (what, ok) => {
  if (!ok) {
    fails++;
    console.log(`FAIL ${what}`);
  }
};

const sent = [];
let fetchDoes = async () => ({ body: null });
globalThis.fetch = (url, init) => {
  sent.push({ url, body: JSON.parse(init.body), signal: init.signal });
  return fetchDoes();
};
const tick = () => new Promise((r) => setTimeout(r, 0));

const built = { op: "brew", viewer: "guest", outcome: "built", commander: "Ghalta, Primal Hunger", mode: "finish", valid: true, ms: 12_340 };

sendServerEvent(built);
check("no key: nothing is sent", sent.length === 0);
process.env.AMPLITUDE_API_KEY = "   ";
sendServerEvent(built);
check("a blank key: nothing is sent", sent.length === 0);

process.env.AMPLITUDE_API_KEY = "test-key";
sendServerEvent(built);
check("with a key: one event, to the US endpoint", sent.length === 1 && sent[0].url === "https://api2.amplitude.com/2/httpapi");
const first = sent[0]?.body.events[0] ?? {};
check("it is the build's event", first.event_type === "Build Finished" && first.event_properties.outcome === "built");
check("with the commander, mode, verdict and seconds", first.event_properties.commander === "Ghalta, Primal Hunger" &&
  first.event_properties.mode === "finish" && first.event_properties.valid === true && first.event_properties.seconds === 12.3);
check("the send has a time limit", sent[0]?.signal instanceof AbortSignal);
// A guest: no user id, and a different random id every time.
const ALLOWED_FIELDS = ["event_type", "event_properties", "device_id", "insert_id", "time", "user_id", "ip"];
check("an event has only these fields", Object.keys(first).every((k) => ALLOWED_FIELDS.includes(k)));
check("a guest: no user id", !("user_id" in first));
check("no address known: none is sent (Amplitude would otherwise be told a wrong place)", !("ip" in first));
// The visitor's address (Dec 25): Amplitude works out country and region from it.
for (const ip of ["203.0.113.7", "2001:db8::7"]) {
  sendServerEvent({ ...built, ip });
  await tick(); // let it settle: at most 10 may be unanswered
  check(`${ip} goes out as the event's address`, sent.at(-1).body.events[0].ip === ip);
}
for (const ip of ["$remote", "not an address", "203.0.113.7, 198.51.100.1", "", 7]) {
  sendServerEvent({ ...built, ip });
  await tick(); // let it settle: at most 10 may be unanswered
  check(`${JSON.stringify(ip)} is not an address: dropped`, !("ip" in sent.at(-1).body.events[0]));
}
const from = (headers) => visitorIp(new Request("https://x.example/api/brew", { headers }));
delete process.env.FLY_APP_NAME;
check("off Fly, no header is believed", from({ "fly-client-ip": "203.0.113.7", "x-forwarded-for": "203.0.113.7" }) === undefined);
process.env.FLY_APP_NAME = "transmute";
check("on Fly, the address is the one Fly's proxy saw", from({ "fly-client-ip": "203.0.113.7", "x-forwarded-for": "198.51.100.1" }) === "203.0.113.7");
check("on Fly, X-Forwarded-For alone is not believed", from({ "x-forwarded-for": "198.51.100.1" }) === undefined);
delete process.env.FLY_APP_NAME;
sendServerEvent(built);
check("each event gets a new random id", sent.at(-1).body.events[0].device_id !== first.device_id && String(first.device_id).length >= 5);
// A rater's events go under their rater id (the owner's choice); a guest or the owner never gets one.
sendServerEvent({ ...built, viewer: "rater", raterId: "r1" });
check("a rater's event carries the rater id", sent.at(-1).body.events[0].user_id === "r1" && sent.at(-1).body.options.min_id_length === 1);
sendServerEvent({ ...built, viewer: "guest", raterId: "r1" });
sendServerEvent({ ...built, viewer: "rater", raterId: "Not An Id!" });
check("a guest never gets an id, and an odd rater id is dropped", !("user_id" in sent.at(-1).body.events[0]) && !("user_id" in sent.at(-2).body.events[0]));
const zoneAt = sent.length;
process.env.AMPLITUDE_SERVER_ZONE = "EU";
sendServerEvent(built);
check("AMPLITUDE_SERVER_ZONE=EU: the EU endpoint", sent[zoneAt]?.url === "https://api.eu.amplitude.com/2/httpapi");
delete process.env.AMPLITUDE_SERVER_ZONE;

// Only listed properties, whatever the caller passes.
const leaky = serverEvent({ ...built, binders: ["Trade binder"], lessons: ["my note"], stars: 5, rater: "r1", playstyle: "typed words", slug: "x", ip: "1.2.3.4" });
check("unlisted properties are dropped", Object.keys(leaky.event_properties).every((k) => PROPERTIES.includes(k)));
check("no binder, note, rating, rater or typed text", !/binder|my note|r1|typed words|1\.2\.3\.4/i.test(JSON.stringify(leaky)));
for (const [k, v] of Object.entries(first.event_properties)) check(`${k} is a plain value`, ["string", "number", "boolean"].includes(typeof v));

// A request that didn't succeed may carry anything in `commander` (a hand-made request): it isn't sent.
for (const outcome of ["failed", "rate_limited", "busy", "cancelled"]) {
  const e = serverEvent({ ...built, outcome, commander: "something typed", valid: false });
  check(`${outcome}: no commander`, e && !("commander" in e.event_properties) && !("valid" in e.event_properties));
}
check("a failure says why, from a fixed list", serverEvent({ ...built, outcome: "failed", reason: "too_long" }).event_properties.reason === "too_long");
check("an unlisted reason is dropped", !("reason" in serverEvent({ ...built, outcome: "failed", reason: "No plan for Bob's deck" }).event_properties));
check("a reason only goes with a failure", !("reason" in serverEvent({ ...built, reason: "error" }).event_properties));
check("an over-long commander is dropped", !("commander" in serverEvent({ ...built, commander: "x".repeat(200) }).event_properties));
check("a commander that isn't text is dropped", !("commander" in serverEvent({ ...built, commander: { name: "x" } }).event_properties));
check("a mode that isn't free or finish is dropped", !("mode" in serverEvent({ ...built, mode: "typedtoken" }).event_properties));
check("an upgrade that already existed is opened, not built", serverEvent({ ...built, op: "upgrade", outcome: "opened" }).event_properties.outcome === "opened");
// The commander is the name in the pipeline's reply, never the request's spelling of it.
check("a build's commander comes from its deck", resultCommander("brew", { commander: { name: "Ghalta, Primal Hunger" }, valid: true }) === "Ghalta, Primal Hunger");
check("a readout's commander comes from the readout", resultCommander("scout", { readouts: [{ commander: { name: "Betor, Kin to All" } }] }) === "Betor, Kin to All");
check("a readout by playstyle (many commanders) has none", resultCommander("scout", { readouts: [{ commander: { name: "A" } }, { commander: { name: "B" } }] }) === undefined);
check("an upgrade's reply has none", resultCommander("upgrade", { slug: "x", built: true, commander: { name: "A" } }) === undefined);
check("an odd reply has none", resultCommander("brew", null) === undefined && resultCommander("brew", { commander: "typed" }) === undefined);
check("a readout is shown, not built", serverEvent({ op: "scout", viewer: "rater", outcome: "shown" }).event_type === "Readout Finished");
check("an upgrade has its own event", serverEvent({ ...built, op: "upgrade" }).event_type === "Upgrade Finished");
check("other ops send nothing", serverEvent({ ...built, op: "deck" }) === null && serverEvent({ ...built, op: "rate" }) === null);
check("an unknown viewer or outcome sends nothing", serverEvent({ ...built, viewer: "r1" }) === null && serverEvent({ ...built, outcome: "weird" }) === null);

// Never in a request's way: it returns before the send settles, and a failing or hanging send is swallowed.
let rejected = 0;
process.on("unhandledRejection", () => rejected++);
fetchDoes = () => new Promise(() => {}); // Amplitude never answers
const t0 = Date.now();
sendServerEvent(built);
check("a send that hangs doesn't hold the caller", Date.now() - t0 < 50);
fetchDoes = () => Promise.reject(new Error("network down"));
sendServerEvent(built);
fetchDoes = () => {
  throw new Error("fetch itself throws");
};
let threw = false;
try {
  sendServerEvent(built);
} catch {
  threw = true;
}
await tick();
await tick();
check("a failed send throws nothing", !threw && rejected === 0);

// A flood (say, of rate-limited requests) can't become a flood of calls: at most 10 unanswered sends at once.
fetchDoes = () => new Promise(() => {});
const before = sent.length;
for (let i = 0; i < 500; i++) sendServerEvent({ ...built, outcome: "rate_limited" });
check("sends are capped while earlier ones are unanswered", sent.length - before <= 10);

// The route sends them: every event op is a real op, and each way a request can end is reported.
const route = fs.readFileSync(new URL("../src/app/api/brew/route.ts", import.meta.url), "utf8");
const ops = JSON.parse(route.match(/const OPS = new Set\((\[[^\]]+\])\)/)[1]);
for (const op of Object.keys(SERVER_EVENTS)) check(`${op} is a known op`, ops.includes(op));
for (const outcome of ["rate_limited", "busy", "cancelled", "failed", "built", "opened", "shown"]) {
  check(`the route reports "${outcome}"`, route.includes(`"${outcome}"`));
}
check("the route takes the commander from the reply, not the request", route.includes("resultCommander(op, result)") && !/commander\s*[,}]\s*=\s*body|body\.commander/.test(route));
check("the owner is left out unless AMPLITUDE_TRACK_OWNER=1", route.includes('process.env.AMPLITUDE_TRACK_OWNER === "1"') && route.includes("ANALYTICS.viewers.includes") && route.includes("if (!tracked) return;"));
const browser = fs.readFileSync(new URL("../src/lib/analytics.ts", import.meta.url), "utf8");
check("builds and upgrades aren't counted twice (browser and server)", !/brew: "|upgrade: "/.test(browser.match(/const OP_EVENTS[^}]+}/)[0]));
check("the route never awaits the send", !/await\s+(ended|sendServerEvent)\(/.test(route));
// The footer (where /privacy goes) says so while a key is set.
const src = (path) => fs.readFileSync(new URL(`../src/${path}`, import.meta.url), "utf8");
const note = src("components/privacy-note.tsx").replace(/\s+/g, " ");
check("the footer shows the privacy note, and knows whether Amplitude runs", src("components/shell.tsx").includes("<PrivacyNote on={analytics} />") && src("app/layout.tsx").includes("analytics={!!amplitudeKey}"));
check("addresses are recorded, by the browser's events and the server's alike, and the footer says so",
  /ipAddress: true/.test(browser) && browser.includes("trackingOptions: { ipAddress: ANALYTICS.ipAddress }") &&
  route.includes("ANALYTICS.ipAddress ? visitorIp(request)") && /sendServerEvent\(\{[^}]*\bip,/.test(route) && /your IP address and rough location/.test(note));
// Session replay records typing, never the sign-in code: its field has the amp-mask class, which no setting undoes.
check("session replay runs, typing included, and the footer says so", /replayRate: 1/.test(browser) && /unmaskSelector: \["input", "textarea", "select"\]/.test(browser) && /session replay .* recorded, including what you type/.test(note));
// The code's one field is CodeForm's (the sign-in page, and the public demo's code prompt): both files are checked.
const codeField = (src("components/code-prompt.tsx") + src("app/login/page.tsx")).match(/<input\b[\s\S]*?\/>/g) ?? [];
check("every field that takes the sign-in code is masked in replays", codeField.length > 0 && codeField.every((f) => /className="amp-mask /.test(f)) && src("app/login/page.tsx").includes("<CodeForm "));
const emailField = src("components/waitlist-form.tsx").match(/<input\b[\s\S]*?\/>/g) ?? [];
check("so is every field of the waitlist", emailField.length === 2 && emailField.every((f) => /className="amp-mask /.test(f)) && src("components/code-prompt.tsx").includes("<WaitlistForm />"));
check("the footer says what a waitlist email is for", /If you leave your email, I only use it to tell you when Transmute opens/.test(note));
check("password fields are masked everywhere", /maskSelector: \['input\[type="password"\]'/.test(browser));
check("the replay uses those masks, keeps its events in memory and takes only rates and masks from the dashboard",
  /sessionReplayPlugin\(\{[^}]*privacyConfig: REPLAY_PRIVACY, storeType: "memory", handleFetchConfig: replaySettings \}/.test(browser) &&
  browser.includes("{ configs: { sessionReplay: { sr_sampling_config, sr_privacy_config } } }"));
check("the replay is started, without holding up the events, and what it stores is removed",
  /startReplay\(amplitude, none\)\.catch/.test(browser) && !/await startReplay/.test(browser) && (browser.match(/\bsweep\(\)|, sweep\)/g) ?? []).length >= 4);
check("only guests and raters are tracked, and the SDK captures nothing by itself", browser.includes('viewers: ["guest", "rater"]') && browser.includes("autocapture: false"));
check("/privacy goes to the footer's line", src("app/privacy/page.tsx").includes('redirect("/#privacy")') && src("components/shell.tsx").includes('id="privacy"'));

if (fails) process.exit(1);
console.log("analytics_check: ok");
