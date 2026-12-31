import fs from "fs";
import { NextResponse } from "next/server";
import path from "path";
import { viewerFrom } from "@/lib/access";
import { collectionFrom, decksDir } from "@/lib/collections";
import { dataPath } from "@/lib/pipeline";

export const dynamic = "force-dynamic";

export async function GET(request: Request, context: { params: Promise<{ slug: string }> }) {
  const { slug } = await context.params;
  const safe = slug.replace(/[^a-z0-9-]/g, "");
  // This collection's decks first; the eval round's decks live in the main folder.
  const own = path.join(decksDir(collectionFrom(request)), `${safe}.txt`);
  // A guest of the public demo downloads the sample collection's builds only (the showcase decks copy from the page).
  const file = fs.existsSync(own) || viewerFrom(request).kind === "guest" ? own : dataPath("decks", `${safe}.txt`);
  if (!safe || !fs.existsSync(file) || !maySeeDeck(file, request)) return NextResponse.json({ error: "No such deck." }, { status: 404 });
  return new NextResponse(fs.readFileSync(file, "utf8"), {
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Content-Disposition": `attachment; filename="${safe}.txt"`,
    },
  });
}

/** A deck built from a friend's collection ("collection": "R1") is for the owner and that friend (as in pipeline/api.py). */
function maySeeDeck(txt: string, request: Request): boolean {
  const viewer = viewerFrom(request);
  if (viewer.kind === "owner") return true;
  try {
    const own = String(JSON.parse(fs.readFileSync(txt.replace(/\.txt$/, ".json"), "utf8")).collection ?? "").trim().toLowerCase();
    return !own || (viewer.kind === "rater" && viewer.id === own);
  } catch (e) {
    // No saved JSON beside the list: nothing ties it to a collection. Anything else (unreadable, bad JSON): refuse.
    return (e as NodeJS.ErrnoException)?.code === "ENOENT";
  }
}
