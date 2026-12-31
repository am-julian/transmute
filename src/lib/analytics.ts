/**
 * Amplitude analytics (browser), through the SDK's "lite" entry: the full one opens an IndexedDB database for its
 * own diagnostics even when they are off, and the owner chose to keep nothing in the browser. Off unless AMPLITUDE_API_KEY is set: with no key nothing loads and nothing is sent.
 *
 * The key is read on the server at request time (src/app/layout.tsx) and handed to <Analytics>, so on Fly it is a
 * plain runtime secret. It is not a NEXT_PUBLIC_ variable: those are fixed when the image is built, where no
 * secrets exist. An Amplitude API key is public by design (every visitor's browser sends it), but it stays out
 * of the repo.
 *
 * What is recorded (Dec 25, 2026): guests get no id of ours and no cookie, raters are recorded under their rater id, the
 * owner's visits are left out, and nothing is kept in the browser. The IP address and region are recorded, and session
 * replay films the page, typing included: what people type about cards is the feedback. The sign-in code is never recorded.
 * The settings below say that. Change them here, and change src/components/privacy-note.tsx (the footer) in the same
 * pull request so it stays true.
 */
export type ViewerKind = "owner" | "rater" | "guest" | "anonymous";

export const ANALYTICS = {
  /** Who sends events. Each event carries `viewer`. The owner is left out unless AMPLITUDE_TRACK_OWNER=1 (for
   * trying it locally, where everyone is the owner); "anonymous" is someone at the sign-in page. */
  viewers: ["guest", "rater"] as ViewerKind[],
  /** Raters' events go under their rater id (the key in RATERS). Guests never get an id of ours. */
  raterIds: true,
  /** Where Amplitude keeps its visitor id: "none" (a new random id on every page load, nothing kept in the
   * browser), "sessionStorage", "localStorage" or "cookie". With "none", unique-visitor counts run high.
   * Anything but "none" stores something in the browser: the footer must then say so. */
  identityStorage: "none" as "none" | "sessionStorage" | "localStorage" | "cookie",
  /** true: Amplitude records the visitor's IP address, and the country, region and city it works out from it. The
   * browser's events carry "$remote": Amplitude takes the address the request came from. false: neither is recorded. */
  ipAddress: true,
  /** The first page view of a page load also says where the visit came from: the referring site's name and the
   * link's utm_source, utm_medium and utm_campaign tags. */
  attribution: true,
  /** The share of page loads that session replay records (0: off), for the same viewers as the events. A rate set
   * in the Amplitude dashboard replaces it. */
  replayRate: 1,
};

/** What a replay shows of what people type: all of it, except the sign-in code. Fields are unmasked by name
 * because Amplitude masks them by default. The dashboard can mask more. A mask always wins over an unmask, and the code's
 * own field also has the amp-mask class (src/app/login/page.tsx), so the dashboard can't unmask it. */
const REPLAY_PRIVACY = {
  defaultMaskLevel: "light" as const,
  unmaskSelector: ["input", "textarea", "select"],
  maskSelector: ['input[type="password"]', 'input[autocomplete="current-password"]'],
};

/** /api/brew ops that send an event from the browser when they succeed (src/components/brew-ui.tsx). Builds and
 * upgrades are counted by the server instead (src/lib/analytics-server.ts: every outcome, not only successes), so
 * they aren't here: listing them again would count each build twice. */
const OP_EVENTS: Record<string, string> = {
  scout: "Commander Scouted",
};

type Client = typeof import("@amplitude/analytics-browser/lite");
let client: Promise<Client | null> | null = null;
let viewer: ViewerKind = "anonymous";

/** Unsent events wait here rather than in localStorage, so "none" really keeps nothing in the browser. */
function memoryStorage<T>() {
  const kept = new Map<string, T>();
  return {
    isEnabled: async () => true,
    get: async (key: string) => kept.get(key),
    getRaw: async (key: string) => (kept.has(key) ? JSON.stringify(kept.get(key)) : undefined),
    set: async (key: string, value: T) => void kept.set(key, value),
    remove: async (key: string) => void kept.delete(key),
    reset: async () => kept.clear(),
  };
}

/** Session replay writes two entries to localStorage (when it began, and Amplitude's settings; no visitor id). They
 * are removed as soon as it has started and whenever the page is hidden, so nothing is kept in the browser. The
 * price: with no saved settings to fall back on, a page load where Amplitude's settings take over 1.5 s has no replay. */
function sweep() {
  try {
    for (const key of Object.keys(window.localStorage)) {
      if (key.startsWith("AMP_SR_START_") || key.startsWith("AMP_remote_config")) window.localStorage.removeItem(key);
    }
  } catch {} // storage blocked: nothing was written
}

/** The replay takes its settings from the Amplitude dashboard. Only two kinds are let through: how much to record, and
 * masks. The rest is dropped, above all recording of network requests: the sign-in request holds the code. */
