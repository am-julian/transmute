"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ChevronDown, X } from "lucide-react";
import { cn } from "cn";
import { brew, btn, money, Num, Thumb, type PCard } from "@/components/brew-ui";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Working } from "@/components/transmuting";
import { tradeLine, verdict, type Trade } from "@/lib/deck";

type Card = { name: string; image: string | null; usd: number | null; type?: string };
type Swap = { in: Card; out: Card; buy: boolean; usd: number; land: boolean } & Trade;
type Skipped = { in: string; out: string; why: string };
type Applied<D> = D & { slug: string; copy?: boolean; skipped?: Skipped[]; exists?: string; title?: string };
export type Cut = { card: PCard; delta: number } & Trade;

const BUDGETS = [0, 25, 50, 100, 250];

export const skippedLine = (s: Skipped) => `${s.in} for ${s.out || "nothing"} wasn\u2019t made: ${s.why}.`;

/** Finds one of the deck's own cards by name: what to cut, when none of the suggested cuts is right. */
export function DeckSearch({ names, label, onPick, onCancel }: { names: string[]; label: string; onPick: (name: string) => void; onCancel?: () => void }) {
  const [q, setQ] = useState("");
  const words = q.trim().toLowerCase();
  const hits = words ? names.filter((n) => n.toLowerCase().includes(words)).slice(0, 8) : [];
  return (
    <div className="mt-2 max-w-[420px]">
      <input
        autoFocus
        value={q}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") onCancel?.();
          if (e.key !== "Enter") return;
          e.preventDefault();
          if (hits[0]) onPick(hits[0]);
        }}
        placeholder="Search this deck"
        aria-label={label}
        className="h-11 w-full rounded-md border border-border-strong bg-surface px-3 text-sm focus:border-action sm:h-9"
      />
      {words && (
        <ul className="mt-1 divide-y divide-hairline rounded-md border border-hairline bg-surface">
          {hits.map((n) => (
            <li key={n}>
              <button type="button" onClick={() => onPick(n)} className="flex min-h-11 w-full items-center px-3 text-left text-sm hover:bg-surface-alt sm:min-h-9">
                {n}
              </button>
            </li>
          ))}
          {hits.length === 0 && <li className="px-3 py-2 text-sm text-ink-muted">No card in this deck matches.</li>}
        </ul>
      )}
    </div>
  );
}

