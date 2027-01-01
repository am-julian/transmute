import fs from "fs";
import { NextResponse } from "next/server";
import path from "path";
import { OWNER, viewerFrom } from "@/lib/access";
import { DEMO_COLLECTION, collectionCsv, collectionEnv, collectionFrom } from "@/lib/collections";
import { runPipeline } from "@/lib/pipeline";

export const dynamic = "force-dynamic";
export const maxDuration = 300;

/** A stop at any moment leaves the old list or the new one whole: written beside it, then moved into place. */
function writeWhole(file: string, body: string | Buffer) {
  const tmp = path.join(path.dirname(file), `.${path.basename(file)}.${process.pid}.tmp`);
  fs.writeFileSync(tmp, body);
  fs.renameSync(tmp, file);
}

export async function POST(request: Request) {
  if (viewerFrom(request).kind !== "owner") {
    return NextResponse.json({ error: `Only ${OWNER} can do that.` }, { status: 403 });
  }
  const text = await request.text();
  if (!text || text.length < 20) {
    return NextResponse.json({ error: "Upload a ManaBox CSV." }, { status: 400 });
  }
  if (text.length > 8_000_000) {
    return NextResponse.json({ error: "That file is larger than 8 MB." }, { status: 400 });
  }
  const header = text.slice(0, 2000).split(/\r?\n/)[0];
  if (!header.includes("Scryfall ID") || !header.includes("Name")) {
    return NextResponse.json({ error: "That doesn't look like a ManaBox export (no Name / Scryfall ID columns)." }, { status: 400 });
  }
  const id = collectionFrom(request); // uploading replaces the collection switched on in the header
  if (id === DEMO_COLLECTION) { // it is in git, and it is what guests build from
    return NextResponse.json({ error: "The sample collection stays as it is. Switch to your own collection first." }, { status: 400 });
  }
  return inTurn(id, () => save(id, text));
}

async function save(id: string, text: string) {
  const csvPath = collectionCsv(id);
  const backup = fs.existsSync(csvPath) ? fs.readFileSync(csvPath) : null;
  try {
    writeWhole(csvPath, text);
    const result = await runPipeline<{ owned: number }>({ op: "refresh", label: "Uploaded ManaBox CSV" }, 290_000, collectionEnv(id));
    return NextResponse.json({ ok: true, cards: result.owned });
  } catch (error) {
    if (backup) writeWhole(csvPath, backup);
    else fs.rmSync(csvPath, { force: true }); // there was none: the next run starts from the sample again
    const message = error instanceof Error ? error.message : "Could not read that CSV.";
    return NextResponse.json({ error: message }, { status: 400 });
  }
}

/** One upload of a collection at a time. A failed one puts back the list it found, so with two at once it could put an
 * old list back over a newer one that was already saved. */
const uploads = new Map<string, Promise<unknown>>();
function inTurn<T>(id: string, upload: () => Promise<T>): Promise<T> {
  const mine = (uploads.get(id) ?? Promise.resolve()).then(upload, upload);
  uploads.set(id, mine);
  return mine;
}