async function replaySettings({ url, method, headers, signal }: { url: string; method: string; headers: Record<string, string>; signal?: AbortSignal }) {
  const answer = await fetch(url, { method, headers, signal });
  if (!answer.ok) return answer;
  const { sr_sampling_config, sr_privacy_config } = (await answer.json())?.configs?.sessionReplay ?? {};
  return new Response(JSON.stringify({ configs: { sessionReplay: { sr_sampling_config, sr_privacy_config } } }));
}

/** Add session replay to a started client. Nobody waits for it: it is a much bigger download than the events, which
 * must go out however slow or blocked it is. */
async function startReplay(amplitude: Client, keepNothing: boolean) {
  const { sessionReplayPlugin } = await import("@amplitude/plugin-session-replay-browser");
  await amplitude.add(sessionReplayPlugin({ sampleRate: ANALYTICS.replayRate, privacyConfig: REPLAY_PRIVACY, storeType: "memory", handleFetchConfig: replaySettings })).promise;
  if (!keepNothing) return;
  sweep();
  // After the SDK's own listeners, so what they write on the way out goes too. Phones may skip pagehide.
  window.addEventListener("pagehide", sweep);
  document.addEventListener("visibilitychange", () => document.visibilityState === "hidden" && sweep());
}

/** Start Amplitude once per page load. Safe to call again; does nothing without a key or for an untracked viewer. */
export function startAnalytics(
  apiKey: string | undefined,
  who: ViewerKind,
  { serverZone = "US", raterId, trackOwner = false }: { serverZone?: "US" | "EU"; raterId?: string; trackOwner?: boolean } = {},
) {
  viewer = who;
  const tracked = ANALYTICS.viewers.includes(who) || (who === "owner" && trackOwner);
  if (client || !apiKey || typeof window === "undefined" || !tracked) return;
  const none = ANALYTICS.identityStorage === "none";
  client = import("@amplitude/analytics-browser/lite")
    .then(async (amplitude) => {
      amplitude.add({
        name: "transmute-viewer",
        type: "enrichment",
        execute: async (event) => ({ ...event, event_properties: { ...event.event_properties, viewer } }),
      });
      await amplitude.init(apiKey, who === "rater" && ANALYTICS.raterIds ? raterId : undefined, {
        serverZone,
        minIdLength: 1, // rater ids can be short ("r1"); Amplitude's default refuses ids under 5 characters
        identityStorage: ANALYTICS.identityStorage,
        // "none": our own random id, so a ?deviceId= in a link can't choose it, and unsent events wait in memory.
        ...(none ? { deviceId: crypto.randomUUID(), storageProvider: memoryStorage() } : {}),
        trackingOptions: { ipAddress: ANALYTICS.ipAddress },
        autocapture: false, // the SDK sends nothing by itself: every event is one of ours, below
        // For the events, the settings above are the whole truth: the Amplitude dashboard can't turn more capture on.
        remoteConfig: { fetchRemoteConfig: false },
        enableDiagnostics: false,
      }).promise;
      if (ANALYTICS.replayRate > 0) startReplay(amplitude, none).catch(() => {});
      return amplitude;
    })
    .catch(() => null); // blocked or offline: the app carries on without it
}

/** Send one event. A no-op when analytics is off. Never throws. */
export function track(event: string, properties?: Record<string, string | number | boolean | undefined>) {
  client?.then((amplitude) => amplitude?.track(event, properties)).catch(() => {});
}

let landed = false;

/** Where this visit came from, for the first page view only. Another site's host name, never its full address. */
function cameFrom(): Record<string, string | undefined> {
  if (landed || !ANALYTICS.attribution) return {};
  landed = true;
  let referrer: string | undefined;
  try {
    const host = document.referrer ? new URL(document.referrer).hostname : "";
    referrer = host && host !== window.location.hostname ? host : undefined;
  } catch {}
  const tag = (name: string) => new URLSearchParams(window.location.search).get(name)?.slice(0, 100) || undefined;
  return { referrer, utm_source: tag("utm_source"), utm_medium: tag("utm_medium"), utm_campaign: tag("utm_campaign") };
}

/** A page was opened or navigated to. The path only: no query string, no title. */
export function trackPageView(pathname: string) {
  if (client) track("Page Viewed", { path: pathname, ...cameFrom() });
}

/** A successful /api/brew call. Only fixed fields go out: never free text someone typed. A scout by playstyle
 * alone (typed text, no commander) and a call that built nothing (an invalid deck, an upgrade that was already
 * there) send no event. */
export function trackOp(op: string, args: Record<string, unknown>, result?: { built?: unknown; valid?: unknown }) {
  const event = OP_EVENTS[op];
  if (!event || (op !== "upgrade" && typeof args.commander !== "string")) return;
  if (result?.built === false || result?.valid === false) return;
  track(event, {
    commander: typeof args.commander === "string" ? args.commander : undefined,
    mode: typeof args.mode === "string" ? args.mode : undefined,
    showcase: window.location.pathname.startsWith("/showcase/"),
  });
}
