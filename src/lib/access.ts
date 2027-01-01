import crypto from "crypto";

/**
 * Who is asking. Sign-in is a code typed on /login, kept in a signed cookie.
 *
 *   OWNER_PASSWORD  the owner's password: full access.
 *   RATERS          JSON, one personal code per playgroup rater:
 *                   {"r1": {"name": "Rater 1", "code": "long-random-code"}}
 *                   Raters rate in the eval, browse read-only, and can build decks from the owner's collection, with
 *                   Claude writing the plan for a commander that has none (capped per day: RATER_PLANS_PER_DAY).
 *                   Their builds are saved with "creator": <id> and never over someone else's deck. They can't
 *                   edit a saved deck. Their ratings go to data/evals/<id>.json.
 *   OWNER_ID        The owner's id on what they save, "owner" unless set (pipeline/cardbase.py reads it too). On a site that
 *                   is in use, changing it hides what they saved under the old one.
 *   OWNER_NAME      What the site calls the owner when someone else is looking. Unset: "the owner".
 *   SESSION_SECRET  Signs the sign-in cookie. Changing it signs everyone out.
 *
 *   PUBLIC_DEMO     "1" opens the public demo: someone with no sign-in is a guest instead of being sent to /login.
 *                   Guests browse the showcase and build from the sample collection; they never reach Claude,
 *                   The owner's collection, the eval, or anything that changes saved data (GUEST_OPS below).
 *
 * On Fly these are secrets (`fly secrets set ...`). With no OWNER_PASSWORD set the app is open (local use),
 * except on Fly (FLY_APP_NAME is set), where it refuses everyone until the secrets are in place.
 */
export const COOKIE = "tm_session";
const MAX_AGE_S = 30 * 24 * 3600;
const RATER_ID = /^[a-z0-9][a-z0-9_-]{0,31}$/;
export const OWNER_ID = process.env.OWNER_ID?.trim() || "owner";
/** The owner's name, or "". */
export const OWNER_NAME = process.env.OWNER_NAME?.trim() || "";
/** The owner in a sentence: "Only ... can do that", "...'s collection". */
export const OWNER = OWNER_NAME || "the owner";
const NOT_A_PERSON = ["claude", "agent", "state", "demo", "guest"]; // other files in data/evals, the sample collection, and a visitor
const RESERVED = new Set(["owner", OWNER_ID, ...NOT_A_PERSON]);
const MIN_CODE = 8;

export type Viewer =
  | { kind: "owner" }
  | { kind: "rater"; id: string; name: string }
  | { kind: "guest" } // the public demo (PUBLIC_DEMO=1), not signed in
  | { kind: "anonymous" } // must sign in
  | { kind: "misconfigured"; reason: string };

/** What a playgroup rater may call: their eval, everything that only reads, and building a deck (RATER_BUILD_OPS;
 * The owner, Dec 24: the playgroup playtests, with Claude writing plans for new commanders). No edits to a saved deck. */
export const RATER_BUILD_OPS = new Set(["brew", "upgrade"]);
/** Rater ops that take seconds of CPU or may ask Claude: the ones their hourly limit counts. */
export const RATER_HEAVY_OPS = new Set([...RATER_BUILD_OPS, "scout"]);
export const RATER_OPS = new Set([
  "eval_state", "eval_submit", "deck", "decks", "names", "home", "idle", "card_search", "search_commanders",
  "archetypes", "commanders", "core", "shells", "add_options", "potential_adds", "card_feedback", "prefs", "scout",
  "plan_draft", ...RATER_BUILD_OPS,
]);

/** What a guest of the public demo may call. Reads, plus building from the sample collection with a stored plan
 * (the route turns Claude off and pins the collection). No eval, no prefs, no edits to a saved deck. The one thing a
 * guest writes besides a build is a star rating (rate_public): kept apart, never read by ratings, plans or lessons. */
export const GUEST_OPS = new Set([
  "deck", "decks", "names", "search_commanders", "scout", "brew", "upgrade", "demo_commanders", "rate_public",
]);
/** Guest ops that build and save a deck. */
export const GUEST_BUILD_OPS = new Set(["brew", "upgrade"]);
/** Guest ops that take seconds of CPU (a build, or the readout before it): the ones the hourly limit counts. */
export const GUEST_HEAVY_OPS = new Set([...GUEST_BUILD_OPS, "scout"]);
/** The budgets a guest or a rater may build at: $0 or $100, whatever the page asked for. */
export const pinnedBudget = (asked: unknown) => (Number(asked) > 0 ? 100 : 0);
/** What a guest may do on the showcase (the owner's sim-checked decks) rather than the sample collection: read, and
 * leave a star rating. */
export const SHOWCASE_OPS = new Set(["deck", "decks", "rate_public"]);

