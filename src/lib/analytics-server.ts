import crypto from "crypto";
import { isIP } from "net";

/**
 * Amplitude events sent by the server (from src/app/api/brew/route.ts): how each readout, build and upgrade ended.
 * The browser side is src/lib/analytics.ts; this uses the same key, AMPLITUDE_API_KEY (and AMPLITUDE_SERVER_ZONE),
 * and with no key nothing is sent.
 *
 * Three promises, each checked by scripts/analytics_check.mjs:
 *   - An event never slows or breaks a request: it is sent after the answer is ready, nobody waits for it, and a
 *     failure to send is dropped. So are events past MAX_PER_MINUTE or MAX_IN_FLIGHT, so a flood of refused
 *     requests can't become a flood of calls to Amplitude.
 *   - Only the properties in PROPERTIES leave the server, each as a short fixed value. Never anything typed (a
 *     playstyle description), and never the owner's binder names, star ratings or deck notes (see forGuest in the
 *     route): a property that isn't listed here can't be sent by mistake.
 *   - A guest gets no id of ours and no cookie: each event carries a new random id, plus the visitor's IP address,
 *     from which Amplitude works out country, region and city (ANALYTICS.ipAddress). A rater's events go under
 *     their rater id, as in the browser (ANALYTICS.raterIds). Both are the owner's choices, Dec 25, 2026.
 *
 * Changing what is sent changes a public statement: edit src/components/privacy-note.tsx (the footer) in the same pull request.
 */

/** The /api/brew ops that send an event, and its name. The browser's own events (OP_EVENTS in analytics.ts) count
 * successes seen by a page; these count every request the server answered, whatever the answer. */
export const SERVER_EVENTS: Record<string, string> = {
  scout: "Readout Finished",
  brew: "Build Finished",
  upgrade: "Upgrade Finished",
};

/** How a request ended. built: a deck was built or upgraded. opened: the upgrade at that budget already existed and
 * was handed back. shown: a readout was returned. failed: the pipeline said no or broke. rate_limited: over the hourly or daily limit (429). busy: every slot and the queue were full
 * (503). cancelled: the visitor left before it finished. */
export type Outcome = "built" | "opened" | "shown" | "failed" | "rate_limited" | "busy" | "cancelled";
const OUTCOMES = new Set<string>(["built", "opened", "shown", "failed", "rate_limited", "busy", "cancelled"]);

/** Every property an event may carry. Anything else is dropped. */
export const PROPERTIES = ["source", "viewer", "outcome", "reason", "commander", "mode", "valid", "seconds"] as const;
type Properties = Partial<Record<(typeof PROPERTIES)[number], string | number | boolean>>;

const VIEWERS = new Set(["owner", "rater", "guest"]);
const REASONS = new Set(["refused", "too_long", "error"]);
const MODES = new Set(["free", "finish"]); // shells.MODES: owned cards only, or with buys
const MAX_NAME = 80; // the longest commander pairings are under this

export type ServerEvent = { event_type: string; event_properties: Properties };

export type Ended = {
  op: string;
  /** owner, rater or guest. */
  viewer: string;
  /** A rater's id (the key in RATERS), when raters are recorded under it. Never set for a guest or the owner. */
  raterId?: string;
  /** The visitor's address (visitorIp), when addresses are recorded. Left out of the event if it isn't one. */
  ip?: string;
  outcome: Outcome;
  /** For "failed". refused: the pipeline's own answer (no stored plan, not enough cards). too_long: timed out. */
  reason?: string;
  /** The commander's name as the pipeline gave it back (resultCommander), never the request's own text. */
  commander?: unknown;
  /** The request's mode: sent only when it is one of MODES. */
  mode?: unknown;
  /** A build's own verdict on its deck (legal or not). */
  valid?: unknown;
  ms?: number;
};

/** The event for a request that ended, or null when this op sends none. Pure: nothing is sent here. */
export function serverEvent(e: Ended): ServerEvent | null {
  const event_type = SERVER_EVENTS[e.op];
  if (!event_type || !VIEWERS.has(e.viewer) || !OUTCOMES.has(e.outcome)) return null;
  const done = e.outcome === "built" || e.outcome === "opened" || e.outcome === "shown";
  const props: Properties = { source: "server", viewer: e.viewer, outcome: e.outcome };
  if (e.outcome === "failed" && typeof e.reason === "string" && REASONS.has(e.reason)) props.reason = e.reason;
  if (done && typeof e.commander === "string" && e.commander.trim() && e.commander.length <= MAX_NAME) props.commander = e.commander.trim();
  if (typeof e.mode === "string" && MODES.has(e.mode)) props.mode = e.mode;
  if (done && typeof e.valid === "boolean") props.valid = e.valid;
  if (typeof e.ms === "number" && Number.isFinite(e.ms) && e.ms >= 0) props.seconds = Math.round(e.ms / 100) / 10;
  // The list is the rule: whatever the lines above do, only listed properties go out.
  const event_properties: Properties = {};
  for (const k of PROPERTIES) if (props[k] !== undefined) event_properties[k] = props[k];
  return { event_type, event_properties };
}

