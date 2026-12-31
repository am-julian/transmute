"use client";

import { useEffect, useState } from "react";
import { cn } from "cn";
import { brew, btn } from "@/components/brew-ui";

/**
 * The wait, made part of the magic. A transmutation circle draws itself on midnight while the work goes on, and
 * the stages of that work light up one at a time. Stages advance on a schedule (the pipeline doesn't stream
 * progress), but a stage with no `ms` holds until the work is done: put it on the step that waits for Claude, so the
 * list never claims a later step while Claude is still writing. There is never a made-up percentage: the one number
 * that resolves is the real one, on the card that follows. `slow` is what to say if the wait runs long there.
 */
export type Stage = { label: string; ms?: number; slow?: string };

const WRITING_PLAN = "Still working. If this commander is new here, Claude is writing its game plan: a minute or two.";

export const STAGES = {
  reveal: (name: string, against?: string | null): Stage[] => [
    { label: `Reading ${short(name)}${against ? ` as ${against}` : ""}`, ms: 1400 },
    // A saved plan comes back in a second or two; a first look waits here while Claude writes one. The rest is quick.
    { label: "Working out the game plan", slow: WRITING_PLAN },
    { label: "Building the free deck from your binders" },
    { label: "Scoring it" },
  ],
  playstyle: (text: string): Stage[] => [
    { label: `Reading \u201c${text}\u201d`, ms: 900 },
    { label: "Checking every commander that fits", ms: 2200 },
    { label: "Weighing your binders against each", ms: 2400 },
    { label: "Ranking the best fifty" },
  ],
  build: (name: string, upgrade: boolean): Stage[] => [
    { label: `Gathering ${short(name)}\u2019s cards`, ms: 1400 },
    // Holds here: a commander without a saved plan gets one from Claude first.
    { label: "Fitting the cards to the plan", slow: WRITING_PLAN },
    { label: upgrade ? "Finding the buys worth making" : "Filling the staples" },
    { label: "Balancing the mana" },
    { label: "Scoring the hundred" },
  ],
  replan: (): Stage[] => [
    { label: "Reading the commander again", ms: 2000 },
    { label: "Writing a new game plan", slow: WRITING_PLAN },
    { label: "Rebuilding around it" },
    { label: "Scoring the hundred" },
  ],
};

function short(name: string) {
  return name.split(" // ")[0].split(",")[0];
}

/** Whose plan a wait may be for. If Claude writes one, its first draft shows while the rules check goes on. */
export type PlanFor = { commander: string; playstyle?: string | null };
type Draft = { phase: "checking" | "fixing" | "done"; problems: number; fantasy: string; steps: { label: string; kind: string; example: string | null }[]; age: number };

const FIRST_LOOK = 8000; // no draft is ready sooner, and a saved plan has come back by then
const LOOK_EVERY = 2000;

