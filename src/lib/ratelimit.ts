/**
 * Limits for the public demo's guests (per address) and for playgroup raters (per rater). Kept in memory: Transmute
 * runs on one machine by design, and a restart forgetting the counts is fine. The owner is never limited.
 *
 *   RATER_HEAVY_PER_HOUR    readouts and deck builds one rater may run in an hour (default 60)
 *   RATER_PLANS_PER_DAY     new game plans Claude writes for one rater in a day (default 5; counted by the
 *                           pipeline in data/plan-drafts.jsonl, so it survives a restart)
 *   GUEST_HEAVY_PER_HOUR    readouts and deck builds one address may run in an hour (default 30: about ten
 *                           commanders, each a readout, a free build and an upgrade)
 *   GUEST_HEAVY_PER_DAY     readouts and deck builds all guests together may run in a day (default 1500)
 *   GUEST_CALLS_PER_MINUTE  any guest request, per address (default 120)
 *
 * Joining the waitlist: 5 an hour per address, 200 a day in all.
 * A guest's star ratings: one per deck, 30 in all per address a day, 300 a day from everyone.
 */
const HOUR = 3600_000;
const num = (name: string, fallback: number) => Math.max(1, Number.parseInt(process.env[name] ?? "", 10) || fallback);

/** At most `max` hits per key in any `windowMs`. */
export class Window {
  // Fields spelled out (no constructor shorthand): scripts/access_check.mjs loads this file with Node's type stripping.
  private hits = new Map<string, number[]>();
  private readonly max: number;
  private readonly windowMs: number;
  constructor(max: number, windowMs: number) {
    this.max = max;
    this.windowMs = windowMs;
  }

  /** Seconds until this key may go again (0: go). Counts nothing. */
  wait(key: string, now = Date.now()): number {
    const recent = (this.hits.get(key) ?? []).filter((t) => t > now - this.windowMs);
    return recent.length >= this.max ? Math.max(1, Math.ceil((recent[0] + this.windowMs - now) / 1000)) : 0;
  }

  /** Takes back this key's latest hit: what it was counted for didn't happen. */
  giveBack(key: string) {
    this.hits.get(key)?.pop();
  }

  /** Seconds until this key may go again (0: go, and the hit is counted). */
  take(key: string, now = Date.now()): number {
    const recent = (this.hits.get(key) ?? []).filter((t) => t > now - this.windowMs);
    const wait = this.wait(key, now);
    if (!wait) recent.push(now);
    this.hits.set(key, recent);
    if (wait) return wait;
    if (this.hits.size > 20_000) this.sweep(now); // many addresses: forget the idle ones
    return 0;
  }

  private sweep(now: number) {
    for (const [k, v] of this.hits) if (!v.some((t) => t > now - this.windowMs)) this.hits.delete(k);
  }
}

const calls = new Window(num("GUEST_CALLS_PER_MINUTE", 120), 60_000);
const heavy = new Window(num("GUEST_HEAVY_PER_HOUR", 30), HOUR);
const allHeavy = new Window(num("GUEST_HEAVY_PER_DAY", 1500), 24 * HOUR);

const raterHeavy = new Window(num("RATER_HEAVY_PER_HOUR", 60), HOUR);
export const raterPlansPerDay = () => num("RATER_PLANS_PER_DAY", 5);

/** null: go ahead. Otherwise what to tell the rater, and how long to wait. */
export function raterLimit(id: string, isHeavy: boolean): { error: string; retryAfter: number } | null {
  const wait = isHeavy ? raterHeavy.take(id) : 0;
  return wait ? { error: `That's a lot of builds for one hour. Try again in ${Math.ceil(wait / 60)} minutes.`, retryAfter: wait } : null;
}

const joins = new Window(5, HOUR);
const allJoins = new Window(200, 24 * HOUR);
/** Whether this address, or everyone together, has joined the waitlist too often to go on. */
export const waitlistFull = (request: Request, now = Date.now()) => joins.take(clientIp(request), now) > 0 || allJoins.take("all", now) > 0;

const DAY = 24 * HOUR;
const stars = { deck: new Window(1, DAY), address: new Window(30, DAY), all: new Window(300, DAY) };
const starKeys = (request: Request, source: string, slug: string) => {
  const ip = clientIp(request);
  return [[stars.deck, `${ip} ${source} ${slug}`], [stars.address, ip], [stars.all, "all"]] as const;
};
/** null: go ahead, and it's counted. Otherwise what to tell the guest, and how long to wait; nothing is counted then.
 * source: "showcase" or "demo", since the same slug can be in both. */
export function publicRatingLimit(request: Request, source: string, slug: string, now = Date.now()): { error: string; retryAfter: number } | null {
  const keys = starKeys(request, source, slug);
  const [deck, address, all] = keys.map(([w, key]) => w.wait(key, now));
  if (deck) return { error: "You’ve rated this deck today.", retryAfter: deck };
  if (address || all) return { error: "That’s all the ratings for today. Come back tomorrow.", retryAfter: address || all };
  for (const [w, key] of keys) w.take(key, now);
  return null;
}
/** The rating wasn't saved, so it doesn't use up the day's. */
export const publicRatingFailed = (request: Request, source: string, slug: string) => {
  for (const [w, key] of starKeys(request, source, slug)) w.giveBack(key);
};

/** The visitor's address. Fly sets Fly-Client-IP itself; the first X-Forwarded-For entry is the fallback elsewhere. */
export function clientIp(request: Request): string {
  return (
    request.headers.get("fly-client-ip")?.trim() ||
    request.headers.get("x-forwarded-for")?.split(",")[0].trim() ||
    "local"
  );
}

/** null: go ahead. Otherwise what to tell the guest, and how long to wait. */
export function guestLimit(request: Request, isHeavy: boolean): { error: string; retryAfter: number } | null {
  const ip = clientIp(request);
  let wait = calls.take(ip);
  if (wait) return { error: "Slow down a little and try again.", retryAfter: wait };
  if (!isHeavy) return null;
  wait = heavy.take(ip);
  if (wait) return { error: `That's the demo's limit of builds for now. Try again in ${Math.ceil(wait / 60)} minutes.`, retryAfter: wait };
  wait = allHeavy.take("all");
  if (wait) return { error: "The demo has built its share of decks for today. The showcase decks are still open.", retryAfter: wait };
  return null;
}