/** The commander's name in the pipeline's reply: a build's deck, or a readout asked for by commander. A readout by
 * playstyle lists twenty commanders and an upgrade answers with a slug, so those have none. This is the card's own
 * name, so a request's spelling ("ghalta, pri") never goes out. */
export function resultCommander(op: string, result: unknown): string | undefined {
  const r = result as { commander?: { name?: unknown }; readouts?: { commander?: { name?: unknown } }[] } | null;
  if (!r || typeof r !== "object") return undefined;
  const one = Array.isArray(r.readouts) && r.readouts.length === 1 ? r.readouts[0] : undefined;
  const name = op === "brew" ? r.commander?.name : op === "scout" ? one?.commander?.name : undefined;
  return typeof name === "string" ? name : undefined;
}

/** The visitor's address, only where it can be believed: on Fly, whose proxy sets Fly-Client-IP itself and overwrites
 * whatever a client sent. Anywhere else (X-Forwarded-For, a local run) a visitor could write their own, so there is
 * none, and the event goes without a location rather than a false one. clientIp in ratelimit.ts is looser on purpose:
 * it needs some key for every request. */
export function visitorIp(request: Request): string | undefined {
  return process.env.FLY_APP_NAME ? request.headers.get("fly-client-ip")?.trim() || undefined : undefined;
}

/** Sends dropped past these: a burst of refused requests (a flood hitting the rate limit) must not turn into as
 * many calls to Amplitude. Counts above them are lost, which is fine for counts. */
const MAX_PER_MINUTE = 120;
const MAX_IN_FLIGHT = 10;
let minute = 0;
let sentThisMinute = 0;
let inFlight = 0;

const RATER_ID = /^[a-z0-9][a-z0-9_-]{0,31}$/; // as in src/lib/access.ts

const ENDPOINT = { US: "https://api2.amplitude.com/2/httpapi", EU: "https://api.eu.amplitude.com/2/httpapi" };
const SEND_TIMEOUT_MS = 3000;

/** Send one event and don't wait for it. Returns at once; never throws; does nothing without AMPLITUDE_API_KEY. */
export function sendServerEvent(e: Ended): void {
  try {
    const api_key = process.env.AMPLITUDE_API_KEY?.trim();
    if (!api_key) return;
    const event = serverEvent(e);
    if (!event) return;
    const now = Math.floor(Date.now() / 60_000);
    if (now !== minute) [minute, sentThisMinute] = [now, 0];
    if (sentThisMinute >= MAX_PER_MINUTE || inFlight >= MAX_IN_FLIGHT) return;
    sentThisMinute++;
    // device_id: a new random id for every event, so no id links a guest's events (their address still can).
    // ip: the visitor's, spelled out. Never "$remote" as in the browser: from here that would be this server's own.
    // user_id: only a rater's id.
    const ip = typeof e.ip === "string" && isIP(e.ip) ? e.ip : undefined;
    const user_id = e.viewer === "rater" && typeof e.raterId === "string" && RATER_ID.test(e.raterId) ? e.raterId : undefined;
    const body = JSON.stringify({
      api_key,
      events: [{ ...event, ...(user_id ? { user_id } : {}), ...(ip ? { ip } : {}), device_id: crypto.randomUUID(), insert_id: crypto.randomUUID(), time: Date.now() }],
      options: { min_id_length: 1 }, // rater ids can be short ("r1")
    });
    const url = process.env.AMPLITUDE_SERVER_ZONE === "EU" ? ENDPOINT.EU : ENDPOINT.US;
    inFlight++;
    let settled = false;
    const done = () => {
      if (!settled) inFlight--;
      settled = true;
    };
    try {
      void fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body, signal: AbortSignal.timeout(SEND_TIMEOUT_MS) })
        .then((r) => r.body?.cancel())
        .catch(() => {}) // Amplitude down, blocked or slow: the count is lost, the request isn't
        .finally(done);
    } catch {
      done();
    }
  } catch {
    // analytics must never break a request
  }
}
