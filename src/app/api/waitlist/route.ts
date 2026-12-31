import { NextResponse } from "next/server";
import { dataPath } from "@/lib/pipeline";
import { waitlistFull } from "@/lib/ratelimit";
import { cleanEmail, join } from "@/lib/waitlist";

export const dynamic = "force-dynamic";

const LATER = "Something went wrong. Please try again later.";

/** Join the waitlist (src/lib/waitlist.ts). Open to everyone, and it only writes: nothing here reads the list back. */
export async function POST(request: Request) {
  const text = await request.text().catch(() => "");
  let body: { email?: unknown; website?: unknown } | null = null;
  try {
    body = text.length < 4000 ? JSON.parse(text) : null;
  } catch {}
  const email = cleanEmail(body?.email);
  if (!email) return NextResponse.json({ error: "That doesn't look like an email address." }, { status: 400 });
  if (body?.website) return NextResponse.json({ ok: true }); // the hidden field: only a bot fills it in
  if (waitlistFull(request)) return NextResponse.json({ error: LATER }, { status: 429 });
  if (!join(dataPath("waitlist.jsonl"), email)) return NextResponse.json({ error: LATER }, { status: 500 });
  return NextResponse.json({ ok: true });
}
