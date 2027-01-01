// The owner's id and name (OWNER_ID, OWNER_NAME): the site (src/lib/access.ts) and the pipeline (pipeline/cardbase.py) go by the same
// setting. If one of them didn't, the owner's own ratings would be looked for under another name and not be found.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import { register } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const SRC = path.join(ROOT, "src");

if (process.argv[2] === "site") { // what the site makes of the settings it was started with, in the folder it's run from
  // "@/x" is src/x, as in tsconfig.json; next/server is a stand-in, so the route runs without Next.
  register(`data:text/javascript,${encodeURIComponent(`
  const next = "data:text/javascript," + encodeURIComponent("export class NextResponse extends Response { static json(b, i = {}) { return new NextResponse(JSON.stringify(b), i); } }");
  export const resolve = (name, context, onward) => name === "next/server" ? { url: next, shortCircuit: true }
    : name.startsWith("@/") ? onward(${JSON.stringify(pathToFileURL(SRC).href)} + name.slice(1) + ".ts", context) : onward(name, context);`)}`);
  const load = (file) => import(pathToFileURL(path.join(SRC, file)).href);
  const access = await load("lib/access.ts");
  const collections = await load("lib/collections.ts");
  const upload = await (await load("app/api/collection/route.ts")).POST(new Request("http://localhost/", { method: "POST", headers: { cookie: "tm_session=x" } }));
  const signed = access.signIn("owner-password-1");
  const owner = access.viewerFromCookie(signed?.value);
  const friend = access.viewerFromCookie(access.signIn("friend-code-1")?.value);
  const taken = access.signIn("taken-code-12"); // a rater named "boss": nobody, once that is the owner's id
  console.log(JSON.stringify({
    id: signed?.value.split(".")[2], owner: owner.kind, friend: friend.kind, taken: taken?.kind ?? null, refused: (await upload.json()).error,
    cookie: collections.collectionFromCookie("boss", owner), file: collections.collectionJson(collections.DEFAULT_COLLECTION),
    label: collections.listCollections(owner)[0].label, whose: collections.whoseFor(friend, collections.DEFAULT_COLLECTION),
  }));
  process.exit();
}

const fails = [];
const check = (what, got, want) => {
  if (JSON.stringify(got) !== JSON.stringify(want)) fails.push(`${what}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
};
const box = fs.mkdtempSync(path.join(os.tmpdir(), "owner-check-"));
const clean = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(OWNER_|TRANSMUTE_|FLY_|PUBLIC_DEMO|FEEDBACK_GITHUB_)/.test(k)));
const raters = { boss: { code: "taken-code-12" }, owner: { code: "taken-code-12" }, r1: { code: "friend-code-1" } };
const secrets = { OWNER_PASSWORD: "owner-password-1", SESSION_SECRET: "s".repeat(40), RATERS: JSON.stringify(raters) };
const run = (cmd, args, env) => {
  const r = spawnSync(cmd, args, { cwd: box, encoding: "utf8", env: { ...clean, ...env } });
  try {
    return JSON.parse(r.stdout);
  } catch {
    return r.stderr.trim().split("\n").at(-1);
  }
};
const site = (env) => run(process.execPath, ["--experimental-strip-types", "--no-warnings", fileURLToPath(import.meta.url), "site"], { ...secrets, ...env });
// The pipeline: whose card list an id stands for, and whether ratings saved earlier under `saved` are the owner's, as the site asks for them.
const pipeline = (saved, env) => run("python3", ["-c", `
import json, sys
from pathlib import Path
sys.path.insert(0, ${JSON.stringify(path.join(ROOT, "pipeline"))})
import api, evals
evals.DATA = data = Path("data")
evals.DIR, evals.STATE = data / "evals", data / "evals/state.json"
for name, body in {"decks/x.json": {"build": "free", "commander": {"name": "X"}}, "evals/state.json": {"order": ["x"], "assign": {"r1": ["x"]}},
                   "evals/${saved}.json": {"x": {"scores": {"plan": 4}, "ts": 1}}}.items():
    (data / name).parent.mkdir(parents=True, exist_ok=True)
    (data / name).write_text(json.dumps(body))
got = api._run({"op": "eval_state", "rater": api.OWNER})
print(json.dumps({"id": api.OWNER, "owner": got["owner"], "found": [d["mine"] is not None for d in got["decks"]], "own list": api.COLLECTION_ID is None}))
(data / "evals/${saved}.json").unlink()
`], env);

const named = { OWNER_ID: "boss", OWNER_NAME: "Robin" };
const plain = { owner: "owner", friend: "rater", taken: null };
check("the site, with both set", site(named), { id: "boss", ...plain, refused: "Only Robin can do that.", cookie: "boss", file: "collection.json", label: "Robin", whose: "Robin's" });
check("the site, with neither", site({}), { id: "owner", ...plain, taken: "rater", refused: "Only the owner can do that.", cookie: "owner", file: "collection.json", label: "My collection", whose: "the owner's" });
const theirs = { owner: true, found: [true], "own list": true };
check("the pipeline, with both set", pipeline("boss", { ...named, TRANSMUTE_COLLECTION: "boss" }), { id: "boss", ...theirs });
check("the pipeline, with neither", pipeline("owner", { TRANSMUTE_COLLECTION: "owner" }), { id: "owner", ...theirs });
check("what was saved under another id isn't found", pipeline("boss", {}), { id: "owner", ...theirs, found: [false] });
for (const OWNER_ID of ["claude", "demo", "guest", "Two Words"]) check(`OWNER_ID=${OWNER_ID} signs nobody in`, site({ OWNER_ID }).id, undefined);
const route = fs.readFileSync(path.join(SRC, "app/api/brew/route.ts"), "utf8");
check("the site tells the pipeline the owner's id", /body\.rater = .*: OWNER_ID;/.test(route), true);
// A private copy that is somebody's live site (pipeline/collection_check.py says how it is marked) has to say whose it is.
if (fs.readFileSync(path.join(ROOT, ".gitignore"), "utf8").split("\n").includes("# This is a private copy")) {
  check("fly.toml sets OWNER_ID", /^\s*OWNER_ID\s*=\s*"[a-z0-9_-]+"/m.test(fs.readFileSync(path.join(ROOT, "fly.toml"), "utf8")), true);
}

fs.rmSync(box, { recursive: true });
if (fails.length) {
  console.error(`owner_check FAILED:\n  ${fails.join("\n  ")}`);
  process.exit(1);
}
console.log("owner_check: the site and the pipeline agree on who the owner is.");
