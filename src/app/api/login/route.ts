import { NextResponse } from "next/server";
import { COOKIE, signIn } from "@/lib/access";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const body = (await request.json().catch(() => null)) as { code?: unknown } | null;
  const code = typeof body?.code === "string" ? body.code.trim().slice(0, 200) : "";
  const session = signIn(code);
  if (!session) {
    await new Promise((r) => setTimeout(r, 800)); // slow down guessing
    return NextResponse.json({ error: "That code didn't work. Please try again." }, { status: 401 });
  }
  const res = NextResponse.json({ ok: true, next: session.kind === "rater" ? "/eval" : "/" });
  res.cookies.set(COOKIE, session.value, {
    httpOnly: true,
    sameSite: "lax",
    secure: new URL(request.url).protocol === "https:" || request.headers.get("x-forwarded-proto") === "https",
    path: "/",
    maxAge: session.maxAge,
  });
  return res;
}
