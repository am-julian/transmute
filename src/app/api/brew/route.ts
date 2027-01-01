import { NextResponse } from "next/server";
import { GUEST_BUILD_OPS, GUEST_HEAVY_OPS, mayCall, OWNER_ID, pinnedBudget, RATER_BUILD_OPS, RATER_HEAVY_OPS, viewerFrom } from "@/lib/access";
import { ANALYTICS, type ViewerKind } from "@/lib/analytics";
import { type Ended, resultCommander, sendServerEvent, visitorIp } from "@/lib/analytics-server";
import { collectionEnv, collectionFrom, DEFAULT_COLLECTION } from "@/lib/collections";
import { BusyError, isCrash, PipelineError, PLAN_OPS, TimeoutError, PLAN_TIMEOUT_MS, runPipeline } from "@/lib/pipeline";
import { guestLimit, publicRatingFailed, publicRatingLimit, raterLimit, raterPlansPerDay } from "@/lib/ratelimit";

export const dynamic = "force-dynamic";
export const maxDuration = 660;

const OPS = new Set(["archetypes", "core", "commanders", "finish", "home", "idle", "names", "decks", "deck", "prefs", "shells", "brew", "search_commanders", "delete_deck", "replace_card", "card_note", "unban_card", "card_feedback", "replan", "plan_draft", "scout", "rate", "add_options", "potential_adds", "add_card", "undo_add", "card_search", "eval_state", "eval_start", "eval_stop", "eval_submit", "import_deck", "optimize", "optimize_apply", "rename_deck", "upgrade", "demo_commanders", "rate_public"]);

/** Not a guest's business: which binder the owner keeps a card in, and the notes left on a deck (a plan's lessons
 * are the player's words from eval rounds). A guest's copy of a deck or card list carries neither. */
const OWNERS_ONLY = new Set(["binders", "lessons"]);
function forGuest(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(forGuest);
  if (!value || typeof value !== "object") return value;
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(value)) out[k] = OWNERS_ONLY.has(k) ? [] : forGuest(v);
  return out;
}

