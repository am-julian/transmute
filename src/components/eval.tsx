"use client";

import { Working } from "@/components/transmuting";
import Link from "next/link";
import { useEffect, useState } from "react";
import { cn } from "cn";
import { brew, btn, Eyebrow, Num, Thumb } from "@/components/brew-ui";

/** One rater's eval of one deck (pipeline/evals.py). */
export type EvalRating = {
  scores: Record<string, number>;
  note: string | null;
  ts: number;
  kind: Kind;
  overall: number | null;
  /** The average of the criteria the deck score is fitted against (fun left out). */
  calib: number | null;
};
/** playgroup: round 6 on, one upgraded deck per commander, five questions, overall rated on its own. */
type Kind = "free" | "upgrade" | "playgroup";
export type EvalRow = {
  slug: string;
  kind: Kind;
  commander: string;
  image: string | null;
  playstyle_label: string | null;
  mine: EvalRating | null;
  /** Only present once you've rated this deck: the sealed raters, the score, and the free deck's score. */
  others?: Partial<Record<"claude" | "agent", EvalRating>>;
  score?: number | null;
  free_score?: number | null;
};
export type EvalState = {
  active: boolean;
  criteria: Record<Kind, { key: string; label: string }[]>;
  decks: EvalRow[];
  sealed: Record<string, number>;
  /** Who these ratings belong to; owner is false for playgroup raters. */
  rater?: string;
  owner?: boolean;
};

const HINT: Record<string, string> = {
  plan: "Judge the plan itself: would this commander really want to do this? (e.g. does Irulan care about untapping?)",
  cards: "Do the cards in each step actually do that step?",
  function: "Goldfish it 3 times. Mulligan the same way each time; note the turn the commander lands, the turn the engine is online, and any dead or color-screwed turns.",
  fun: "How exciting is it to play? Kept apart from the others when fitting the score.",
  better: "Rate the change, not the deck: does it run better than the free build?",
  worth: "Did the money go where it matters most?",
  buy: "Taken together, would you actually buy these cards?",
  upgrades: "Look at the cards to buy and what each replaces: are these the right places to spend about $100?",
  overall: "Your own overall call on the deck, not an average of the others.",
};
// Round 6 (playgroup): the same keys can mean slightly different things, so these hints win.
const PLAYGROUP_HINT: Record<string, string> = {
  plan: "Is this what the commander really wants to do?",
  cards: "Do the cards in each step of the plan actually do that step?",
  function: "Does it hang together: curve, colors, enough ramp and draw? Goldfish a few hands if you can.",
};

const fmt = (n: number | null | undefined) => (n == null ? "—" : n.toFixed(n % 1 ? 1 : 0));