/** May this viewer call this /api/brew op? showcase: a guest reading the owner's decks rather than the sample's. */
export function mayCall(viewer: Viewer, op: string, showcase = false): boolean {
  if (viewer.kind === "owner") return true;
  if (viewer.kind === "rater") return RATER_OPS.has(op);
  if (viewer.kind === "guest") return (showcase ? SHOWCASE_OPS : GUEST_OPS).has(op);
  return false;
}

/** What a guest may open. Anything not listed (the collection, the eval, the exploratory pages) needs a sign-in. */
const GUEST_EXACT = new Set(["/", "/decks", "/api/brew"]);
const GUEST_PREFIX = ["/decks/", "/showcase/", "/api/decks/"];
export function guestMay(pathname: string): boolean {
  return GUEST_EXACT.has(pathname) || GUEST_PREFIX.some((p) => pathname.startsWith(p));
}

export const publicDemo = () => process.env.PUBLIC_DEMO === "1";
const signedOut = (): Viewer => (publicDemo() ? { kind: "guest" } : { kind: "anonymous" });

type Rater = { id: string; name: string; code: string };

function raters(): Rater[] {
  try {
    const raw = JSON.parse(process.env.RATERS || "{}") as Record<string, { name?: string; code?: string }>;
    return Object.entries(raw)
      .filter(([id, r]) => RATER_ID.test(id) && !RESERVED.has(id) && typeof r?.code === "string" && r.code.length >= MIN_CODE)
      .map(([id, r]) => ({ id, name: r.name?.trim() || id, code: r.code! }));
  } catch {
    return [];
  }
}

function config(): { open: true } | { open: false; secret: string } | { open: false; error: string } {
  const owner = process.env.OWNER_PASSWORD ?? "";
  if (!owner) {
    return process.env.FLY_APP_NAME ? { open: false, error: "OWNER_PASSWORD isn't set." } : { open: true };
  }
  if (!RATER_ID.test(OWNER_ID) || NOT_A_PERSON.includes(OWNER_ID)) return { open: false, error: "OWNER_ID must be a short lowercase id, and not claude, agent, state, demo or guest." };
  if (owner.length < MIN_CODE) return { open: false, error: `OWNER_PASSWORD must be at least ${MIN_CODE} characters.` };
  const secret = process.env.SESSION_SECRET ?? "";
  if (secret.length < 32) return { open: false, error: "SESSION_SECRET must be at least 32 characters." };
  return { open: false, secret };
}

function same(a: string, b: string): boolean {
  // Hash first so the comparison takes the same time whatever the lengths.
  const h = (s: string) => crypto.createHash("sha256").update(s).digest();
  return crypto.timingSafeEqual(h(a), h(b));
}

function sign(secret: string, payload: string): string {
  return crypto.createHmac("sha256", secret).update(payload).digest("base64url");
}

/** Who the cookie belongs to (the cookie's value, or undefined). */
export function viewerFromCookie(value: string | undefined): Viewer {
  const cfg = config();
  if ("error" in cfg) return { kind: "misconfigured", reason: cfg.error };
  if (cfg.open) return { kind: "owner" };
  const parts = (value ?? "").split(".");
  if (parts.length !== 5 || parts[0] !== "v1") return signedOut();
  const [v, kind, id, exp, mac] = parts;
  if (!same(mac, sign(cfg.secret, [v, kind, id, exp].join(".")))) return signedOut();
  if (!(Number(exp) > Date.now() / 1000)) return signedOut();
  if (kind === "owner") return { kind: "owner" };
  const r = raters().find((x) => x.id === id); // taken off the list: signed out
  return kind === "rater" && r ? { kind: "rater", id: r.id, name: r.name } : signedOut();
}

export function viewerFrom(request: Request): Viewer {
  const cookie = (request.headers.get("cookie") ?? "")
    .split(";")
    .map((c) => c.trim())
    .find((c) => c.startsWith(`${COOKIE}=`));
  return viewerFromCookie(cookie ? decodeURIComponent(cookie.slice(COOKIE.length + 1)) : undefined);
}

/** Check a typed code. Returns the cookie to set, or null. */
export function signIn(code: string): { value: string; maxAge: number; kind: "owner" | "rater" } | null {
  const cfg = config();
  if (!("secret" in cfg) || !code) return null;
  let who: { kind: "owner" | "rater"; id: string } | null = null;
  if (same(code, process.env.OWNER_PASSWORD!)) who = { kind: "owner", id: OWNER_ID };
  for (const r of raters()) if (same(code, r.code)) who ??= { kind: "rater", id: r.id };
  if (!who) return null;
  const payload = ["v1", who.kind, who.id, String(Math.floor(Date.now() / 1000) + MAX_AGE_S)].join(".");
  return { value: `${payload}.${sign(cfg.secret, payload)}`, maxAge: MAX_AGE_S, kind: who.kind };
}
