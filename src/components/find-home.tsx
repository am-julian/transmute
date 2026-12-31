"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Bar, brew, Eyebrow, money, Pips, Thumb, type PCard } from "@/components/brew-ui";
import { useWhose } from "@/components/locked";

type Home = { key: string; label: string; colors: string; score: number; synergy: number; color_match: number; role_need: number; why: string };
type Result = { card: PCard & { in_deck: boolean }; homes: Home[]; idle: PCard[] };
type Name = { name: string; usd: number | null; image: string | null };

export function FindHome() {
  const whose = useWhose();
  const [query, setQuery] = useState("");
  const [names, setNames] = useState<Name[]>([]);
  const [result, setResult] = useState<Result | null>(null);
  const [idle, setIdle] = useState<PCard[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    brew<{ cards: PCard[] }>("idle", { min_usd: 10 })
      .then((r) => setIdle(r.cards))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (query.trim().length < 2) {
      setNames([]);
      return;
    }
    const t = setTimeout(() => {
      brew<{ names: Name[] }>("names", { q: query.trim() }).then((r) => setNames(r.names)).catch(() => {});
    }, 150);
    return () => clearTimeout(t);
  }, [query]);

  async function pick(name: string) {
    setQuery("");
    setNames([]);
    setBusy(true);
    setError(null);
    try {
      setResult(await brew<Result>("home", { card: name }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't place that card.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <Eyebrow>Find a home</Eyebrow>
        <h1 className="font-heading text-4xl tracking-tight sm:text-5xl">Where does this card belong?</h1>
        <p className="mt-2 max-w-2xl text-muted-foreground">
          Pick a card you own. Each archetype is scored on synergy, color match, and how badly its decks need what the card does.
        </p>
      </div>

      <div className="relative max-w-xl">
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={`Search ${whose} cards…`}
          className="w-full rounded-xl border border-border bg-card px-4 py-3 focus:border-primary"
        />
        {names.length > 0 && (
          <div className="absolute z-20 mt-1 w-full overflow-hidden rounded-xl border border-border bg-popover shadow-xl">
            {names.map((n) => (
              <button
                key={n.name}
                type="button"
                onClick={() => pick(n.name)}
                className="flex w-full items-center justify-between px-4 py-2 text-left text-sm hover:bg-muted"
              >
                <span>{n.name}</span>
                <span className="text-muted-foreground">{money(n.usd)}</span>
              </button>
            ))}
          </div>
        )}
      </div>

      {error && <p className="text-destructive">{error}</p>}
      {busy && <p className="text-muted-foreground">Scoring archetypes…</p>}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <div>
          {result ? (
            <div className="space-y-4">
              <div className="flex gap-4 rounded-2xl border border-border bg-card p-4">
                <Thumb card={result.card} className="w-36 shrink-0" />
                <div>
                  <h2 className="font-heading text-3xl">{result.card.name}</h2>
                  <p className="text-sm text-muted-foreground">
                    {result.card.owned ? result.card.binders.join(", ") : `Not in ${whose} collection`} ·{" "}
                    {result.card.in_deck ? "in a saved deck" : "not in a deck"}
                  </p>
                  <p className="mt-2 font-heading text-2xl">{money(result.card.usd)}</p>
                  <div className="mt-2">
                    <Pips ci={result.card.ci} />
                  </div>
                </div>
              </div>
              <h3 className="text-xs tracking-[0.18em] text-muted-foreground uppercase">Best fits in {whose} collection</h3>
              {result.homes.length === 0 && <p className="text-muted-foreground">No archetype here wants this card.</p>}
              {result.homes.map((h) => (
                <div key={h.key} className="rounded-2xl border border-border bg-card p-4">
                  <div className="flex items-start gap-4">
                    <span className="font-heading text-4xl text-primary tabular-nums">{h.score}</span>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <h4 className="font-heading text-xl">{h.label}</h4>
                        <Pips ci={h.colors} />
                      </div>
                      <p className="text-sm text-muted-foreground">{h.why}</p>
                      <div className="mt-3 grid gap-1.5 text-xs">
                        {[
                          ["Synergy", h.synergy, 40],
                          ["Color match", h.color_match, 30],
                          ["Role need", h.role_need, 30],
                        ].map(([label, v, max]) => (
                          <div key={label as string} className="grid grid-cols-[90px_1fr_44px] items-center gap-2">
                            <span className="text-muted-foreground">{label}</span>
                            <Bar value={v as number} max={max as number} />
                            <span className="text-right tabular-nums">
                              {v}/{max}
                            </span>
                          </div>
                        ))}
                      </div>
                      <Link href={`/build?theme=${h.key}&colors=${h.colors}`} className="mt-3 inline-block text-sm text-primary hover:underline">
                        Build a core around it →
                      </Link>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="rounded-2xl border border-dashed border-border p-8 text-muted-foreground">
              Search for a card, or pick one of your valuable cards that isn&apos;t in a deck yet.
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-border bg-card p-4">
          <h3 className="text-xs tracking-[0.18em] text-muted-foreground uppercase">Valuable cards without a deck</h3>
          <div className="mt-2 divide-y divide-border/60">
            {idle.slice(0, 20).map((c) => (
              <button key={c.oid} type="button" onClick={() => pick(c.name)} className="flex w-full items-center gap-3 py-2 text-left hover:text-primary">
                <Thumb card={c} className="w-9 shrink-0" />
                <span className="flex-1 truncate">{c.name}</span>
                <span className="tabular-nums text-muted-foreground">{money(c.usd)}</span>
                <span className="text-muted-foreground">›</span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
