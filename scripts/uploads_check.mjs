// Two uploads of one collection at once: the newer list stays (src/app/api/collection/route.ts). A failed upload puts back
// the list it found; before, when the first of two failed late, that was an old list, over the newer one already saved.
import fs from "node:fs";
import { register } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "src");
// "@/x" is src/x, as in tsconfig.json; next/server is a stand-in, so the route runs without Next.
register(`data:text/javascript,${encodeURIComponent(`
const next = "data:text/javascript," + encodeURIComponent("export class NextResponse extends Response { static json(b, i = {}) { return new NextResponse(JSON.stringify(b), i); } }");
export const resolve = (name, context, onward) => name === "next/server" ? { url: next, shortCircuit: true }
  : name.startsWith("@/") ? onward(${JSON.stringify(pathToFileURL(SRC).href)} + name.slice(1) + ".ts", context) : onward(name, context);`)}`);

const box = fs.mkdtempSync(path.join(os.tmpdir(), "uploads-check-"));
fs.mkdirSync(path.join(box, "data"));
const list = path.join(box, "data", "collection.csv");
const python = path.join(box, "python"); // stands in for the pipeline: slow, then an error, for the list named "first"
fs.writeFileSync(python, "#!/bin/sh\ncat > /dev/null\nif grep -q first data/collection.csv; then touch started; sleep 1; exit 1; fi\necho '{\"owned\": 1}'\n", { mode: 0o755 });
Object.assign(process.env, { PYTHON: python, OWNER_PASSWORD: "", FLY_APP_NAME: "" });
process.chdir(box);
const { POST } = await import(pathToFileURL(path.join(SRC, "app/api/collection/route.ts")).href);
const csv = (name) => `Name,Quantity,Scryfall ID\nMade-up card,1,${name}\n`;
const upload = (name) => POST(new Request("http://localhost/api/collection", { method: "POST", body: csv(name) }));

fs.writeFileSync(list, csv("old"));
const first = upload("first");
while (!fs.existsSync(path.join(box, "started"))) await new Promise((r) => setTimeout(r, 10));
const second = upload("second");
const said = [(await first).status, (await second).status];
const left = fs.readFileSync(list, "utf8");
const fails = [];
if (said.join() !== "400,200") fails.push(`the first should fail and the second be saved, got ${said}`);
if (left !== csv("second")) fails.push(`the second list was reported as saved, but the list on disk is "${left.trim().split(",").at(-1)}"`);
fs.writeFileSync(list, csv("old"));
fs.rmSync(path.join(box, "started"));
if ((await upload("first")).status !== 400 || fs.readFileSync(list, "utf8") !== csv("old")) fails.push("a failed upload alone should put the old list back");
process.chdir("/");
fs.rmSync(box, { recursive: true, force: true });
console.log(fails.length ? ["uploads_check FAILED:", ...fails].join("\n") : "uploads_check: all passed");
process.exit(fails.length ? 1 : 0);