/** The card a swap takes out, as a menu: the three best cuts for the card coming in, and any other by name. */
function CutMenu({ slug, swap, taken, onPick, onOther }: { slug: string; swap: Swap; taken: Set<string>; onPick: (cut: Cut) => void; onOther: () => void }) {
  const [cuts, setCuts] = useState<Cut[] | "loading" | "failed">("loading");
  const asked = useRef("");
  // Asked again only when another row took or freed a card since.
  const load = () => {
    const key = [...taken].sort().join("|");
    if (asked.current === key && cuts !== "failed") return;
    asked.current = key;
    setCuts("loading");
    brew<{ cuts: Cut[] }>("add_options", { slug, card: swap.in.name, taken: [...taken] })
      .then((r) => asked.current === key && setCuts(r.cuts))
      .catch(() => asked.current === key && setCuts("failed"));
  };
  const list = Array.isArray(cuts) ? cuts : [];
  return (
    <DropdownMenu onOpenChange={(open) => open && load()}>
      <DropdownMenuTrigger aria-label={`Takes out ${swap.out.name}. Change`} className="inline-flex min-h-6 max-w-full items-center gap-1 rounded-sm text-left text-ink-muted hover:text-ink">
        <span className="min-w-0 break-words">for {swap.out.name}</span>
        <ChevronDown className="size-3.5 shrink-0" aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-72">
        {cuts === "loading" && <p className="px-3 py-2 text-sm text-ink-muted">Finding the best cuts</p>}
        {cuts === "failed" && <p className="px-3 py-2 text-sm text-ink-muted">The best cuts didn&rsquo;t load.</p>}
        {list.map((c) => (
          <DropdownMenuItem key={c.card.oid} onClick={() => onPick(c)} className="flex-col items-start gap-0 py-2">
            <span className="font-semibold">{c.card.name}</span>
            <span className="text-xs text-ink-muted">{verdict(c.delta)}</span>
          </DropdownMenuItem>
        ))}
        <DropdownMenuItem onClick={onOther}>Other</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/**
 * Upgrade: swaps that make this deck better, cards you own first, then buys up to a budget. Every swap starts ticked.
 * A free deck with a card to buy among them is kept, and an upgraded copy saved beside it; any other deck changes in
 * place. The server decides that by the same rule (decklist.apply).
 */
export function UpgradePanel<D>({
  slug,
  free,
  locked,
  version,
  onBusy,
  base,
  saved,
  cards,
  commander,
  onApplied,
  onCopy,
  onClose,
}: {
  slug: string;
  /** A free deck: the only kind an upgrade copies. */
  free: boolean;
  /** The deck is being rebuilt: a change saved now would be written over. */
  locked: boolean;
  /** Changes with the deck's cards: swaps found for the list before no longer hold. */
  version: string;
  /** Told while the swaps are being saved, when nothing else may change the deck. */
  onBusy: (busy: boolean) => void;
  /** Where decks live, for links. */
  base: string;
  /** The upgrades this deck already has. */
  saved: { slug: string; budget: number | null; title: string }[];
  /** The deck's nonland cards, by name: what a swap may take out. */
  cards: string[];
  commander: string;
  onApplied: (deck: D, skipped: Skipped[]) => void;
  onCopy: (slug: string) => void;
  onClose: () => void;
}) {
  const [budget, setBudget] = useState<number | null>(null);
  const [swaps, setSwaps] = useState<Swap[] | null>(null);
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState<"finding" | "applying" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tries, setTries] = useState(0);
  const [searching, setSearching] = useState<number | null>(null);
  const [copied, setCopied] = useState<{ slug: string; skipped: Skipped[] } | null>(null);
  const [refused, setRefused] = useState<{ slug: string; title: string } | null>(null);

  useEffect(() => {
    if (budget == null) return;
    let live = true;
    setBusy("finding");
    setError(null);
    setSwaps(null);
    setSearching(null);
    setRefused(null);
    brew<{ swaps: Swap[] }>("optimize", { slug, budget })
      .then((r) => {
        if (!live) return;
        setSwaps(r.swaps);
        setChosen(new Set(r.swaps.map((_, i) => i)));
      })
      .catch((e: Error) => live && setError(e.message))
      .finally(() => live && setBusy(null));
    return () => {
      live = false;
    };
  }, [slug, budget, version, tries]);

  // It opens below the fold on a phone: bring it up, and start there.
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    heading.current?.scrollIntoView({ block: "center" });
  }, []);

  const picked = (swaps ?? []).filter((_, i) => chosen.has(i));
  const spend = picked.reduce((s, x) => s + (x.buy ? x.usd : 0), 0);
  const copies = free && picked.some((s) => s.buy);
  const have = copies ? (refused ?? saved.find((u) => (u.budget ?? 100) === budget) ?? null) : null;
  // Two swaps can't take out the same card (a basic is there more than once).
  const taken = (i: number) => new Set((swaps ?? []).filter((s, n) => n !== i && !s.land).map((s) => s.out.name));
  const recut = (i: number, out: Card, trade: Trade) => {
    setSwaps((all) => all && all.map((s, n) => (n === i ? { ...s, out, adds: trade.adds, loses: trade.loses, both: trade.both } : s)));
    setSearching(null);
  };

  async function apply() {
    setBusy("applying");
    onBusy(true);
    setError(null);
    try {
      const got = await brew<Applied<D>>("optimize_apply", { slug, budget, swaps: picked.map((s) => ({ in: s.in.name, out: s.out.name })) });
      if (got.exists) setRefused({ slug: got.exists, title: got.title ?? "An upgrade" });
      else if (!got.copy) return onApplied(got, got.skipped ?? []);
      else if (got.skipped?.length) setCopied({ slug: got.slug, skipped: got.skipped });
      else return onCopy(got.slug);
    } catch (e) {
      setError(e instanceof Error ? e.message : "That didn't work.");
    } finally {
      onBusy(false);
    }
    setBusy(null);
  }

  return (
    <section className="rounded-lg border border-border-strong bg-surface p-5" aria-label="Upgrade this deck">
      <div className="flex items-start justify-between gap-4">
        <h2 ref={heading} tabIndex={-1} className="tm-h3 outline-none">How much do you want to spend?</h2>
        <button type="button" disabled={busy === "applying"} onClick={onClose} aria-label="Close Upgrade" className={cn(btn("icon"), "-m-1")}>
          <X className="size-4" aria-hidden />
        </button>
      </div>

      {copied ? (
        <div className="mt-4 space-y-2 text-sm" role="status">
          <p>The upgraded copy is saved.</p>
          {copied.skipped.map((s) => (
            <p key={s.in} className="text-ink-muted">{skippedLine(s)}</p>
          ))}
          <button type="button" onClick={() => onCopy(copied.slug)} className={btn("quiet")}>
            Open it
          </button>
        </div>
      ) : (
        <>
          <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Budget">
            {BUDGETS.map((b) => (
              <button
                key={b}
                type="button"
                aria-pressed={budget === b}
                disabled={busy === "applying"}
                onClick={() => setBudget(b)}
                className={cn(
                  "tm-mono h-11 min-w-14 rounded-full border px-3 sm:px-4 text-sm font-semibold sm:h-9",
                  budget === b ? "border-action bg-violet-tint text-action" : "border-border-strong hover:bg-surface-alt",
                )}
              >
                ${b}
              </button>
            ))}
          </div>
          <p className="mt-2 text-sm text-ink-muted">Cards you own come first. The most these swaps can cost is what you pick.</p>

          {busy === "finding" && (
            <p className="mt-4 text-sm">
              <Working>Looking for swaps</Working>
            </p>
          )}
          {error && <p role="alert" className="mt-4 text-sm text-destructive">{error}</p>}
          {error && !swaps && (
            <button type="button" onClick={() => setTries((n) => n + 1)} className={cn(btn("quiet", "sm"), "mt-2")}>
              Try again
            </button>
          )}

          {swaps && swaps.length === 0 && (
            <p className="mt-4 text-sm text-ink-muted">
              {budget === 0 ? "Nothing you own makes this deck better. Try a budget." : "No swap makes this deck better at this budget."}
            </p>
          )}
          {swaps && swaps.length > 0 && (
            <>
              <ul className="mt-4 divide-y divide-hairline rounded-md border border-hairline">
                {swaps.map((s, i) => {
                  const line = tradeLine(s, commander);
                  return (
                    <li key={s.in.name} className="px-3 py-2">
                      <div className="flex items-center gap-3">
                        <label className="flex shrink-0 cursor-pointer items-center gap-3">
                          <input
                            type="checkbox"
                            checked={chosen.has(i)}
                            disabled={busy === "applying"}
                            aria-label={`${s.in.name} for ${s.out.name}`}
                            onChange={() =>
                              setChosen((c) => {
                                const n = new Set(c);
                                if (n.has(i)) n.delete(i);
                                else n.add(i);
                                return n;
                              })
                            }
                            className="size-6 shrink-0 accent-[var(--color-action)] sm:size-5"
                          />
                          <Thumb card={s.in} className="w-10 shrink-0 rounded-sm" />
                        </label>
                        <div className="min-w-0 flex-1 text-sm">
                          <p className="font-semibold break-words">{s.in.name}</p>
                          {s.land ? (
                            <p className="text-ink-muted">for {s.out.name}</p>
                          ) : (
                            <CutMenu slug={slug} swap={s} taken={taken(i)} onPick={(c) => recut(i, c.card, c)} onOther={() => setSearching(i)} />
                          )}
                          {line && <p className="text-xs text-ink-muted">{line}</p>}
                        </div>
                        {s.buy && <span className="tm-mono shrink-0 self-start text-sm">{money(s.usd)}</span>}
                      </div>
                      {searching === i && (
                        <DeckSearch
                          names={cards.filter((n) => !taken(i).has(n))}
                          label={`The card ${s.in.name} replaces`}
                          onPick={(name) => recut(i, { name, image: null, usd: null }, {})}
                          onCancel={() => setSearching(null)}
                        />
                      )}
                    </li>
                  );
                })}
              </ul>
              {have ? (
                <p className="mt-4 text-sm" role="status">
                  You already have {have.title} at this budget.{" "}
                  <Link href={`${base}/${have.slug}`} className="font-semibold text-action hover:underline">
                    Open it
                  </Link>
                </p>
              ) : (
                <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
                  <button type="button" disabled={locked || !!busy || picked.length === 0} onClick={apply} className={btn("quiet")}>
                    {copies ? "Save as an upgraded copy" : "Update this deck"}
                  </button>
                  {busy === "applying" ? (
                    <Working className="text-sm">Making {picked.length === 1 ? "the swap" : `${picked.length} swaps`}</Working>
                  ) : (
                    <span className="text-sm text-ink-muted">
                      {picked.length} {picked.length === 1 ? "swap" : "swaps"}
                      {spend > 0 && (
                        <>
                          , <Num>{money(spend)}</Num> to buy
                        </>
                      )}
                      . {copies ? "This deck stays as it is." : "The version before is kept."}
                    </span>
                  )}
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
