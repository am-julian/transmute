"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { cn } from "cn";
import { ManaCost, ManaPips } from "@/components/mana";
import { useCardZoom } from "@/components/card-zoom";
import { trackOp } from "@/lib/analytics";

export type PCard = {
  oid: string;
  name: string;
  ci: string;
  type: string;
  cost: string;
  cmc: number;
  rank: number | null;
  usd: number | null;
  image: string | null;
  owned: boolean;
  binders: string[];
  set: string;
  number: string;
  roles: string[];
  role?: string | null;
  reason?: string;
  buy?: boolean;
  note?: string;
  replaces?: string;
  /** Upgrade swaps: deck score points this card adds over the one it replaces. */
  gain?: number;
  qty?: number;
  steps?: number[];
  impact?: number;
  /** One line on why it's in the deck: plan steps it serves, staple jobs, where it came from. */
  why?: string;
};

/** Becomes true once the element scrolls into view (at once with reduced motion). Drives the story's rise-in. */
export function useReveal<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches || !("IntersectionObserver" in window)) {
      setShown(true);
      return;
    }
    const io = new IntersectionObserver(
      ([e]) => {
        if (e.isIntersecting) {
          setShown(true);
          io.disconnect();
        }
      },
      { rootMargin: "0px 0px -8% 0px" },
    );
    io.observe(el);
    return () => io.disconnect();
  }, []);
  return [ref, shown] as const;
}

/** Fades and rises in as it enters the viewport. Never gates content: scrolling past is instant. */
export function Reveal({ children, className, delay = 0, id }: { children: React.ReactNode; className?: string; delay?: number; id?: string }) {
  const [ref, shown] = useReveal<HTMLDivElement>();
  return (
    <div ref={ref} id={id} className={cn("tm-rise", shown && "in", className)} style={delay ? { transitionDelay: `${delay}ms` } : undefined}>
      {children}
    </div>
  );
}

/** Whether the component is still on the page: a slow answer mustn't pull someone back who has gone elsewhere. */
export function useStillHere() {
  const on = useRef(false);
  useEffect(() => {
    on.current = true;
    return () => {
      on.current = false;
    };
  }, []);
  return useCallback(() => on.current, []);
}

export async function brew<T>(op: string, args: Record<string, unknown> = {}): Promise<T> {
  const response = await fetch("/api/brew", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    // On a showcase page a guest reads the owner's decks, not the sample collection's (src/app/api/brew/route.ts).
    body: JSON.stringify({ op, ...(window.location.pathname.startsWith("/showcase/") ? { showcase: true } : {}), ...args }),
  }).catch(() => {
    throw new BrewError("Transmute didn\u2019t answer. Check your connection and try again.");
  });
  const body = await response.json().catch(() => ({ error: "The server didn't answer. Try again." }));
  if (!response.ok || body.error) throw new BrewError(body.error ?? "Request failed.", body.suggestions);
  trackOp(op, args, body);
  return body as T;
}

/** An error from the pipeline, with anything it suggests trying instead (playstyle names). */
export class BrewError extends Error {
  suggestions: string[];
  constructor(message: string, suggestions?: unknown) {
    super(message);
    this.suggestions = Array.isArray(suggestions) ? suggestions.map(String) : [];
  }
}

export const ROLE_LABEL: Record<string, string> = {
  land: "Lands",
  ramp: "Ramp",
  draw: "Card draw",
  removal: "Targeted removal",
  wipe: "Board wipes",
  protection: "Protection",
  theme: "Theme",
  commander: "Commander",
};

export const ROLE_RULE: Record<string, string> = {
  land: "MDFCs count. Basics are free to add.",
  ramp: "Rocks, dorks, land fetch.",
  draw: "Draws 2+ or repeatedly. Cantrips don't count.",
  removal: "Spot removal and counters.",
  wipe: "Hits several things at once.",
  protection: "Hexproof, indestructible, phasing.",
};