/** 0.5 to 5 in half stars: the left half of a star is the half. */
export function HalfStars({ value, onChange, label }: { value: number | null; onChange: (v: number) => void; label: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const shown = hover ?? value ?? 0;
  return (
    <span className="inline-flex items-center" role="radiogroup" aria-label={label} onMouseLeave={() => setHover(null)}>
      {[1, 2, 3, 4, 5].map((n) => (
        <span key={n} className="relative inline-block h-7 w-7 select-none">
          <span className="absolute inset-0 text-[26px] leading-7 text-border-strong">★</span>
          <span
            className={cn("absolute inset-0 overflow-hidden text-[26px] leading-7", hover != null ? "text-violet-arcane" : "text-action")}
            style={{ width: shown >= n ? "100%" : shown >= n - 0.5 ? "50%" : "0%" }}
          >
            ★
          </span>
          {[n - 0.5, n].map((v, i) => (
            <button
              key={v}
              type="button"
              role="radio"
              aria-checked={value === v}
              aria-label={`${label}: ${v}`}
              onMouseEnter={() => setHover(v)}
              onFocus={() => setHover(v)}
              onBlur={() => setHover(null)}
              onClick={() => onChange(v)}
              className={cn("absolute top-0 h-full w-1/2", i === 0 ? "left-0" : "right-0")}
            />
          ))}
        </span>
      ))}
      <span className="tm-mono ml-2 w-6 text-sm text-ink-muted">{value != null ? fmt(value) : ""}</span>
    </span>
  );
}

/** On a deck page in eval mode: rate it, then see the sealed ratings and the score. */
export function EvalPanel({
  row,
  state,
  onSubmit,
}: {
  row: EvalRow;
  state: EvalState;
  onSubmit: (scores: Record<string, number>, note: string) => Promise<void>;
}) {
  const criteria = state.criteria[row.kind];
  const [scores, setScores] = useState<Record<string, number>>(row.mine?.scores ?? {});
  const [note, setNote] = useState(row.mine?.note ?? "");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [editing, setEditing] = useState(!row.mine);
  const complete = criteria.every((c) => scores[c.key] != null);
  const avg = complete ? criteria.reduce((s, c) => s + scores[c.key], 0) / criteria.length : null;
  const ownOverall = row.kind === "playgroup"; // overall is one of the questions, not the average
  const pos = state.decks.findIndex((d) => d.slug === row.slug);
  const next = state.decks.slice(pos + 1).find((d) => !d.mine) ?? state.decks.find((d) => !d.mine && d.slug !== row.slug);

  return (
    <section id="rate" className="scroll-mt-24 rounded-lg border border-action/40 bg-violet-tint/40 p-5">
      <Eyebrow>
        Eval · {row.kind === "free" ? "free deck" : row.kind === "upgrade" ? "upgrade" : "deck"} {pos + 1} of {state.decks.length}
      </Eyebrow>
      {editing ? (
        <form
          className="mt-3 space-y-3"
          onSubmit={async (e) => {
            e.preventDefault();
            if (!complete) return setErr("Rate every criterion first.");
            setSaving(true);
            setErr(null);
            try {
              await onSubmit(scores, note);
              setEditing(false);
            } catch (x) {
              setErr(x instanceof Error ? x.message : "Couldn't save.");
            } finally {
              setSaving(false);
            }
          }}
        >
          {criteria.map((c, i) => (
            <div key={c.key} className="grid gap-x-6 gap-y-1 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center">
              <div>
                <div className="text-sm font-semibold">
                  {i + 1}. {c.label}
                </div>
                <div className="text-xs text-ink-muted">{(row.kind === "playgroup" && PLAYGROUP_HINT[c.key]) || HINT[c.key]}</div>
              </div>
              <HalfStars label={c.label} value={scores[c.key] ?? null} onChange={(v) => setScores((s) => ({ ...s, [c.key]: v }))} />
            </div>
          ))}
          {!ownOverall && <div className="flex items-baseline justify-between border-t border-hairline pt-2 text-sm">
            <span className="font-semibold">
              {criteria.length + 1}. Overall <span className="font-normal text-ink-muted">(the average of the {criteria.length})</span>
            </span>
            <span className="tm-mono">{avg != null ? avg.toFixed(2) : "—"}</span>
          </div>}
          <textarea
            value={note}
            onChange={(e) => setNote(e.target.value)}
            rows={4}
            placeholder={ownOverall ? "Comments: what works, cards that don't do their job, upgrades you'd make instead, how it would do at our table." : "Your thoughts: the plan, weak cards, how goldfishing went, what was fun."}
            className="w-full rounded-md border border-border-strong bg-surface p-3 text-sm focus:border-action"
          />
          {err && <p className="text-sm text-destructive">{err}</p>}
          <div className="flex gap-2">
            <button type="submit" disabled={saving} className={btn("primary", "sm")}>
              {saving ? "Saving…" : "Submit"}
            </button>
            {row.mine && (
              <button type="button" onClick={() => setEditing(false)} className={btn("quiet", "sm")}>
                Cancel
              </button>
            )}
          </div>
        </form>
      ) : (
        <div className="mt-3">
          <Compare row={row} criteria={criteria} />
          <div className="mt-3 flex flex-wrap gap-2">
            <button type="button" onClick={() => setEditing(true)} className={btn("quiet", "sm")}>
              Edit my ratings
            </button>
            {next ? (
              <Link href={`/decks/${next.slug}`} className={btn("primary", "sm")}>
                Next: {next.commander.split(",")[0]}
                {next.kind === "upgrade" ? " (upgrade)" : ""} →
              </Link>
            ) : (
              <Link href="/eval" className={btn("primary", "sm")}>
                All done: see the results →
              </Link>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

const RATER = { mine: "You", claude: "Claude (knew the scores)", agent: "Blind agent" } as const;

/** Your ratings next to the sealed ones and the deck score, per criterion. */
function Compare({ row, criteria }: { row: EvalRow; criteria: { key: string; label: string }[] }) {
  const own = row.kind === "playgroup";
  const raters = ([
    ["mine", row.mine],
    ["claude", row.others?.claude],
    ["agent", row.others?.agent],
  ] as const).filter(([k, r]) => k === "mine" || r || !own);
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs text-ink-muted">
            <th className="py-1 pr-4 font-normal"></th>
            {criteria.map((c) => (
              <th key={c.key} className="py-1 pr-4 font-normal capitalize">
                {c.key}
              </th>
            ))}
            {!own && <th className="py-1 pr-4 font-normal">Overall</th>}
            {row.kind === "free" && <th className="py-1 pr-4 font-normal">Without fun</th>}
          </tr>
        </thead>
        <tbody>
          {raters.map(([k, r]) => (
            <tr key={k} className="border-t border-hairline align-top">
              <td className="py-1.5 pr-4 font-semibold whitespace-nowrap">{RATER[k]}</td>
              {r ? (
                <>
                  {criteria.map((c) => (
                    <td key={c.key} className="tm-mono py-1.5 pr-4">
                      {fmt(r.scores[c.key])}
                    </td>
                  ))}
                  {!own && <td className="tm-mono py-1.5 pr-4">{r.overall?.toFixed(2)}</td>}
                  {row.kind === "free" && <td className="tm-mono py-1.5 pr-4">{r.calib?.toFixed(2)}</td>}
                </>
              ) : (
                <td colSpan={criteria.length + (own ? 1 : 2)} className="py-1.5 text-ink-muted">
                  Not rated yet
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {raters.map(([k, r]) =>
        k !== "mine" && r?.note ? (
          <details key={k} className="mt-2 text-sm">
            <summary className="cursor-pointer font-semibold">{RATER[k]}&rsquo;s notes</summary>
            <p className="mt-1 whitespace-pre-wrap text-ink-muted">{r.note}</p>
          </details>
        ) : null,
      )}
    </div>
  );
}

/** /eval: the decks in their shuffled order, progress, and the comparison once rated. whose: the owner's name for raters, "Robin’s". */
export function EvalPage({ whose }: { whose: string }) {
  const [st, setSt] = useState<EvalState | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    brew<EvalState>("eval_state").then(setSt).catch(() => setSt(null));
  }, []);
  if (!st) return <Working>Loading the round</Working>;
  const toggle = async () => {
    setBusy(true);
    try {
      setSt(await brew<EvalState>(st.active ? "eval_stop" : "eval_start"));
    } finally {
      setBusy(false);
    }
  };
  const done = st.decks.filter((d) => d.mine).length;
  const groups = (["playgroup", "free", "upgrade"] as const).map((k) => ({ k, rows: st.decks.filter((d) => d.kind === k) }));
  const next = st.decks.find((d) => !d.mine);
  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <Eyebrow>Eval</Eyebrow>
          {st.owner !== false ? (
            <>
              <h1 className="tm-h1">Rating round</h1>
              <p className="mt-2 max-w-2xl text-ink-muted">
                {st.active
                  ? "Eval mode is on: these decks are frozen and their scores hidden while your playgroup rates them."
                  : "Turn eval mode on to freeze these decks and hide their scores while your playgroup rates them blind."}
              </p>
            </>
          ) : (
            <>
              <h1 className="tm-h1">Help us improve Transmute</h1>
              <p className="mt-2 max-w-2xl text-ink-muted">
                Transmute builds Commander decks from a collection, around how each commander wins. Below are a few it
                built (from {whose} collection, or yours if you shared it). Please review each deck&rsquo;s game plan and
                card list, and give us your thoughts.
              </p>
            </>
          )}
        </div>
        <div className="flex items-center gap-2">
          {st.active && next && (
            <Link href={`/decks/${next.slug}`} className={btn("primary")}>
              {done ? "Continue" : "Start"}: {next.commander.split(",")[0]} →
            </Link>
          )}
          {st.owner !== false && !st.active && (
            <button type="button" disabled={busy} onClick={toggle} className={btn("quiet")}>
              Turn eval mode on
            </button>
          )}
        </div>
      </div>
      <p className="text-sm text-ink-muted">
        <Num>{done}</Num> of <Num>{st.decks.length}</Num> rated
        {!st.active && st.owner === false && " · no rating round is open right now"}
      </p>
      {groups.map(({ k, rows }) =>
        rows.length ? (
          <section key={k}>
            <h2 className="tm-h3">{k === "free" ? "Free decks" : k === "upgrade" ? "Upgrades" : "Decks"}</h2>
            <div className="mt-3 overflow-hidden rounded-md border border-hairline">
              {rows.map((r, i) => (
                <Link
                  key={r.slug}
                  href={`/decks/${r.slug}`}
                  className="grid grid-cols-[24px_30px_minmax(0,1fr)_auto] items-center gap-4 border-b border-hairline bg-surface px-4 py-2.5 last:border-b-0 hover:bg-surface-alt"
                >
                  <span className="tm-mono text-sm text-ink-muted">{i + 1}</span>
                  <Thumb card={{ name: r.commander, image: r.image }} className="w-[30px]" />
                  <span className="min-w-0 truncate font-semibold">
                    {r.commander}
                    {r.playstyle_label && <span className="font-normal text-ink-muted"> · {r.playstyle_label}</span>}
                  </span>
                  <span className="tm-mono text-sm">
                    {r.mine && r.kind === "playgroup" ? (
                      <>
                        you {r.mine.overall?.toFixed(1)}
                      </>
                    ) : r.mine ? (
                      <>
                        you {r.mine.overall?.toFixed(2)} · Claude {r.others?.claude?.overall?.toFixed(2) ?? "—"} · blind{" "}
                        {r.others?.agent?.overall?.toFixed(2) ?? "—"}
                      </>
                    ) : (
                      <span className="text-ink-muted">to rate</span>
                    )}
                  </span>
                </Link>
              ))}
            </div>
          </section>
        ) : null,
      )}
      {/* Ending a round is rare and shows everyone the scores: it stays away from Start. */}
      {st.owner !== false && st.active && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-hairline pt-6">
          <button type="button" disabled={busy} onClick={toggle} className={btn("quiet")}>
            Turn eval mode off
          </button>
          <p className="text-sm text-ink-muted">Ends the round: scores show again and these decks can change.</p>
        </div>
      )}
    </div>
  );
}
