"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { cn } from "cn";
import { Bar, brew, CardRow, Eyebrow, money, Pips, Thumb, Vote, type PCard } from "@/components/brew-ui";
import { Locked, useWhose } from "@/components/locked";

type Cmdr = PCard & { score: number; why: string; wider: string | null; helped: number };
type Theme = {
  key: string;
  label: string;
  score: number;
  payoffs: number;
  cards: number;
  in_colors: number;
  depth: number;
  depth_full: number;
  market_usd: number;
  colors: string;
  summary: string;
  groups: { label: string; count: number; cards: PCard[] }[];
  anchors: PCard[];
  commanders?: { owned: Cmdr[]; buy: Cmdr[] };
  vote: number;
};
type Archetypes = { owned_cards: number; themes: Theme[]; untagged_owned: string[] };

const SORTS = [
  { key: "deep", label: "Deepest" },
  { key: "value", label: "Most value" },
  { key: "colors", label: "Colors" },
] as const;

export function ArchetypesView() {
  const whose = useWhose();
  const [data, setData] = useState<Archetypes | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sort, setSort] = useState<(typeof SORTS)[number]["key"]>("deep");
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    brew<Archetypes>("archetypes").then(setData).catch((e: Error) => setError(e.message));
  }, []);

  const themes = useMemo(() => {
    if (!data) return [];
    const list = [...data.themes];
    if (sort === "value") list.sort((a, b) => b.market_usd - a.market_usd);
    if (sort === "colors") list.sort((a, b) => a.colors.length - b.colors.length || a.colors.localeCompare(b.colors));
    return list;
  }, [data, sort]);

  async function vote(key: string, value: number) {
    await brew("prefs", { vote: { key: `theme:${key}`, value } });
    const fresh = await brew<Archetypes>("archetypes", { rebuild: true });
    setData(fresh);
  }

  if (error) return <p className="text-destructive">{error}</p>;
  if (!data) return <p className="text-muted-foreground">Matching {whose} cards to themes…</p>;

  const current = themes.find((t) => t.key === open);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <Eyebrow>{data.owned_cards.toLocaleString()} cards · Scryfall Oracle tags</Eyebrow>
          <h1 className="font-heading text-4xl tracking-tight sm:text-5xl">Archetypes in {whose} collection</h1>
          <p className="mt-2 max-w-2xl text-muted-foreground">
            The themes {whose} cards are already deep in. Payoffs count most, then enablers, then how well-played the cards are.
          </p>
        </div>
        <div className="flex rounded-lg border border-border p-1">
          {SORTS.map((s) => (
            <button
              key={s.key}
              type="button"
              onClick={() => setSort(s.key)}
              className={cn("rounded-md px-3 py-1.5 text-sm", sort === s.key ? "bg-primary text-primary-foreground" : "text-muted-foreground")}
            >
              {s.label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
        <div className="grid gap-3">
          {themes.map((t) => (
            <button
              key={t.key}
              type="button"
              onClick={() => setOpen(t.key === open ? null : t.key)}
              className={cn(
                "rounded-2xl border bg-card p-4 text-left transition-colors",
                open === t.key ? "border-primary" : "border-border hover:border-primary/50",
              )}
            >
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h2 className="font-heading text-2xl">{t.label}</h2>
                  <p className="text-sm text-muted-foreground">
                    {t.cards} cards you own · {t.payoffs} payoffs · {money(t.market_usd)}
                  </p>
                </div>
                <Pips ci={t.colors} size="md" />
              </div>
              <div className="mt-3 grid grid-cols-5 gap-2">
                {t.anchors.slice(0, 5).map((c) => (
                  <Thumb key={c.oid} card={c} />
                ))}
              </div>
              <div className="mt-3 flex items-center justify-between text-xs text-muted-foreground">
                <span>Core depth</span>
                <span className="tabular-nums">
                  {t.depth}/{t.depth_full}
                </span>
              </div>
              <Bar value={t.depth} max={t.depth_full} className="mt-1" />
            </button>
          ))}
        </div>

        <div className="lg:sticky lg:top-20 lg:self-start">
          {current ? (
            <ThemeDetail theme={current} onVote={(v) => vote(current.key, v)} />
          ) : (
            <div className="rounded-2xl border border-dashed border-border p-8 text-muted-foreground">
              Pick an archetype to see what you own for it, which commanders lead it, and to build a core.
              {data.untagged_owned.length > 0 && (
                <p className="mt-4 text-xs">
                  {data.untagged_owned.length} owned cards have no Oracle tags yet and aren&apos;t counted:{" "}
                  {data.untagged_owned.slice(0, 6).join(", ")}
                  {data.untagged_owned.length > 6 ? "…" : ""}
                </p>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function ThemeDetail({ theme, onVote }: { theme: Theme; onVote: (v: number) => void }) {
  return (
    <div className="max-h-[calc(100vh-6rem)] overflow-y-auto rounded-2xl border border-border bg-card p-5">
      <div className="flex items-center justify-between">
        <Pips ci={theme.colors} size="md" />
        <Locked>
          <Vote value={theme.vote} onVote={onVote} />
        </Locked>
      </div>
      <h2 className="mt-3 font-heading text-4xl tracking-tight">{theme.label}</h2>
      <p className="mt-2 text-muted-foreground">{theme.summary}</p>
      <div className="mt-4 flex justify-between text-sm">
        <span>Core depth</span>
        <span className="tabular-nums">
          {theme.depth} of {theme.depth_full}
        </span>
      </div>
      <Bar value={theme.depth} max={theme.depth_full} className="mt-1" />

      <Link
        href={`/build?theme=${theme.key}&colors=${theme.colors}`}
        className="mt-5 block rounded-xl bg-primary px-4 py-3 text-center font-medium text-primary-foreground hover:bg-primary/85"
      >
        Build a core from this
      </Link>

      {theme.commanders && (
        <div className="mt-6">
          <h3 className="font-heading text-xl">Commanders</h3>
          {[...theme.commanders.owned, ...theme.commanders.buy].map((c) => (
            <div key={c.oid} className="flex items-start gap-3 border-b border-border/60 py-2 last:border-0">
              <Thumb card={c} className="w-11 shrink-0" />
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="font-medium">{c.name}</span>
                  <span className="font-heading text-lg text-primary">{c.score}</span>
                </div>
                <div className="flex items-center gap-2 text-xs">
                  <Pips ci={c.ci} />
                  {c.owned ? <span className="text-sky-700">Owned</span> : <span className="text-rose-700">Buy · {money(c.usd)}</span>}
                </div>
                <p className="mt-1 text-xs text-muted-foreground">{c.why}</p>
              </div>
            </div>
          ))}
        </div>
      )}

      {theme.groups.map((g) => (
        <div key={g.label} className="mt-6">
          <h3 className="font-heading text-xl">
            {g.label} <span className="text-sm text-muted-foreground">{g.count} owned</span>
          </h3>
          <div className="divide-y divide-border/60">
            {g.cards.map((c) => (
              <CardRow key={c.oid} card={c} />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
