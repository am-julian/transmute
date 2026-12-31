import { NextResponse } from "next/server";
import { COOKIE } from "@/lib/access";

export const dynamic = "force-dynamic";

export async function GET() {
  // Relative on purpose: see goTo in src/middleware.ts.
  const res = new NextResponse(null, { status: 307, headers: { Location: "/login" } });
  res.cookies.delete(COOKIE);
  return res;
}
