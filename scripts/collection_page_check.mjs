// The Collection page shows the card list on disk (src/app/api/bootstrap/route.ts). An upload saves the list, then the
// page's rows; before, a stop in between left the page on the old list until the next upload.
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

const box = fs.mkdtempSync(path.join(os.tmpdir(), "page-check-"));
fs.mkdirSync(path.join(box, "data"));
const list = path.join(box, "data", "collection.csv");
const rows = path.join(box, "data", "collection.json");
// The pipeline's own collection.build, with no card data (every row counts as unresolved): one line in runs per rebuild.
const python = path.join(box, "python");
fs.writeFileSync(python, `#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, ${JSON.stringify(path.join(SRC, "..", "pipeline"))})
import cardbase, collection
open("runs", "a").write("run\\n")
if os.path.exists("broken"):
    sys.exit("no card data")
cardbase.COLLECTION = Path("data/collection.csv")
Path("data/collection.json").write_text(json.dumps(collection.build(cb=SimpleNamespace(printings={}, by_name={}, cards={}))))
print(json.dumps({"owned": 0}))
`, { mode: 0o755 });
Object.assign(process.env, { PYTHON: python, OWNER_PASSWORD: "", FLY_APP_NAME: "" });
process.chdir(box);
const { GET } = await import(pathToFileURL(path.join(SRC, "app/api/bootstrap/route.ts")).href);
const open = async () => {
  const res = await GET(new Request("http://localhost/api/bootstrap")).catch((e) => new Response(JSON.stringify({ error: String(e) }), { status: 500 }));
  const body = await res.json();
  return res.ok ? body.stats.rows : `${res.status} ${body.error}`;
};
const csv = (n) => "Name,Quantity,Scryfall ID\n" + "Made-up card,1,x\n".repeat(n);
const runs = () => (fs.existsSync("runs") ? fs.readFileSync("runs", "utf8").trim().split("\n").length : 0);
const fails = [];
const check = (what, got, want) => { if (String(got) !== String(want)) fails.push(`${what}: got ${got}, want ${want}`); };

fs.writeFileSync(list, csv(3));
const built = spawnSync(python, { cwd: box, encoding: "utf8" });
if (built.status !== 0) fails.push(`the rows weren't built: ${built.stderr}`);
check("the page shows the list, with nothing to rebuild", [await open(), runs()], [3, 1]);
fs.writeFileSync(list, csv(5)); // a new list is saved, and the process stops before the rows
check("two visitors after a stop see the new list, built once", [...(await Promise.all([open(), open()])), runs()], [5, 5, 2]);
check("and it isn't built again", [await open(), runs()], [5, 2]);
fs.writeFileSync(rows, '{"stats": {"ro'); // rows cut off in the middle
check("rows that can't be read are built again", [await open(), runs()], [5, 3]);
fs.writeFileSync(list, csv(6));
fs.writeFileSync("broken", "");
const say = console.error;
console.error = () => {};
check("if they can't be built, the page still opens on what it has", await open(), 5);
console.error = say;
fs.rmSync("broken");
check("and catches up on the next visit", await open(), 6);
process.chdir("/");
fs.rmSync(box, { recursive: true, force: true });
console.log(fails.length ? ["collection_page_check FAILED:", ...fails].join("\n") : "collection_page_check: all passed");
process.exit(fails.length ? 1 : 0);