export function money(n: number | null | undefined) {
  if (n == null) return "—";
  return n >= 100 ? `$${Math.round(n)}` : `$${n.toFixed(2)}`;
}

export function Pips({ ci, size = "sm" }: { ci: string; size?: "sm" | "md" }) {
  return <ManaPips colors={ci ? ci.split("") : []} size={size} />;
}

/** Progress bar: Arcane Violet on a surface-alt track; mint when complete. Repeats a number, never replaces it. */
export function Bar({ value, max, tone = "primary", className }: { value: number; max: number; tone?: "primary" | "warn" | "buy"; className?: string }) {
  const pct = Math.max(0, Math.min(100, (value / Math.max(max, 1)) * 100));
  const color = pct >= 100 ? "bg-mint" : tone === "warn" ? "bg-caution" : tone === "buy" ? "bg-ink-muted" : "bg-violet-arcane";
  return (
    <div className={cn("h-2 w-full overflow-hidden rounded-full bg-surface-alt", className)}>
      <div className={cn("h-full rounded-full", color)} style={{ width: `${pct}%` }} />
    </div>
  );
}

/** The lowest Commander bracket the rules allow the list, and why (pipeline/bracket.py). */
export type Bracket = {
  low: number;
  /** Wizards' name for it ("Battlecruiser"), and what its games are like. */
  name: string;
  subtitle: string;
  title: string;
  /** Which end of the bracket it may play at, by its speed. */
  lean: "high" | "low" | null;
  /** Why, in a sentence. */
  line: string;
  /** What the rules count. n is null for combos nobody has looked up yet. */
  counts: {
    label: string;
    n: number | null;
    cards?: string[];
    /** What each combo makes that never stops or wins, and its Commander Spellbook id. */
    combos?: { cards: string[]; makes: string[]; id: string | null }[];
  }[];
  /** What puts it above bracket 2, highest first. */
  reasons: { kind: "fast_mana" | "game_changers" | "combo" | "extra_turns" | "land_denial"; bracket: number; text: string; cards: string[] }[];
  combos_checked: boolean;
};

/** What a screen reader says for the row of numbers, "so far" while nobody has looked up the list's two-card combos. */
const bracketWords = (b: Bracket) => `${b.low} on a scale of 1 to 5${b.combos_checked ? "" : ", so far"}`;

/** The estimated bracket as a page's main figure: its number beside a five-part meter, its name and what it plays like. */
export function BracketScale({ bracket, className }: { bracket: Bracket; className?: string }) {
  return (
    <div className={cn("tm-bracket", className)}>
      <p className="tm-bracket-title">
        <span>Estimated bracket</span>
        <b className="tm-mono">{bracket.low}</b>
      </p>
      <div className="tm-meter" role="img" aria-label={bracketWords(bracket)}>
        {[1, 2, 3, 4, 5].map((n) => (
          <i key={n} data-on={n === bracket.low || undefined} />
        ))}
      </div>
      <p className="tm-scale-ends" aria-hidden>
        <span>Casual</span>
        <span>Strongest</span>
      </p>
      <p className="tm-bracket-names">{bracket.name}</p>
      <p className="text-sm text-ink-muted">{bracket.subtitle}</p>
    </div>
  );
}

/** The same scale on one line, for lists: "Estimated bracket" and five small numbers. */
export function BracketMini({ bracket, className }: { bracket: Bracket; className?: string }) {
  return (
    <span className={cn("tm-strength tm-bracket-mini", className)} title={`${bracket.name}. ${bracket.line}`}>
      Estimated bracket{" "}
      <span className="tm-scale" role="img" aria-label={bracketWords(bracket)}>
        {[1, 2, 3, 4, 5].map((n) => (
          <i key={n} data-on={n === bracket.low || undefined}>
            {n}
          </i>
        ))}
      </span>
      {!bracket.combos_checked && <span aria-hidden> so far</span>}
    </span>
  );
}

/** Numbers inside sentences are mono too. */
export function Num({ children }: { children: React.ReactNode }) {
  return <span className="tm-mono">{children}</span>;
}

