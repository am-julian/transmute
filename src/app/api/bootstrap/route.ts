import crypto from "crypto";
import fs from "fs";
import { NextResponse } from "next/server";
import { OWNER, viewerFrom } from "@/lib/access";
import { collectionCsv, collectionEnv, collectionFrom, collectionJson } from "@/lib/collections";
import { readJson, runPipeline } from "@/lib/pipeline";

export const dynamic = "force-dynamic";
export const maxDuration = 300;

type Page = Record<string, unknown> & { csv?: string };

/** The page's rows, or null when there are none yet or the file can't be read. */
function saved(id: string): Page | null {
  try {
    return readJson<Page>(collectionJson(id));
  } catch {
    return null;
  }
}

/** Were these rows made from the card list on disk? An upload saves the list first and the rows after it, so a stop in
 * between leaves the rows of the old list. */
function current(id: string, page: Page | null): boolean {
  const csv = collectionCsv(id);
  return !fs.existsSync(csv) || page?.csv === crypto.createHash("sha256").update(fs.readFileSync(csv)).digest("hex");
}

const rebuilding = new Map<string, Promise<unknown>>(); // page loads that find the same old rows share one rebuild

async function collectionPage(id: string): Promise<Page | null> {
  const page = saved(id);
  if (current(id, page)) return page;
  let run = rebuilding.get(id);
  if (!run) {
    run = runPipeline({ op: "refresh" }, 290_000, collectionEnv(id)).finally(() => rebuilding.delete(id));
    rebuilding.set(id, run);
  }
  await run.catch((e) => console.error("bootstrap: couldn't rebuild the Collection page:", e));
  return saved(id);
}

export async function GET(request: Request) {
  // Raters may browse the collection (read-only); uploading a new CSV stays owner-only (api/collection).
  const kind = viewerFrom(request).kind;
  if (kind !== "owner" && kind !== "rater") {
    return NextResponse.json({ error: `Only ${OWNER} can do that.` }, { status: 403 });
  }
  const collection = await collectionPage(collectionFrom(request));
  if (!collection) {
    return NextResponse.json(
      { error: "The collection hasn't been indexed yet. Run npm run index." },
      { status: 503 },
    );
  }
  return NextResponse.json(collection);
}
