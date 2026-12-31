import { NextResponse } from "next/server";
import { viewerFrom } from "@/lib/access";
import { COLLECTION_COOKIE, collectionFrom, listCollections } from "@/lib/collections";

export const dynamic = "force-dynamic";

function signedIn(request: Request) {
  const kind = viewerFrom(request).kind;
  return kind === "owner" || kind === "rater";
}

/** The collections this viewer can switch between (src/lib/collections.ts), and the one switched on. */
export function GET(request: Request) {
  if (!signedIn(request)) return NextResponse.json({ error: "Sign in first." }, { status: 403 });
  return NextResponse.json({ collections: listCollections(viewerFrom(request)), current: collectionFrom(request) });
}

/** Switch collections: { id }. Only to one this viewer may see: the owner any, a friend the owner's or their own. */
export async function POST(request: Request) {
  if (!signedIn(request)) return NextResponse.json({ error: "Sign in first." }, { status: 403 });
  const body = (await request.json().catch(() => null)) as { id?: unknown } | null;
  const id = typeof body?.id === "string" ? body.id : "";
  if (!listCollections(viewerFrom(request)).some((c) => c.id === id)) return NextResponse.json({ error: "No such collection." }, { status: 400 });
  const res = NextResponse.json({ ok: true, current: id });
  res.cookies.set(COLLECTION_COOKIE, id, { path: "/", sameSite: "lax", maxAge: 60 * 60 * 24 * 365, httpOnly: true, secure: process.env.NODE_ENV === "production" });
  return res;
}
