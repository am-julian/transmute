import { NextResponse } from "next/server";
import { viewerFrom } from "@/lib/access";
import { collectionFrom, collectionJson } from "@/lib/collections";
import { readJson } from "@/lib/pipeline";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  // Raters may browse the collection (read-only); uploading a new CSV stays owner-only (api/collection).
  const kind = viewerFrom(request).kind;
  if (kind !== "owner" && kind !== "rater") {
    return NextResponse.json({ error: "Only the owner can do that." }, { status: 403 });
  }
  const collection = readJson<Record<string, unknown>>(collectionJson(collectionFrom(request)));
  if (!collection) {
    return NextResponse.json(
      { error: "The collection hasn't been indexed yet. Run npm run index." },
      { status: 503 },
    );
  }
  return NextResponse.json(collection);
}
