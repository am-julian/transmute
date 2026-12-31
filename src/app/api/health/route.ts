import fs from "fs";
import { NextResponse } from "next/server";
import { dataPath } from "@/lib/pipeline";

export const dynamic = "force-dynamic";

/** For Fly's health check and an uptime ping: the server answers and the data volume is there. Says nothing else. */
export function GET() {
  const ok = fs.existsSync(dataPath("decks"));
  return NextResponse.json({ ok }, { status: ok ? 200 : 503 });
}
