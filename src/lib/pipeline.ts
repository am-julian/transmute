import { spawn } from "child_process";
import fs from "fs";
import path from "path";

const ROOT = process.cwd();
const PYTHON = process.env.PYTHON ?? "python3";

/** A pipeline error the player can act on: its message, and things to try instead (playstyle names). */
export class PipelineError extends Error {
  suggestions: string[];
  constructor(message: string, suggestions?: unknown) {
    super(message);
    this.suggestions = Array.isArray(suggestions) ? suggestions.map(String) : [];
  }
}

/**
 * How many pipeline processes run at once (each takes about 170-245 MB; the Fly VM has 1.5 GB at most and the Next
 * server needs room too). Builds and anything that calls Claude share PIPELINE_CONCURRENCY slots (default 3); quick
 * reads (FAST_OPS) have their own PIPELINE_FAST_CONCURRENCY (default 1), so a page load doesn't wait behind a build.
 * Extra requests wait their turn instead of failing, and a waiting request whose client went away is dropped.
 * Guests of the public demo have their own PIPELINE_GUEST_CONCURRENCY slots (default 1), and one more for quick reads, so a crowd
 * can't hold up the owner; past GUEST_QUEUE waiting requests a guest is told the demo is busy.
 */
const FAST_OPS = new Set([
  "names", "search_commanders", "decks", "deck", "prefs", "eval_state", "eval_submit", "eval_start", "eval_stop",
  "card_feedback", "plan_draft", "rename_deck", "delete_deck", "demo_commanders", "rate_public",
]);

/** The pipeline's "our side" answer: an exception it didn't expect (pipeline/api.py), not the player's to fix. */
const CRASH = "Something went wrong on our side.";
export const isCrash = (error: unknown) => error instanceof PipelineError && error.message.startsWith(CRASH);

/** The pipeline ran past its time limit and was stopped. */
export class TimeoutError extends Error {}

/** Every slot is taken and the line is full: the caller should say "busy" (503), not wait. */
export class BusyError extends Error {}

class Slots {
  private running = 0;
  private waiting: (() => void)[] = [];
  private readonly max: number;
  private readonly maxWaiting: number;
  // Written out, not as constructor(private max): Node can then run this file in the checks by only dropping the types.
  constructor(max: number, maxWaiting = Infinity) {
    this.max = max;
    this.maxWaiting = maxWaiting;
  }

  acquire(signal?: AbortSignal): Promise<void> {
    if (signal?.aborted) return Promise.reject(new Error("The request was cancelled."));
    if (this.running >= this.max && this.waiting.length >= this.maxWaiting) {
      return Promise.reject(new BusyError("Traffic is unexpectedly high right now. Please try again in a minute."));
    }
    if (this.running < this.max) {
      this.running++;
      return Promise.resolve();
    }
    return new Promise((resolve, reject) => {
      const go = () => {
        signal?.removeEventListener("abort", drop);
        resolve(); // the slot passes straight to this request in release()
      };
      const drop = () => {
        this.waiting = this.waiting.filter((w) => w !== go);
        reject(new Error("The request was cancelled."));
      };
      signal?.addEventListener("abort", drop, { once: true });
      this.waiting.push(go);
    });
  }

  release() {
    const next = this.waiting.shift();
    if (next) next();
    else this.running--;
  }
}

const limit = (name: string, fallback: number) => Math.max(1, Number.parseInt(process.env[name] ?? "", 10) || fallback);
const SLOW = new Slots(limit("PIPELINE_CONCURRENCY", 3));
const FAST = new Slots(limit("PIPELINE_FAST_CONCURRENCY", 1));
const GUEST = new Slots(limit("PIPELINE_GUEST_CONCURRENCY", 1), limit("GUEST_QUEUE", 8));
const GUEST_FAST = new Slots(1, 4 * limit("GUEST_QUEUE", 8)); // a guest's page loads don't wait behind a guest's build

/** How long a request that may have Claude write a game plan can run before its process is stopped: up to four
 * Claude calls in a row (pipeline/plan.py). A cut-off draft is picked up where it stopped on the next try.
 * PIPELINE_TIMEOUT_SECONDS, default 600. Every other request keeps the short limit, so a stuck one frees its slot. */
export const PLAN_TIMEOUT_MS = 1000 * limit("PIPELINE_TIMEOUT_SECONDS", 600);
/** The ops that can draft a plan. */
export const PLAN_OPS = new Set(["brew", "upgrade", "finish", "scout", "replan", "import_deck"]);

/** Run pipeline/api.py with a JSON request on stdin and return its JSON reply (queued while all its slots are busy).
 * signal: the incoming request's, so a request dropped while it waits never starts a process.
 * guest: a public-demo guest's request (its own slots). */
export async function runPipeline<T = unknown>(
  request: Record<string, unknown>,
  timeoutMs = 280_000,
  env: Record<string, string> = {},
  signal?: AbortSignal,
  guest = false,
): Promise<T> {
  const slots = guest ? (FAST_OPS.has(String(request.op)) ? GUEST_FAST : GUEST) : FAST_OPS.has(String(request.op)) ? FAST : SLOW;
  await slots.acquire(signal);
  try {
    return await spawnPipeline<T>(request, timeoutMs, env);
  } finally {
    slots.release();
  }
}

function spawnPipeline<T>(request: Record<string, unknown>, timeoutMs: number, env: Record<string, string>): Promise<T> {
  return new Promise((resolve, reject) => {
    const child = spawn(PYTHON, [path.join(ROOT, "pipeline", "api.py")], { cwd: ROOT, env: { ...process.env, TRANSMUTE_SITE: "1", ...env } });
    let out = "";
    let err = "";
    const timer = setTimeout(() => {
      child.kill("SIGKILL");
      reject(new TimeoutError("The pipeline took too long."));
    }, timeoutMs);
    child.stdout.on("data", (chunk) => (out += chunk));
    child.stderr.on("data", (chunk) => (err += chunk));
    child.on("error", (e) => {
      clearTimeout(timer);
      reject(e);
    });
    child.on("close", () => {
      clearTimeout(timer);
      try {
        const body = JSON.parse(out);
        if (body && typeof body === "object" && "error" in body) reject(new PipelineError(String(body.error), body.suggestions));
        else resolve(body as T);
      } catch {
        reject(new Error(err.trim().split("\n").slice(-1)[0] || "The pipeline returned nothing."));
      }
    });
    child.stdin.end(JSON.stringify(request));
  });
}

export function dataPath(...parts: string[]) {
  return path.join(ROOT, "data", ...parts);
}

export function readJson<T>(...parts: string[]): T | null {
  const file = dataPath(...parts);
  return fs.existsSync(file) ? (JSON.parse(fs.readFileSync(file, "utf8")) as T) : null;
}