function usePlanDraft(plan?: PlanFor): Draft | null {
  const [draft, setDraft] = useState<Draft | null>(null);
  const { commander, playstyle } = plan ?? {};
  useEffect(() => {
    setDraft(null);
    if (!commander) return;
    let timer: ReturnType<typeof setTimeout>;
    let live = true;
    const t0 = performance.now();
    const look = async () => {
      const d = await brew<Partial<Draft>>("plan_draft", { commander, playstyle }).catch(() => null);
      if (!live) return;
      // One that began before this wait did is an earlier plan.
      const ours = !!d?.phase && d.age! <= (performance.now() - t0) / 1000;
      if (ours) setDraft(d as Draft);
      if (!ours || d!.phase !== "done") timer = setTimeout(look, LOOK_EVERY);
    };
    timer = setTimeout(look, FIRST_LOOK);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [commander, playstyle]);
  return draft;
}

/** Claude's plan so far, to read while it's checked. */
function DraftPlan({ draft }: { draft: Draft }) {
  const { phase, problems, fantasy, steps } = draft;
  return (
    <div className="text-left">
      <p className="tm-eyebrow">{phase === "done" ? "The game plan" : "First draft of the plan"}</p>
      <p className="mt-1 font-semibold">{fantasy}</p>
      <ol className="mt-3 space-y-1.5 text-sm">
        {steps.map((s, n) => (
          <li key={s.label} className="flex gap-2">
            <span className="tm-mono text-ink-muted">{n + 1}</span>
            <span>
              {s.label}
              {s.example && <span className="text-ink-muted"> · {s.example}</span>}
            </span>
          </li>
        ))}
      </ol>
      {phase !== "done" && (
        <p className="mt-3 text-sm text-ink-muted">
          {phase === "checking"
            ? "Checking it against the rules. Steps may still change."
            : `Fixing ${problems === 1 ? "a problem" : `${problems} problems`} the rules check found. Steps may still change.`}
        </p>
      )}
    </div>
  );
}

function useStage(stages: Stage[], planDone = false) {
  const [i, setI] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const key = stages.map((s) => s.label).join("|");
  useEffect(() => {
    setI(0);
    setElapsed(0);
    const t0 = performance.now();
    const tick = setInterval(() => setElapsed(Math.floor((performance.now() - t0) / 1000)), 1000);
    const timers: ReturnType<typeof setTimeout>[] = [];
    let at = 0;
    for (let n = 0; n < stages.length - 1; n++) {
      const ms = stages[n].ms;
      if (ms == null) break; // holds here until the work is done
      at += ms;
      timers.push(setTimeout(() => setI(n + 1), at));
    }
    return () => {
      clearInterval(tick);
      timers.forEach(clearTimeout);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  // The plan is written: what holds for it can move on.
  return { i: planDone && stages[i]?.ms == null ? Math.min(i + 1, stages.length - 1) : i, elapsed };
}

/** What to say once a wait runs long: what this stage is waiting for, if it knows. */
function patience(elapsed: number, stage?: Stage) {
  if (elapsed < 15) return null;
  return stage?.slow ?? (elapsed >= 30 ? "Still working." : null);
}

/** The transmutation circle. Pure geometry (no mana symbols, no card frames): rings, a triangle pair, a moving spark. */
export function Sigil({ size = 160, className }: { size?: number; className?: string }) {
  return (
    <svg viewBox="0 0 200 200" width={size} height={size} className={cn("tm-sigil", className)} aria-hidden>
      <defs>
        <radialGradient id="tm-sigil-core" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="var(--violet-arcane)" stopOpacity="0.55" />
          <stop offset="100%" stopColor="var(--violet-arcane)" stopOpacity="0" />
        </radialGradient>
      </defs>
      <circle className="tm-sigil-core" cx="100" cy="100" r="46" fill="url(#tm-sigil-core)" />
      <g className="tm-sigil-outer">
        <circle cx="100" cy="100" r="92" className="tm-sigil-line tm-sigil-faint" strokeDasharray="2 7" />
        <circle cx="100" cy="100" r="84" className="tm-sigil-line tm-sigil-draw" pathLength={1} />
        <circle cx="100" cy="8" r="3.5" className="tm-sigil-spark" />
      </g>
      <g className="tm-sigil-inner">
        <polygon points="100,30 160.6,135 39.4,135" className="tm-sigil-line tm-sigil-draw tm-sigil-d1" pathLength={1} />
        <polygon points="100,170 39.4,65 160.6,65" className="tm-sigil-line tm-sigil-draw tm-sigil-d2" pathLength={1} />
        <circle cx="100" cy="100" r="35" className="tm-sigil-line tm-sigil-draw tm-sigil-d3" pathLength={1} />
      </g>
      <circle cx="100" cy="100" r="5" className="tm-sigil-heart" />
    </svg>
  );
}

/** The big wait: a midnight card where the reveal card is about to be. Wide enough, the circle stands beside the stages. */
export function Transmuting({
  title,
  stages,
  plan,
  className,
  onCancel,
}: {
  title: string;
  stages: Stage[];
  plan?: PlanFor;
  className?: string;
  onCancel?: () => void;
}) {
  const draft = usePlanDraft(plan);
  const { i, elapsed } = useStage(stages, draft?.phase === "done");
  const note = draft ? null : patience(elapsed, stages[i]);
  return (
    <div className={cn("@container w-full max-w-[640px]", className)}>
      <article
        data-theme="midnight"
        className="tm-transmuting p-5! @md:p-8! @xl:grid @xl:grid-cols-[200px_minmax(0,1fr)] @xl:gap-x-10"
        role="status"
        aria-live="polite"
      >
        <header className="@xl:col-start-2 @xl:self-end">
          <p className="tm-eyebrow">Transmuting</p>
          <h3 className="tm-commander">{title}</h3>
        </header>
        <div className={cn("flex justify-center @xl:col-start-1 @xl:row-span-2 @xl:row-start-1 @xl:my-0 @xl:items-center", draft ? "my-4" : "my-5")}>
          <Sigil size={draft ? 72 : 160} className="@xl:size-[200px]" />
        </div>
        <div className="min-w-0 @xl:col-start-2 @xl:mt-6">
          {draft && (
            <div className="mb-6">
              <DraftPlan draft={draft} />
            </div>
          )}
          <ol className="tm-stages" aria-label="Progress">
            {stages.map((s, n) => (
              <li key={s.label} data-state={n < i ? "done" : n === i ? "now" : "next"}>
                <span className="tm-stage-dot" aria-hidden />
                <span>{s.label}</span>
                {n === i && <span className="sr-only"> (in progress)</span>}
              </li>
            ))}
          </ol>
          <div className="mt-4 flex items-center justify-between gap-4 text-sm text-ink-muted">
            <span className="min-h-5">{note}</span>
            {elapsed >= 5 && <span className="tm-mono shrink-0 text-xs">{elapsed}s</span>}
          </div>
          {onCancel && (
            <button type="button" onClick={onCancel} className={cn(btn("muted", "sm"), "mt-4")}>
              Cancel
            </button>
          )}
        </div>
      </article>
    </div>
  );
}

/** The wait for work on a page that stays readable (an upgrade, a new plan): one line where the button was pressed, and
 * under it Claude's plan so far, if there is one to read. */
export function TransmutingRow({ stages, plan, className }: { stages: Stage[]; plan?: PlanFor; className?: string }) {
  const draft = usePlanDraft(plan);
  const { i, elapsed } = useStage(stages, draft?.phase === "done");
  const note = draft ? null : patience(elapsed, stages[i]);
  return (
    <div className={cn("w-full space-y-3 text-sm", className)}>
      <p className="flex items-center gap-3">
        <Sigil size={28} className="shrink-0" />
        <span className="min-w-0">
          <span role="status" className="font-semibold">
            {stages[i]?.label}
          </span>{" "}
          <span className="text-ink-muted">
            {note ?? `Step ${i + 1} of ${stages.length}`}
            {elapsed >= 5 && <span className="tm-mono whitespace-nowrap"> · {elapsed}s</span>}
          </span>
        </span>
      </p>
      {draft && (
        <div className="max-w-xl rounded-md border border-hairline p-4">
          <DraftPlan draft={draft} />
        </div>
      )}
    </div>
  );
}

/** Inline, for a line of text ("Opening the deck"): a tiny circle and the words. */
export function Working({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <span role="status" className={cn("inline-flex items-center gap-2 text-ink-muted", className)}>
      <Sigil size={18} className="tm-sigil-mini shrink-0" />
      {children}
    </span>
  );
}
