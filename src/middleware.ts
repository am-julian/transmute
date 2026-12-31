import { NextResponse, type NextRequest } from "next/server";
import { COOKIE, guestMay, viewerFromCookie } from "@/lib/access";

/**
 * Sign-in and rater mode. Everyone signs in on /login. Raters can look around the whole app, read-only;
 * the owner can do everything. /api/brew also checks each op (src/app/api/brew/route.ts).
 *
 * The public demo (PUBLIC_DEMO=1): someone not signed in is a guest and gets the pages guestMay allows, nothing else.
 */
const PUBLIC = new Set(["/login", "/api/login", "/api/logout", "/api/health", "/api/waitlist", "/privacy", "/robots.txt", "/sitemap.xml"]);
/** Redirect on the host the browser used. Self-hosted Next builds request.url from its own hostname (localhost),
 * so new URL(path, request.url) would send people to http://localhost:8080 on Fly. */
function goTo(request: NextRequest, path: string) {
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  const proto = request.headers.get("x-forwarded-proto") ?? request.nextUrl.protocol.replace(":", "");
  return NextResponse.redirect(host ? new URL(path, `${proto}://${host}`) : new URL(path, request.url));
}

export function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const api = pathname.startsWith("/api/");
  if (pathname === "/api/health") return NextResponse.next(); // answers even before the secrets are set
  const viewer = viewerFromCookie(request.cookies.get(COOKIE)?.value);

  if (viewer.kind === "misconfigured") {
    const msg = `Transmute isn't set up yet: ${viewer.reason}`;
    return api ? NextResponse.json({ error: msg }, { status: 503 }) : new NextResponse(msg, { status: 503 });
  }
  if (viewer.kind === "owner" || PUBLIC.has(pathname)) return NextResponse.next();
  if (viewer.kind === "guest" && guestMay(pathname)) return NextResponse.next();
  if (viewer.kind === "anonymous" || viewer.kind === "guest") {
    return api
      ? NextResponse.json({ error: "Sign in first." }, { status: 401 })
      : goTo(request, "/login");
  }

  // A rater: every page, read-only. /api/brew allows only the ops in RATER_OPS; the collection upload and
  // bootstrap routes are owner-only.
  return NextResponse.next();
}

export const config = {
  // Node runtime: the session check uses node:crypto.
  runtime: "nodejs",
  matcher: ["/((?!_next/static|_next/image|fonts/|brand/|icon.svg|favicon.ico).*)"],
};
