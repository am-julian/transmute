// An upload that is cut off halfway through the file leaves the card list as it was (src/app/api/collection/route.ts).
// The process is ended (SIGKILL) while it writes; before, that left half a list and the old one was gone.
import { spawnSync } from "node:child_process";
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

const HEADER = "Name,Quantity,Scryfall ID\n";
const NEW = HEADER + "Made-up card,1,new\n".repeat(20_000); // about 380 KB
const OLD = HEADER + "Made-up card,4,old\n";

if (process.argv[2]) { // the site, in the folder it's run from
  const write = fs.writeFileSync;
  if (process.argv[2] === "cut") fs.writeFileSync = (file, body) => {
    write(file, body.slice(0, body.length / 2));
    process.kill(process.pid, "SIGKILL");
  };
  const { POST } = await import(pathToFileURL(path.join(SRC, "app/api/collection/route.ts")).href);
  const res = await POST(new Request("http://localhost/api/collection", { method: "POST", body: NEW, headers: process.argv[2] === "sample" ? { cookie: "tm_collection=demo" } : {} }));
  process.exit(res.ok ? 0 : 1);
}

const box = fs.mkdtempSync(path.join(os.tmpdir(), "upload-check-"));
fs.mkdirSync(path.join(box, "data"));
const list = path.join(box, "data", "collection.csv");
const python = path.join(box, "python"); // stands in for the pipeline, which reads the list after it's saved
fs.writeFileSync(python, "#!/bin/sh\ncat > /dev/null\necho '{\"owned\": 1}'\n", { mode: 0o755 });
const env = { ...process.env, PYTHON: python, OWNER_PASSWORD: "", FLY_APP_NAME: "" };
const site = (how) => spawnSync(process.execPath, ["--experimental-transform-types", "--no-warnings", fileURLToPath(import.meta.url), how], { cwd: box, env, encoding: "utf8" });
const fails = [];

fs.writeFileSync(list, OLD);
const cut = site("cut");
if (cut.signal !== "SIGKILL") fails.push(`the upload wasn't ended halfway (${cut.signal ?? cut.status}): ${cut.stderr.slice(0, 300)}`);
const left = fs.readFileSync(list, "utf8");
if (left !== OLD) fails.push(`an upload that was cut off left ${left.length} characters of the new list's ${NEW.length}, and the old list is gone`);
const whole = site("whole");
if (whole.status !== 0 || fs.readFileSync(list, "utf8") !== NEW) fails.push(`the next upload didn't go through: ${whole.stderr.slice(0, 300)}`);
const no = path.join(box, "no"); // a pipeline that can't read the list
fs.writeFileSync(no, "#!/bin/sh\ncat > /dev/null\nexit 1\n", { mode: 0o755 });
env.PYTHON = no;
fs.rmSync(list);
if (site("whole").status === 0 || fs.existsSync(list)) fails.push("a first list that can't be read was kept, so the sample never comes back");
env.PYTHON = python;
fs.mkdirSync(path.join(box, "data", "collections"));
const sample = path.join(box, "data", "collections", "demo.csv");
fs.writeFileSync(sample, OLD);
if (site("sample").status === 0 || fs.readFileSync(sample, "utf8") !== OLD) fails.push("an upload replaced the sample collection, which is in git");
fs.rmSync(box, { recursive: true, force: true });
console.log(fails.length ? ["upload_check FAILED:", ...fails].join("\n") : "upload_check: all passed");
process.exit(fails.length ? 1 : 0);