export async function POST(request: Request) {
  const body = (await request.json().catch(() => null)) as Record<string, unknown> | null;
  if (!body || typeof body.op !== "string" || !OPS.has(body.op)) {
    return NextResponse.json({ error: "Unknown request." }, { status: 400 });
  }
  const viewer = viewerFrom(request);
  const guest = viewer.kind === "guest";
  // The showcase: the owner's sim-checked decks, read-only, for a guest (who otherwise only sees the sample collection).
  const showcase = guest && body.showcase === true;
  delete body.showcase;
  if (!mayCall(viewer, body.op, showcase)) {
    const error = guest ? "That isn't part of the public demo." : "Disabled in this round of testing.";
    return NextResponse.json({ error }, { status: 403 });
  }
  // Amplitude (src/lib/analytics-server.ts): how this readout, build or upgrade ended. Sent without waiting, only
  // with a key set and only for the viewers ANALYTICS tracks. It takes the request's mode, the visitor's
  // address and the commander's name from the pipeline's reply.
  const started = Date.now();
  const op = body.op;
  const mode = body.mode;
  const ended = (outcome: Ended["outcome"], more: Pick<Ended, "reason" | "valid" | "commander"> = {}) => {
    // The owner is left out unless AMPLITUDE_TRACK_OWNER=1, as in the browser (src/app/layout.tsx).
    const tracked = ANALYTICS.viewers.includes(viewer.kind as ViewerKind) || (viewer.kind === "owner" && process.env.AMPLITUDE_TRACK_OWNER === "1");
    if (!tracked) return;
    const raterId = viewer.kind === "rater" && ANALYTICS.raterIds ? viewer.id : undefined;
    const ip = ANALYTICS.ipAddress ? visitorIp(request) : undefined;
    sendServerEvent({ op, viewer: viewer.kind, raterId, ip, outcome, mode, ms: Date.now() - started, ...more });
  };
  if (viewer.kind === "rater" || guest) {
    // Read-only versions of the ops that can write or call Claude.
    delete body.rebuild; // archetypes
    delete body.set; // prefs
    delete body.vote; // prefs: votes are the owner's (data/prefs.json)
  }
  if (guest) body.draft = false; // scout: saved plans only, never a new Claude plan
  let env: Record<string, string> = collectionEnv(collectionFrom(request));
  // Guests and raters have two budgets, and the reveal card must show the deck they'd get: the same pin as their builds.
  if ((viewer.kind === "rater" || guest) && op === "scout") body.budget = pinnedBudget(body.budget);
  if (viewer.kind === "rater") {
    const limited = raterLimit(viewer.id, RATER_HEAVY_OPS.has(body.op));
    if (limited) {
      ended("rate_limited");
      return NextResponse.json({ error: limited.error }, { status: 429, headers: { "Retry-After": String(limited.retryAfter) } });
    }
    // A rater's build: the pipeline picks where it's saved (their own slot, never over someone else's deck) and
    // marks it theirs; one upgrade budget. Claude may write the plan for a new commander, up to a daily cap.
    if (RATER_BUILD_OPS.has(body.op)) {
      delete body.new;
      delete body.save;
      if (body.op === "brew") delete body.slug;
      body.budget = body.op === "upgrade" || body.mode === "finish" ? 100 : undefined;
    }
    env = { ...env, TRANSMUTE_PLAN_WHO: viewer.id, TRANSMUTE_PLAN_CAP: String(raterPlansPerDay()) };
  }
  if (guest) {
    const limited = guestLimit(request, GUEST_HEAVY_OPS.has(body.op));
    if (limited) {
      ended("rate_limited");
      return NextResponse.json({ error: limited.error }, { status: 429, headers: { "Retry-After": String(limited.retryAfter) } });
    }
    if (body.op === "rate_public") {
      const { slug, score } = body;
      if (typeof slug !== "string" || !/^[a-z0-9-]{1,200}$/.test(slug) || !Number.isInteger(score) || Number(score) < 1 || Number(score) > 5) {
        return NextResponse.json({ error: "Ratings run from 1 to 5." }, { status: 400 });
      }
      const full = publicRatingLimit(request, showcase ? "showcase" : "demo", slug);
      if (full) return NextResponse.json({ error: full.error }, { status: 429, headers: { "Retry-After": String(full.retryAfter) } });
    }
    // A guest's build is the stock one: the commander's own slug, saved, at the one upgrade budget. So the sample
    // collection holds at most a free build and an upgrade per commander and playstyle, however many people ask.
    if (GUEST_BUILD_OPS.has(body.op)) {
      delete body.new;
      delete body.save;
      if (body.op === "brew") delete body.slug;
      body.budget = body.op === "upgrade" || body.mode === "finish" ? 100 : undefined;
    }
    // TRANSMUTE_NO_CLAUDE: the pipeline refuses to call Claude, and builds only commanders with a stored plan.
    env = { ...(showcase ? collectionEnv(DEFAULT_COLLECTION) : env), TRANSMUTE_NO_CLAUDE: "1" };
  }
  // Who the ratings belong to comes from the sign-in, never from the page.
  body.rater = viewer.kind === "rater" ? viewer.id : guest ? "guest" : OWNER_ID;
  try {
    const result = await runPipeline(body, !guest && PLAN_OPS.has(body.op) ? PLAN_TIMEOUT_MS : undefined, env, request.signal, guest);
    const got = result as { valid?: unknown; built?: unknown } | null;
    // An upgrade that already existed at that budget is handed back, not built again ("built": false).
    ended(op === "scout" ? "shown" : got?.built === false ? "opened" : "built", { valid: got?.valid, commander: resultCommander(op, result) });
    return NextResponse.json(guest ? forGuest(result) : result);
  } catch (error) {
    if (body.op === "rate_public") publicRatingFailed(request, showcase ? "showcase" : "demo", String(body.slug));
    if (error instanceof BusyError) {
      ended("busy");
      return NextResponse.json({ error: error.message }, { status: 503, headers: { "Retry-After": "60" } });
    }
    // By what went wrong first: a build that timed out after the visitor left still timed out.
    if (error instanceof TimeoutError) ended("failed", { reason: "too_long" });
    else if (error instanceof PipelineError) ended("failed", { reason: isCrash(error) ? "error" : "refused" });
    else if (request.signal.aborted) ended("cancelled");
    else ended("failed", { reason: "error" });
    const suggestions = error instanceof PipelineError ? error.suggestions : [];
    return NextResponse.json({ error: error instanceof Error ? error.message : "Pipeline failed.", suggestions }, { status: 500 });
  }
}