/** Server-rendered images can fail before React attaches onError: catch those on mount. */
const checked = new WeakSet<HTMLImageElement>();
export function brokenCheck(setFailed: (v: boolean) => void) {
  return (img: HTMLImageElement | null) => {
    // decode() rejects only for a real failure; naturalWidth is 0 for a size-less SVG in Firefox, so it can't be the test.
    if (!img || checked.has(img) || !img.complete) return;
    checked.add(img);
    img.decode().catch(() => setFailed(true));
  };
}

/** Card art, or a card-shaped stand-in with the name when there's no image or it fails to load (offline, Scryfall down). */
export function Thumb({ card, className }: { card: Pick<PCard, "image" | "name">; className?: string }) {
  const [failed, setFailed] = useState(false);
  const base = "aspect-[488/680] rounded-sm border border-hairline bg-surface-alt";
  if (!card.image || failed) {
    return (
      <span role="img" aria-label={card.name} title={card.name} className={cn(base, "tm-card-fallback", className)}>
        <span className="tm-card-fallback-name">{card.name}</span>
      </span>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={card.image} alt={card.name} loading="lazy" ref={brokenCheck(setFailed)} onError={() => setFailed(true)} className={cn(base, "object-cover", className)} />
  );
}

export function CardRow({ card, right, sub }: { card: PCard; right?: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className="flex items-center gap-3 py-2">
      <ZoomThumb card={card} />
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline justify-between gap-2">
          <span className="flex min-w-0 items-center gap-2">
            <span className="truncate font-semibold">{card.name}</span>
            {card.cost && <ManaCost cost={card.cost} />}
          </span>
          <span className="tm-mono shrink-0 text-sm text-ink">{right ?? money(card.usd)}</span>
        </div>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-muted">
          {sub ?? (
            <>
              {(card.reason || card.note) && <span className="rounded-sm bg-surface-alt px-1.5 py-0.5">{card.reason || card.note}</span>}
              {card.buy ? <BuyTag /> : null}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function ZoomThumb({ card }: { card: PCard }) {
  const zoom = useCardZoom();
  return (
    <button type="button" onClick={() => zoom(card)} aria-label={`See ${card.name}`} className="w-[30px] shrink-0">
      <Thumb card={card} />
    </button>
  );
}

/** Marks a card you'd buy for the upgrade. Plain, not alarming. */
export function BuyTag() {
  return <span className="rounded-sm border border-border-strong px-1.5 py-0.5 text-xs font-semibold text-ink">To buy</span>;
}

export function Eyebrow({ children, className }: { children: React.ReactNode; className?: string }) {
  return <p className={cn("tm-eyebrow", className)}>{children}</p>;
}

/** Every button on the site, chips and card tiles aside: at most one `primary` a view, `quiet` for the rest, `link` for an
 *  action in the text, `muted` for backing out of something, `icon` for an icon alone. */
export function btn(kind: "primary" | "quiet" | "link" | "muted" | "icon" = "quiet", size: "md" | "sm" = "md") {
  if (kind === "icon") return "inline-grid size-9 shrink-0 place-items-center rounded-md text-ink-muted hover:bg-surface-alt hover:text-ink disabled:opacity-50";
  if (kind === "link" || kind === "muted")
    return cn(
      "inline-flex min-h-9 items-center text-left font-semibold underline-offset-4 disabled:cursor-default disabled:opacity-50",
      kind === "link" ? "text-action hover:underline" : "text-ink-muted hover:text-ink",
      size === "sm" && "text-sm",
    );
  return cn("tm-btn", kind === "primary" ? "tm-btn-primary" : "tm-btn-quiet", size === "sm" && "tm-btn-sm", "disabled:cursor-default disabled:opacity-50");
}

/** 1-5 rating. Clicking the current value again does nothing (ratings are a log, not a toggle). */
export function Stars({ value, onRate, label = "Rate" }: { value: number | null; onRate: (n: number) => void; label?: string }) {
  // Hovering a star previews the rating: it and every star before it light up.
  const [hover, setHover] = useState<number | null>(null);
  return (
    <span className="-my-1 inline-flex items-center" title={`${label} 1 to 5`} onMouseLeave={() => setHover(null)}>
      {[1, 2, 3, 4, 5].map((n) => (
        <button
          key={n}
          type="button"
          onClick={() => onRate(n)}
          onMouseEnter={() => setHover(n)}
          onFocus={() => setHover(n)}
          onBlur={() => setHover(null)}
          aria-label={`${label} ${n}`}
          className={cn(
            "grid size-8 place-items-center rounded-sm text-lg leading-none transition-colors duration-[160ms] sm:size-7",
            hover != null ? (n <= hover ? "text-violet-arcane" : "text-border-strong") : value != null && n <= value ? "text-action" : "text-ink-muted/80",
          )}
        >
          ★
        </button>
      ))}
    </span>
  );
}

export type Readout = {
  commander: { name: string; ci: string; image: string | null; owned: boolean; type: string; usd: number | null };
  playstyle: string | null;
  playstyle_label: string | null;
  readiness: number | null;
  /** "deck": the score of a built deck. "estimate": a quick read of the binder (playstyle lists). */
  basis: "deck" | "estimate";
  grade: string | null;
  parts?: { plan: number | null; staples: number; mana: number };
  weakest?: { label: string; part: string; fill: number; cards: number };
  why: string;
  /** The built deck's; a playstyle list's quick estimates have none. */
  bracket?: Bracket | null;
  source: "claude" | "generic" | null;
  line: string;
  /** What the playstyle is about, in a sentence. A tag or free-text playstyle has none. */
  fantasy?: string | null;
  /** A quick estimate's: how many different cards in the binder serve the plan. */
  theme_owned?: number;
  /** A built deck's: what it may cost, and two cards to show beside the commander. */
  budget?: number;
  spend?: number | null;
  showcase?: { name: string; image: string }[];
  steps: { label: string; kind: string; have: number; target: number; fill?: number }[];
  rating?: number | null;
  /** An eval round is on and this went to a rater: the server left the scores out. */
  scores_hidden?: boolean;
  /** Decks this commander already has (a single-commander readout only). */
  existing?: {
    slug: string;
    title?: string;
    build: string;
    budget: number | null;
    playstyle_label: string | null;
    score: number | null;
    grade: string | null;
    bracket?: Bracket | null;
    version: number;
    built_at: string;
    spend: number | null;
  }[];
};


export function Vote({ value, onVote }: { value: number; onVote: (v: number) => void }) {
  return (
    <span className="inline-flex gap-1">
      {[1, -1].map((v) => (
        <button
          key={v}
          type="button"
          title={v > 0 ? "More like this" : "Less like this"}
          onClick={() => onVote(value === v ? 0 : v)}
          className={cn(
            "rounded-full border px-2 py-0.5 text-xs transition-colors",
            value === v ? "border-primary bg-primary text-primary-foreground" : "border-border text-muted-foreground hover:text-foreground",
          )}
        >
          {v > 0 ? "👍" : "👎"}
        </button>
      ))}
    </span>
  );
}

/** "Free build · Goad · #2": one deck among a commander's many. */
export function deckLabel(d: { title?: string | null; build?: string | null; budget?: number | null; playstyle_label?: string | null; version?: number | null }) {
  if (d.title) return [d.title, d.playstyle_label].filter(Boolean).join(" · ");
  const kind = d.build === "imported" ? "Imported list" : d.build === "finish" ? `${money(d.budget ?? 100)} upgrade` : "Free build";
  return [kind, d.playstyle_label, d.version && d.version > 1 ? `#${d.version}` : null].filter(Boolean).join(" · ");
}

export function shortDate(iso?: string | null) {
  if (!iso) return "";
  const d = new Date(`${iso}T12:00:00`);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}
