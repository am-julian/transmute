"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { cn } from "cn";
import { Bar, brew, CardRow, Eyebrow, money, Pips, ROLE_LABEL, ROLE_RULE, Thumb, type PCard } from "@/components/brew-ui";

type Core = {
  theme: string;
  theme_label: string;
  colors: string;
  budget: number;
  mode: "owned" | "wider";
  targets: Record<string, [number, number]>;
  size: number;
  open_slots: number;
  owned_count: number;
  buy_count: number;
  spend: number;
  counts: Record<string, number>;
  mdfc_lands: number;
  basics: Record<string, number>;
  cards: PCard[];
  buys: PCard[];
  upgrades: PCard[];
  warnings: string[];
};
type Cmdr = PCard & { score: number; why: string; wider: string | null; unlock: number };
type ThemeLite = { key: string; label: string; colors: string };

const COLORS = ["W", "U", "B", "R", "G"];
const ROLES = ["land", "ramp", "draw", "removal", "wipe", "protection"];

export function BuildView() {
  const params = useSearchParams();
  const router = useRouter();
  const [themes, setThemes] = useState<ThemeLite[]>([]);
  const [theme, setTheme] = useState(params.get("theme") ?? "");
  const [colors, setColors] = useState(params.get("colors") ?? "");
  const [budget, setBudget] = useState(100);
  const [mode, setMode] = useState<"owned" | "wider">("owned");
  const [targets, setTargets] = useState<Record<string, [number, number]>>({});
  const [core, setCore] = useState<Core | null>(null);
  const [alt, setAlt] = useState<Core | null>(null);
  const [cmdrs, setCmdrs] = useState<{ owned: Cmdr[]; buy: Cmdr[] } | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reqId = useRef(0);

  useEffect(() => {
    brew<{ themes: ThemeLite[] }>("archetypes").then((a) => {
      setThemes(a.themes);
      if (!params.get("theme") && a.themes[0]) {
        setTheme(a.themes[0].key);
        setColors(a.themes[0].colors);
      }
    });
  }, [params]);

  // Rebuild the core (and the other mode, for the comparison cards) whenever inputs change.
  useEffect(() => {
    if (!theme) return;
    const id = ++reqId.current;
    const t = setTimeout(async () => {
      setBusy("Building the core…");
      setError(null);
      try {
        const args = { theme, colors, budget, targets };
        const [a, b] = await Promise.all([
          brew<Core>("core", { ...args, mode }),
          brew<Core>("core", { ...args, mode: mode === "owned" ? "wider" : "owned" }),
        ]);
        if (id !== reqId.current) return;
        setCore(a);
        setAlt(b);
        setCmdrs(null);
        setBusy("Ranking commanders…");
        const ranked = await brew<{ owned: Cmdr[]; buy: Cmdr[] }>("commanders", { core: a, limit: 4 });
        if (id === reqId.current) setCmdrs(ranked);
      } catch (e) {
        if (id === reqId.current) setError(e instanceof Error ? e.message : "Couldn't build that core.");
      } finally {
        if (id === reqId.current) setBusy(null);
      }
    }, 250);
    return () => clearTimeout(t);
  }, [theme, colors, budget, mode, targets]);

  function step(role: string, delta: number) {
    const base = targets[role] ?? core?.targets[role] ?? [0, 0];
    const lo = Math.max(0, base[0] + delta);
    setTargets({ ...targets, [role]: [lo, Math.max(lo, base[1] + delta)] });
  }

  async function lead(c: Cmdr) {
    if (!core) return;
    setBusy(`Finishing the deck with ${c.name}…`);
    setError(null);
    try {
      const deck = await brew<{ slug: string; valid: boolean; errors: string[] }>("finish", { core, commander: c.name });
      if (!deck.valid) throw new Error(`The deck didn't validate: ${deck.errors.join("; ")}`);
      router.push(`/decks/${deck.slug}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't finish the deck.");
      setBusy(null);
    }
  }

  const fromCollection = useMemo(() => (core ? core.cards.filter((c) => !c.buy) : []), [core]);
  const sizePct = core ? (core.owned_count / 99) * 100 : 0;

  return (
    <div className="space-y-6">
      <div>
        <Eyebrow>Build</Eyebrow>
        <h1 className="font-heading text-4xl tracking-tight sm:text-5xl">Build a core</h1>
        <p className="mt-2 max-w-2xl text-muted-foreground">
          About 70 cards from what you own (mana base plus the jobs every deck needs, picked on-theme first). The rest is for your commander.
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-[320px_minmax(0,1fr)]">
        {/* Controls */}
        <div className="space-y-5 rounded-2xl border border-border bg-card p-4 lg:sticky lg:top-20 lg:self-start">
          <label className="block text-sm">
            <span className="mb-1 block text-muted-foreground">Archetype</span>
            <select
              value={theme}
              onChange={(e) => {
                const t = themes.find((x) => x.key === e.target.value);
                setTheme(e.target.value);
                if (t) setColors(t.colors);
              }}
              className="w-full rounded-lg border border-border bg-background px-3 py-2"
            >
              {themes.map((t) => (
                <option key={t.key} value={t.key}>
                  {t.label}
                </option>
              ))}
            </select>
          </label>
          <div className="text-sm">
            <span className="mb-1 block text-muted-foreground">Colors</span>
            <div className="flex gap-2">
              {COLORS.map((c) => {
                const on = colors.includes(c);
                return (
                  <button
                    key={c}
                    type="button"
                    onClick={() => setColors(COLORS.filter((x) => (x === c ? !on : colors.includes(x))).join(""))}
                    className={cn("rounded-full p-0.5 transition-opacity", on ? "ring-2 ring-primary" : "opacity-35 hover:opacity-70")}
                  >
                    <Pips ci={c} size="md" />
                  </button>
                );
              })}
            </div>
          </div>
          <label className="block text-sm">
            <span className="mb-1 flex justify-between text-muted-foreground">
              Budget to spend <span className="text-foreground tabular-nums">${budget}</span>
            </span>
            <input type="range" min={0} max={300} step={5} value={budget} onChange={(e) => setBudget(Number(e.target.value))} className="w-full" />
          </label>
          <div className="text-sm">
            <span className="mb-1 block text-muted-foreground">Two ways to fill this core</span>
            <div className="grid grid-cols-2 gap-2">
              {(["owned", "wider"] as const).map((m) => {
                const c = m === mode ? core : alt;
                return (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setMode(m)}
                    className={cn("rounded-xl border p-3 text-left", m === mode ? "border-primary" : "border-border")}
                  >
                    <span className="block text-[10px] tracking-[0.15em] text-muted-foreground uppercase">
                      {m === "owned" ? "Owned first" : "Wider core"}
                    </span>
                    {c ? (
                      <span className="mt-1 block text-sm leading-tight">
                        {c.owned_count} owned + {c.buy_count} {m === "owned" ? "premium" : "cheap"} buys
                        <span className="block text-muted-foreground">{money(c.spend)}</span>
                      </span>
                    ) : (
                      <span className="mt-1 block text-sm text-muted-foreground">…</span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>
          {busy && <p className="text-sm text-muted-foreground">{busy}</p>}
          {error && <p className="text-sm text-destructive">{error}</p>}
        </div>

        {/* Result */}
        {core && (
          <div className="space-y-6">
            <div className="rounded-2xl border border-border bg-card p-5">
              <div className="flex items-end gap-8">
                <div>
                  <span className="font-heading text-5xl tabular-nums">{core.owned_count}</span>
                  <span className="block text-sm text-muted-foreground">Owned cards</span>
                </div>
                <div>
                  <span className="font-heading text-5xl text-rose-700 tabular-nums">{core.buy_count}</span>
                  <span className="block text-sm text-muted-foreground">
                    Buys · {money(core.spend)} of ${core.budget}
                  </span>
                </div>
              </div>
              <div className="mt-4 flex h-2 overflow-hidden rounded-full bg-muted">
                <div className="bg-primary" style={{ width: `${sizePct}%` }} />
                <div className="bg-rose-600" style={{ width: `${(core.buy_count / 99) * 100}%` }} />
              </div>
              <div className="mt-1 flex justify-between text-xs text-muted-foreground">
                <span>{core.size}-card core</span>
                <span>{core.open_slots} slots left for your commander</span>
              </div>
            </div>

            <section className="rounded-2xl border border-border bg-card p-5">
              <h2 className="font-heading text-2xl">Role targets</h2>
              <p className="text-sm text-muted-foreground">Tap − or + to change a target.</p>
              <div className="mt-3 divide-y divide-border/60">
                {ROLES.map((r) => {
                  const [lo, hi] = targets[r] ?? core.targets[r];
                  const have = core.counts[r] ?? 0;
                  const short = Math.max(0, lo - have);
                  return (
                    <div key={r} className="py-3">
                      <div className="flex items-center gap-3">
                        <div className="min-w-0 flex-1">
                          <div className="font-medium">{ROLE_LABEL[r]}</div>
                          <div className="text-xs text-muted-foreground">
                            {ROLE_RULE[r]}
                            {r === "land" && core.mdfc_lands ? ` ${core.mdfc_lands} included.` : ""}
                          </div>
                        </div>
                        <button type="button" onClick={() => step(r, -1)} className="size-8 rounded-lg border border-border">
                          −
                        </button>
                        <span className="w-16 text-center tabular-nums">
                          <b>{have}</b> / {lo === hi ? lo : `${lo}–${hi}`}
                        </span>
                        <button type="button" onClick={() => step(r, 1)} className="size-8 rounded-lg border border-border">
                          +
                        </button>
                      </div>
                      <Bar value={have} max={lo} tone={short ? "warn" : "primary"} className="mt-2" />
                      <p className="mt-1 text-xs text-muted-foreground">{short ? `${short} short.` : "Target met."}</p>
                    </div>
                  );
                })}
                <div className="py-3 text-sm text-muted-foreground">
                  On-theme cards in the core: <b className="text-foreground">{core.counts.theme}</b>. Basics:{" "}
                  {Object.entries(core.basics)
                    .map(([n, q]) => `${q} ${n}`)
                    .join(", ") || "none"}
                  .
                </div>
              </div>
              {core.warnings.map((w) => (
                <p key={w} className="text-sm text-amber-700">
                  {w}
                </p>
              ))}
            </section>

            {(core.buys.length > 0 || core.upgrades.length > 0) && (
              <section className="rounded-2xl border border-border bg-card p-5">
                <div className="flex items-baseline justify-between">
                  <h2 className="font-heading text-2xl">Suggested buys</h2>
                  <span className="text-sm text-rose-700">
                    {money(core.spend + core.upgrades.reduce((s, c) => s + (c.usd ?? 0), 0))} of ${core.budget}
                  </span>
                </div>
                <p className="text-sm text-muted-foreground">Only cards you don&apos;t own. Upgrades are optional swaps for weaker picks.</p>
                <div className="mt-2 divide-y divide-border/60">
                  {[...core.buys, ...core.upgrades].map((c) => (
                    <CardRow key={c.oid} card={{ ...c, buy: true }} />
                  ))}
                </div>
              </section>
            )}

            <section className="rounded-2xl border border-border bg-card p-5">
              <div className="flex items-baseline justify-between">
                <h2 className="font-heading text-2xl">From your collection</h2>
                <button type="button" onClick={() => setShowAll(!showAll)} className="text-sm text-primary hover:underline">
                  {showAll ? "Show fewer" : `See all ${fromCollection.length}`}
                </button>
              </div>
              <div className="mt-2 divide-y divide-border/60">
                {(showAll ? fromCollection : fromCollection.slice(0, 8)).map((c) => (
                  <CardRow key={c.oid} card={c} />
                ))}
              </div>
            </section>

            <section className="rounded-2xl border border-border bg-card p-5">
              <h2 className="font-heading text-3xl">Pick a commander</h2>
              <p className="text-sm text-muted-foreground">
                Ranked by how many of your cards each one makes better. Colors must include {core.colors || "colorless"}; wider ones are marked.
              </p>
              {!cmdrs && <p className="mt-3 text-sm text-muted-foreground">Ranking…</p>}
              {cmdrs &&
                (["owned", "buy"] as const).map((k) => (
                  <div key={k} className="mt-4">
                    <h3 className="text-xs tracking-[0.18em] text-muted-foreground uppercase">{k === "owned" ? "You own" : "To buy"}</h3>
                    {cmdrs[k].length === 0 && <p className="text-sm text-muted-foreground">None found.</p>}
                    {cmdrs[k].map((c) => (
                      <div key={c.oid} className="flex gap-4 border-b border-border/60 py-3 last:border-0">
                        <Thumb card={c} className="w-20 shrink-0" />
                        <div className="min-w-0 flex-1">
                          <div className="flex items-baseline justify-between gap-2">
                            <span className="font-heading text-xl">{c.name}</span>
                            <span className="font-heading text-2xl text-primary">{c.score}</span>
                          </div>
                          <div className="mt-1 flex items-center gap-2 text-xs">
                            <Pips ci={c.ci} />
                            {c.owned ? (
                              <span className="rounded bg-sky-500/10 px-1.5 py-0.5 text-sky-700">Owned · {c.binders.join(", ")}</span>
                            ) : (
                              <span className="rounded bg-rose-500/10 px-1.5 py-0.5 text-rose-700">Buy · {money(c.usd)}</span>
                            )}
                            {c.wider && <span className="text-amber-700">Expands colors to {c.ci}</span>}
                          </div>
                          <p className="mt-1 text-sm text-muted-foreground">{c.why}</p>
                          <button
                            type="button"
                            disabled={!!busy}
                            onClick={() => lead(c)}
                            className="mt-2 rounded-lg bg-primary px-3 py-1.5 text-sm text-primary-foreground hover:bg-primary/85 disabled:opacity-50"
                          >
                            Lead with {c.name.split(",")[0].split(" // ")[0]}
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                ))}
            </section>
          </div>
        )}
      </div>
    </div>
  );
}
