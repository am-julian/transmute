"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Bar, brew, Eyebrow, money, Pips, ROLE_LABEL, Thumb, type PCard } from "@/components/brew-ui";

type Shell = {
  commander: PCard;
  theme: string | null;
  theme_label: string | null;
  completeness: number;
  owned: number;
  slots: number;
  plan_owned: number;
  plan: number;
  cost_to_complete: number;
  missing: PCard[];
  owned_build: { valid: boolean; warnings: string[]; counts: Record<string, number> };
};

const MAX = 20;
const EXAMPLE = ["Meren of Clan Nel Toth", "Muldrotha, the Gravetide", "Tatyova, Steward of Tides", "Krenko, Mob Boss"].join("\n");

export function ShellsView() {
  const router = useRouter();
  const [text, setText] = useState("");
  const [rows, setRows] = useState<Shell[] | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const names = text
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);

  async function rank() {
    setBusy(`Building ${Math.min(names.length, MAX)} ideal decks…`);
    setError(null);
    try {
      const r = await brew<{ shells: Shell[]; problems: string[] }>("shells", { names });
      setRows(r.shells);
      setProblems(r.problems);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't rank those.");
    } finally {
      setBusy(null);
    }
  }

  async function buildOwned(s: Shell) {
    setBusy(`Building ${s.commander.name} from your cards…`);
    setError(null);
    try {
      const core = await brew("core", { theme: s.theme, colors: s.commander.ci, budget: 0, mode: "owned" });
      const deck = await brew<{ slug: string; valid: boolean; errors: string[] }>("finish", { core, commander: s.commander.name });
      if (!deck.valid) throw new Error(deck.errors.join("; "));
      router.push(`/decks/${deck.slug}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't build that deck.");
      setBusy(null);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <Eyebrow>Shells</Eyebrow>
        <h1 className="font-heading text-4xl tracking-tight sm:text-5xl">Which commander is closest to done?</h1>
        <p className="mt-2 max-w-2xl text-muted-foreground">
          Paste up to {MAX} commanders. Each gets the deck it would have if you owned every card (same role targets, theme, and what the
          commander needs), then is ranked by how much of that deck is already in your box.
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-[340px_minmax(0,1fr)]">
        <div className="space-y-3 lg:sticky lg:top-20 lg:self-start">
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={EXAMPLE}
            rows={12}
            className="w-full rounded-xl border border-border bg-card px-4 py-3 font-mono text-sm focus:border-primary"
          />
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span className={names.length > MAX ? "text-amber-700" : ""}>
              {names.length} / {MAX} commanders{names.length > MAX ? ` (only the first ${MAX} are ranked)` : ""}
            </span>
            {!text && (
              <button type="button" onClick={() => setText(EXAMPLE)} className="text-primary hover:underline">
                Try an example
              </button>
            )}
          </div>
          <button
            type="button"
            disabled={!names.length || !!busy}
            onClick={rank}
            className="w-full rounded-xl bg-primary px-4 py-3 font-medium text-primary-foreground hover:bg-primary/85 disabled:opacity-50"
          >
            Rank shells
          </button>
          {busy && <p className="text-sm text-muted-foreground">{busy}</p>}
          {error && <p className="text-sm text-destructive">{error}</p>}
          {problems.map((p) => (
            <p key={p} className="text-sm text-amber-700">
              {p}
            </p>
          ))}
          <p className="text-xs text-muted-foreground">
            Completeness is half how many of the ideal deck&apos;s cards you own, half how many of its on-plan cards (the ones the commander
            or theme wants) you own. Mana bases use your lands plus basics, so fetch-land prices don&apos;t skew it.
          </p>
        </div>

        <div className="space-y-3">
          {rows === null && (
            <div className="rounded-2xl border border-dashed border-border p-8 text-muted-foreground">One commander per line. &quot;1x Name&quot; works too.</div>
          )}
          {rows?.map((s, i) => (
            <div key={s.commander.oid} className="flex gap-4 rounded-2xl border border-border bg-card p-4">
              <div className="w-6 pt-1 font-heading text-xl text-muted-foreground tabular-nums">{i + 1}</div>
              <Thumb card={s.commander} className="w-24 shrink-0 self-start" />
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline justify-between gap-3">
                  <h2 className="font-heading text-2xl leading-tight">{s.commander.name}</h2>
                  <span className="font-heading text-4xl text-primary tabular-nums">{s.completeness}%</span>
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-2 text-xs">
                  <Pips ci={s.commander.ci} />
                  {s.theme_label && <span className="rounded bg-muted px-1.5 py-0.5">{s.theme_label}</span>}
                  {s.commander.owned ? (
                    <span className="text-sky-700">Commander owned</span>
                  ) : (
                    <span className="text-rose-700">Commander {money(s.commander.usd)}</span>
                  )}
                </div>
                <Bar value={s.completeness} max={100} className="mt-3" />
                <div className="mt-2 grid gap-1 text-sm text-muted-foreground sm:grid-cols-3">
                  <span>
                    <b className="text-foreground">{s.owned}</b>/{s.slots} of the ideal deck owned
                  </span>
                  <span>
                    <b className="text-foreground">{s.plan_owned}</b>/{s.plan} on-plan cards owned
                  </span>
                  <span>
                    <b className="text-foreground">{money(s.cost_to_complete)}</b> to finish the ideal list
                  </span>
                </div>
                <p className="mt-2 text-sm">
                  {s.owned_build.warnings.length === 0 ? (
                    <span className="text-emerald-700">✓ Buildable tonight from your cards with every role target met.</span>
                  ) : (
                    <span className="text-amber-700">Owned-only build is short: {s.owned_build.warnings.join("; ")}</span>
                  )}
                </p>
                {s.missing.length > 0 && (
                  <p className="mt-2 text-xs text-muted-foreground">
                    Most important missing:{" "}
                    {s.missing.slice(0, 6).map((m, j) => (
                      <span key={m.oid}>
                        {j > 0 && ", "}
                        <a
                          href={`https://scryfall.com/search?q=${encodeURIComponent(`!"${m.name}"`)}`}
                          target="_blank"
                          rel="noreferrer"
                          className="text-foreground hover:text-primary"
                          title={m.reason}
                        >
                          {m.name}
                        </a>{" "}
                        ({money(m.usd)}
                        {m.role && ROLE_LABEL[m.role] && !m.reason?.startsWith("For") ? `, ${ROLE_LABEL[m.role].toLowerCase()}` : ""})
                      </span>
                    ))}
                  </p>
                )}
                <button
                  type="button"
                  disabled={!!busy}
                  onClick={() => buildOwned(s)}
                  className="mt-3 rounded-lg bg-primary px-3 py-1.5 text-sm text-primary-foreground hover:bg-primary/85 disabled:opacity-50"
                >
                  Build it from my cards
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
