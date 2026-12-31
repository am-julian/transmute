import fs from "fs";
import { NextResponse } from "next/server";
import { viewerFrom } from "@/lib/access";
import { collectionCsv, collectionEnv, collectionFrom } from "@/lib/collections";
import { runPipeline } from "@/lib/pipeline";

export const dynamic = "force-dynamic";
export const maxDuration = 300;

export async function POST(request: Request) {
  if (viewerFrom(request).kind !== "owner") {
    return NextResponse.json({ error: "Only the owner can do that." }, { status: 403 });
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
  const csvPath = collectionCsv(id);
  const backup = fs.existsSync(csvPath) ? fs.readFileSync(csvPath) : null;
  try {
    fs.writeFileSync(csvPath, text);
    const result = await runPipeline<{ owned: number }>({ op: "refresh", label: "Uploaded ManaBox CSV" }, 290_000, collectionEnv(id));
    return NextResponse.json({ ok: true, cards: result.owned });
  } catch (error) {
    if (backup) fs.writeFileSync(csvPath, backup);
    else fs.rmSync(csvPath, { force: true }); // there was none: the next run starts from the sample again
    const message = error instanceof Error ? error.message : "Could not read that CSV.";
    return NextResponse.json({ error: message }, { status: 400 });
  }
}
