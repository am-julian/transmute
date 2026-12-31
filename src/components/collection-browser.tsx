"use client";

import { useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { Popover } from "@base-ui/react/popover";
import { SlidersHorizontal, X } from "lucide-react";
import { cn } from "cn";
import { Dialog, DialogContent, DialogHeader, DialogTitle, useBackToClose } from "@/components/ui/dialog";
import { ManaCost, ManaPips, ManaText } from "@/components/mana";
import { Locked, useWhose } from "@/components/locked";
import { Thumb, btn } from "@/components/brew-ui";
import { BuyLinks } from "@/components/card-zoom";
import type { Color } from "@/lib/types";

/** One ManaBox row: a printing + finish + binder, with how many copies of it. */
type Row = {
  key: string;
  scryfallId: string;
  name: string;
  set: string;
  setName: string;
  collectorNumber: string;
  foil: string;
  rarity: string;
  quantity: number;
  binder: string;
  manaCost: string;
  cmc: number;
  typeLine: string;
  oracleText: string;
  colorIdentity: Color[];
  image: string | null;
  imageLarge: string | null;
  priceUsd: number | null;
  /** The cheapest paper printing of the card, owned or not (null before a re-index). */
  cheapestUsd?: number | null;
  purchasePrice: number | null;
};

/** One card, however many printings and copies of it are in the export. */
type Card = {
  name: string;
  top: Row; // the most valuable printing: its image and price represent the card
  rows: Row[];
  copies: number;
  /** The cheapest printing anywhere: what the card costs to get. */
  price: number | null;
  /** More than one price exists (printings, foils), so the price reads "From". */
  from: boolean;
  foil: boolean;
  rarities: Set<string>;
  search: string;
};

type Stats = {
  rows: number;
  unique: number;
  copies: number;
  unresolved: number;
  marketValue: number;
  purchaseValue: number;
  rarities: { rarity: string; count: number }[];
};

type Bootstrap = { sourceLabel: string; stats: Stats; cards: Row[] };

const TYPES = ["Creature", "Instant", "Sorcery", "Artifact", "Enchantment", "Planeswalker", "Land", "Battle"];
const COLORS: (Color | "C")[] = ["W", "U", "B", "R", "G", "C"];
// Price stops for the range: fine-grained where most cards sit, coarse at the top. The last stop means "and up".
const PRICE_STOPS = [0, 0.25, 0.5, 1, 2, 3, 5, 10, 20, 30, 50, 75, 100, 150, Infinity];
const CMC_MAX = 10; // the top stop means "10 or more"
const SORTS = {
  price: { label: "Price, high to low", fn: (a: Card, b: Card) => (b.price ?? -1) - (a.price ?? -1) || a.name.localeCompare(b.name) },
  priceAsc: { label: "Price, low to high", fn: (a: Card, b: Card) => (a.price ?? Infinity) - (b.price ?? Infinity) || a.name.localeCompare(b.name) },
  copies: { label: "Most copies", fn: (a: Card, b: Card) => b.copies - a.copies || (b.price ?? -1) - (a.price ?? -1) },
  name: { label: "Name", fn: (a: Card, b: Card) => a.name.localeCompare(b.name) },
  cmc: { label: "Mana value", fn: (a: Card, b: Card) => a.top.cmc - b.top.cmc || a.name.localeCompare(b.name) },
} as const;
type SortKey = keyof typeof SORTS;
const PAGE = 48;
const COLOR_NAME: Record<string, string> = { W: "White", U: "Blue", B: "Black", R: "Red", G: "Green", C: "Colorless" };

const usd = (v: number, digits = 2) => v.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: digits, minimumFractionDigits: digits });
const priceText = (c: Card) => (c.price == null ? "—" : `${c.from ? "From " : ""}${usd(c.price)}`);
const priceLabel = (i: number) => (PRICE_STOPS[i] === Infinity ? "any" : PRICE_STOPS[i] < 1 && PRICE_STOPS[i] > 0 ? `${PRICE_STOPS[i] * 100}¢` : `$${PRICE_STOPS[i]}`);

function group(rows: Row[]): Card[] {
  const by = new Map<string, Row[]>();
  for (const r of rows) by.set(r.name, [...(by.get(r.name) ?? []), r]);
  return [...by.entries()].map(([name, rs]) => {
    const sorted = [...rs].sort((a, b) => (b.priceUsd ?? -1) - (a.priceUsd ?? -1));
    const top = sorted[0];
    const prices = [...rs.map((r) => r.priceUsd), top.cheapestUsd].filter((p): p is number => p != null);
    const price = prices.length ? Math.min(...prices) : null;
    return {
      name,
      top,
      rows: sorted,
      copies: rs.reduce((s, r) => s + r.quantity, 0),
      price,
      from: new Set(prices).size > 1,
      foil: rs.some((r) => r.foil !== "normal"),
      rarities: new Set(rs.map((r) => r.rarity)),
      search: `${name} ${top.typeLine} ${top.oracleText}`.toLowerCase(),
    };
  });
}

const PHONE = "(max-width: 639px)";
/** Under Tailwind's sm, where a popover gives way to a sheet. */
function usePhone() {
  return useSyncExternalStore(
    (changed) => {
      const m = window.matchMedia(PHONE);
      m.addEventListener("change", changed);
      return () => m.removeEventListener("change", changed);
    },
    () => window.matchMedia(PHONE).matches,
    () => false,
  );
}

/** The Filters button, with what it opens: a popover on a computer, a sheet from the bottom on a phone. */
function Filters({ phone, count, children }: { phone: boolean; count: number; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  // Turning a phone on its side swaps the sheet for the popover: close it then, and take its Back entry with it.
  const close = useBackToClose(open && phone, () => setOpen(false), true);
  const [was, setWas] = useState(phone);
  if (was !== phone) {
    setWas(phone);
    setOpen(false);
  }
  const look = cn(btn("quiet", "sm"), "h-11! shrink-0 gap-2 sm:h-10!");
  const inside = (
    <>
      <SlidersHorizontal className="size-4" aria-hidden />
      Filters
      {count > 0 && <span className="tm-mono">{count}</span>}
    </>
  );
  const fields = <div className="flex flex-col gap-5">{children}</div>;
  if (phone)
    return (
      <>
        <button type="button" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(true)} className={look}>
          {inside}
        </button>
        <Dialog open={open} onOpenChange={(o) => !o && close()}>
          <DialogContent>
            <DialogHeader className="mb-5">
              <DialogTitle className="tm-h3">Filters</DialogTitle>
            </DialogHeader>
            {fields}
            <button type="button" onClick={close} className={cn(btn("primary"), "mt-6 w-full")}>
              Show cards
            </button>
          </DialogContent>
        </Dialog>
      </>
    );
  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger className={look}>{inside}</Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner align="end" sideOffset={8} collisionPadding={16} className="z-50">
          <Popover.Popup aria-label="Filters" className="w-[340px] rounded-lg border border-border-strong bg-popover p-5 text-popover-foreground outline-none">
            {fields}
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}

function CollectionSkeleton() {
  return (
    <div className="space-y-6 sm:space-y-8" aria-busy role="status" aria-label="Loading the collection">
      <div>
        <div className="tm-skel h-8 w-3/4 max-w-md sm:h-11" />
        <div className="mt-3 flex gap-8 sm:mt-6 sm:gap-10">
          {[0, 1, 2].map((i) => (
            <div key={i} className="tm-skel h-11 w-20 sm:h-13 sm:w-28" />
          ))}
        </div>
      </div>
      <div className="tm-skel h-11 sm:h-10" />
      <div className="grid grid-cols-2 gap-x-5 gap-y-8 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5">
        {Array.from({ length: 10 }, (_, i) => (
          <div key={i} className="tm-skel aspect-[488/680] rounded-lg" />
        ))}
      </div>
    </div>
  );
}

export function CollectionBrowser() {
  const whose = useWhose();
  const phone = usePhone();
  const [data, setData] = useState<Bootstrap | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [colors, setColors] = useState<string[]>([]);
  const [type, setType] = useState("Any");
  const [rarity, setRarity] = useState("Any");
  const [cmc, setCmc] = useState<[number, number]>([0, CMC_MAX]);
  const [price, setPrice] = useState<[number, number]>([0, PRICE_STOPS.length - 1]);
  const [foilOnly, setFoilOnly] = useState(false);
  const [sort, setSort] = useState<SortKey>("price");
  const [visible, setVisible] = useState(PAGE);
  const [selected, setSelected] = useState<Card | null>(null);
  const closeCard = useBackToClose(!!selected, () => setSelected(null));
  const [uploading, setUploading] = useState(false);
  const [uploadNote, setUploadNote] = useState<{ text: string; error: boolean } | null>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  const [cols, setCols] = useState(4);

  async function load() {
    const response = await fetch("/api/bootstrap");
    const body = await response.json();
    if (!response.ok) {
      setError(body.error ?? "The collection could not be loaded.");
      return;
    }
    setData(body);
    setError(null);
  }

  useEffect(() => {
    load().catch(() => setError("The collection could not be loaded."));
  }, []);

  // Pages always end on a full row: read the grid's live column count.
  useLayoutEffect(() => {
    const el = gridRef.current;
    if (!el) return;
    const read = () => setCols(getComputedStyle(el).gridTemplateColumns.split(" ").filter(Boolean).length || 1);
    read();
    const ro = new ResizeObserver(read);
    ro.observe(el);
    return () => ro.disconnect();
  }, [data]);

  const cards = useMemo(() => (data ? group(data.cards) : []), [data]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const [pLo, pHi] = [PRICE_STOPS[price[0]], PRICE_STOPS[price[1]]];
    return cards
      .filter((card) => {
        const t = card.top;
        if (q && !card.search.includes(q)) return false;
        if (colors.length) {
          if (t.colorIdentity.length === 0) {
            if (!colors.includes("C")) return false;
          } else if (!t.colorIdentity.every((color) => colors.includes(color))) {
            return false;
          }
        }
        if (type !== "Any" && !t.typeLine.includes(type)) return false;
        if (rarity !== "Any" && !card.rarities.has(rarity)) return false;
        if (t.cmc < cmc[0] || (cmc[1] < CMC_MAX && t.cmc > cmc[1])) return false;
        const p = card.price ?? 0;
        if (p < pLo || p > pHi) return false;
        if (foilOnly && !card.foil) return false;
        return true;
      })
      .sort(SORTS[sort].fn);
  }, [cards, query, colors, type, rarity, cmc, price, foilOnly, sort]);

  async function onUpload(file: File) {
    setUploading(true);
    setUploadNote(null);
    try {
      const text = await file.text();
      const response = await fetch("/api/collection", { method: "POST", body: text });
      const body = await response.json();
      if (!response.ok) throw new Error(body.error ?? "Upload failed.");
      setUploadNote({ text: `Loaded ${body.cards} cards.`, error: false });
      setVisible(PAGE);
      await load();
    } catch (err) {
      setUploadNote({ text: err instanceof Error ? err.message : "Upload failed.", error: true });
    } finally {
      setUploading(false);
    }
  }

  if (error) {
    return (
      <div className="rounded-lg border border-destructive/40 bg-surface p-8">
        <h1 className="tm-h1">The binder didn&apos;t open</h1>
        <p className="mt-2 max-w-xl text-ink-muted">{error}</p>
      </div>
    );
  }
  if (!data) return <CollectionSkeleton />;

  const page = (fn: () => void) => () => {
    fn();
    setVisible(PAGE);
  };
  const cap = (x: string) => (x ? x[0].toUpperCase() + x.slice(1) : "Unknown");
  const span = ([lo, hi]: [number, number], max: number, f: (i: number) => string) => (hi === max ? `${f(lo)} or more` : lo === 0 ? `up to ${f(hi)}` : lo === hi ? f(lo) : `${f(lo)} to ${f(hi)}`);
  // One entry for each filter in use: the number on the button and the chips under it.
  const active: { label: string; clear: () => void }[] = [
    ...colors.map((c) => ({ label: COLOR_NAME[c], clear: () => setColors((all) => all.filter((x) => x !== c)) })),
    ...(type !== "Any" ? [{ label: type, clear: () => setType("Any") }] : []),
    ...(rarity !== "Any" ? [{ label: cap(rarity), clear: () => setRarity("Any") }] : []),
    ...(cmc[0] > 0 || cmc[1] < CMC_MAX ? [{ label: `Mana value ${span(cmc, CMC_MAX, String)}`, clear: () => setCmc([0, CMC_MAX]) }] : []),
    ...(price[0] > 0 || price[1] < PRICE_STOPS.length - 1 ? [{ label: `Price ${span(price, PRICE_STOPS.length - 1, priceLabel)}`, clear: () => setPrice([0, PRICE_STOPS.length - 1]) }] : []),
    ...(foilOnly ? [{ label: "Foil", clear: () => setFoilOnly(false) }] : []),
  ];
  const clearAll = page(() => active.forEach((f) => f.clear()));
  const shown = Math.min(filtered.length, Math.ceil(visible / cols) * cols);

  return (
    <div className="space-y-6 sm:space-y-8">
      {/* ---- Header: the totals ---- */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="tm-h2 sm:tm-h1">What&apos;s in {whose} binders</h1>
          <dl className="mt-3 flex flex-wrap gap-x-8 gap-y-3 sm:mt-6 sm:gap-x-10">
            {(
              [
                ["Cards", data.stats.unique.toLocaleString(), undefined],
                ["Copies", data.stats.copies.toLocaleString(), undefined],
                ["Market value", usd(data.stats.marketValue, 0), data.stats.purchaseValue > 0 ? `${usd(data.stats.purchaseValue, 0)} recorded cost` : undefined],
              ] as const
            ).map(([label, value, title]) => (
              <div key={label} title={title}>
                <dt className="text-xs font-semibold tracking-wide text-ink-muted uppercase">{label}</dt>
                <dd className="tm-figure text-ink sm:mt-1">{value}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-2 text-xs text-ink-muted">Prices are TCGplayer market prices from Scryfall.</p>
          {data.stats.unresolved > 0 && (
            <p className="mt-1 text-sm text-caution">{data.stats.unresolved} rows in the export didn&apos;t match a Scryfall card.</p>
          )}
        </div>
        <Locked>
        <label className="cursor-pointer">
          <input
            type="file"
            accept=".csv,text/csv"
            title="A ManaBox CSV export"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) onUpload(file);
            }}
          />
          <span className={btn("quiet", "sm")}>{uploading ? "Reading…" : "Upload collection"}</span>
        </label>
        </Locked>
      </div>
      {uploadNote && (
        <p role={uploadNote.error ? "alert" : "status"} className={cn("text-sm", uploadNote.error ? "text-destructive" : "text-ink-muted")}>
          {uploadNote.text}
        </p>
      )}

      {/* ---- Search, sort and filters, in one row ---- */}
      <div className="space-y-3">
        <div className="flex items-center gap-2">
          <input
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setVisible(PAGE);
            }}
            placeholder={phone ? "Search" : "Search name or rules text"}
            aria-label="Search name or rules text"
            className="h-11 min-w-0 flex-1 rounded-md border border-border-strong bg-surface px-3 sm:h-10"
          />
          <select
            aria-label="Sort"
            value={sort}
            onChange={(e) => setSort(e.target.value as SortKey)}
            className="h-11 w-[7.5rem] shrink-0 rounded-md border border-border-strong bg-surface px-2 text-sm text-ellipsis sm:h-10 sm:w-auto"
          >
            {Object.entries(SORTS).map(([k, v]) => (
              <option key={k} value={k}>
                {v.label}
              </option>
            ))}
          </select>
          <Filters phone={phone} count={active.length}>
          <div>
            <span className="mb-1.5 block text-xs font-semibold text-ink-muted">Color identity</span>
            <span className="flex gap-1">
              {COLORS.map((color) => {
                const on = colors.includes(color);
                return (
                  <button
                    key={color}
                    type="button"
                    aria-pressed={on}
                    title={COLOR_NAME[color]}
                    aria-label={COLOR_NAME[color]}
                    onClick={page(() => setColors(on ? colors.filter((c) => c !== color) : [...colors, color]))}
                    className={cn(
                      "grid size-11 place-items-center rounded-full sm:size-9 border transition-colors",
                      on ? "border-action bg-violet-tint" : "border-border-strong opacity-60 hover:opacity-100",
                    )}
                  >
                    <ManaPips colors={[color]} />
                  </button>
                );
              })}
            </span>
          </div>
          <Select label="Type" value={type} onChange={(v) => page(() => setType(v))()} options={["Any", ...TYPES].map((t) => [t, t])} />
          <Select
            label="Rarity"
            value={rarity}
            onChange={(v) => page(() => setRarity(v))()}
            options={["Any", ...data.stats.rarities.map((r) => r.rarity)].map((r) => [r, r === "Any" || !r ? r || "Unknown" : r[0].toUpperCase() + r.slice(1)])}
          />
          <Range
            label="Mana value"
            max={CMC_MAX}
            value={cmc}
            onChange={(v) => page(() => setCmc(v))()}
            format={(i) => (i === CMC_MAX ? `${CMC_MAX}+` : String(i))}
          />
          <Range label="Price" max={PRICE_STOPS.length - 1} value={price} onChange={(v) => page(() => setPrice(v))()} format={priceLabel} />
          <button
            type="button"
            aria-pressed={foilOnly}
            onClick={page(() => setFoilOnly((v) => !v))}
            className={cn("tm-chip h-11 w-fit sm:h-9", foilOnly && "border-action")}
          >
            Foil
          </button>
          </Filters>
        </div>
        {active.length > 0 && (
          <ul className="flex flex-wrap items-center gap-2" aria-label="Filters in use">
            {active.map((f) => (
              <li key={f.label}>
                <button type="button" aria-label={`Remove filter: ${f.label}`} onClick={page(f.clear)} className="tm-chip h-9 gap-1.5 sm:h-8">
                  {f.label}
                  <X className="size-3.5" aria-hidden />
                </button>
              </li>
            ))}
            <li>
              <button type="button" onClick={clearAll} className={cn(btn("link", "sm"), "px-1")}>
                Clear all
              </button>
            </li>
          </ul>
        )}
      </div>

      <div>
        <div className="mb-3 text-sm text-ink-muted sm:mb-5">
          <span>
            <span className="tm-mono text-ink">{filtered.length.toLocaleString()}</span> {filtered.length === 1 ? "card" : "cards"}
          </span>
        </div>
        {filtered.length === 0 ? (
          <div className="tm-empty rounded-lg border border-dashed border-border-strong p-10 text-center text-ink-muted">
            Nothing in {whose} binders matches those filters.
          </div>
        ) : null}
        <div ref={gridRef} className="grid grid-cols-2 gap-x-5 gap-y-8 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5">
          {filtered.slice(0, shown).map((card) => (
            <button key={card.name} type="button" onClick={() => setSelected(card)} className="group min-w-0 text-left">
              <span className={cn("relative block overflow-hidden rounded-lg border", card.foil ? "border-violet-arcane" : "border-hairline")}>
                <Thumb
                  card={{ name: card.name, image: card.top.image }}
                  className="w-full rounded-none border-0 transition duration-300 group-hover:scale-[1.02]"
                />
                {card.copies > 1 && (
                  <span className="tm-mono absolute top-2 right-2 rounded-full bg-black/75 px-2 py-0.5 text-xs font-semibold text-white">
                    ×{card.copies}
                  </span>
                )}
              </span>
              <span className="mt-3 block truncate text-sm font-semibold">{card.name}</span>
              <span className="mt-1.5 flex items-center justify-between gap-2 text-xs text-ink-muted">
                <ManaPips colors={card.top.colorIdentity} />
                <span className="tm-mono text-ink">{priceText(card)}</span>
              </span>
            </button>
          ))}
        </div>
        {shown < filtered.length && (
          <div className="mt-8 flex flex-col items-center gap-2">
            <button type="button" onClick={() => setVisible(shown + PAGE)} className={btn("quiet", "sm")}>
              Show more
            </button>
            <span className="text-xs text-ink-muted">
              <span className="tm-mono">{shown.toLocaleString()}</span> of <span className="tm-mono">{filtered.length.toLocaleString()}</span>
            </span>
          </div>
        )}
      </div>

      <Dialog open={Boolean(selected)} onOpenChange={(open) => !open && closeCard()}>
        <DialogContent className="sm:max-w-3xl">
          {selected && (
            <div className="grid gap-6 sm:grid-cols-[240px_1fr]">
              <div className="mx-auto w-full max-w-[220px] sm:max-w-none">
                <Thumb
                  card={{ name: selected.name, image: selected.top.imageLarge || selected.top.image }}
                  className="w-full rounded-xl shadow-[var(--glow-reveal)]"
                />
              </div>
              <div className="min-w-0">
                <p className="tm-eyebrow">In {whose} binders</p>
                <DialogHeader className="mt-1">
                  <DialogTitle className="tm-h2">{selected.name}</DialogTitle>
                </DialogHeader>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <ManaCost cost={selected.top.manaCost} />
                  <span className="text-sm text-ink-muted">{selected.top.typeLine}</span>
                </div>
                <div className="mt-4 rounded-lg bg-surface-alt p-4 text-sm leading-6 whitespace-pre-wrap">
                  {selected.top.oracleText ? <ManaText text={selected.top.oracleText} /> : "No rules text on this printing."}
                </div>

                <div className="mt-6 flex items-baseline justify-between gap-3">
                  <h3 className="tm-h3">
                    <span className="tm-mono">{selected.copies}</span> {selected.copies === 1 ? "copy" : "copies"}
                  </h3>
                  {selected.rows.length > 1 && (
                    <span className="text-sm text-ink-muted">
                      <span className="tm-mono">{selected.rows.length}</span> printings
                    </span>
                  )}
                </div>
                <ul className="mt-2 divide-y divide-hairline rounded-lg border border-hairline">
                  {selected.rows.map((r) => (
                    <li key={r.key} className="grid grid-cols-[2.25rem_minmax(0,1fr)_auto] items-center gap-x-3 px-3 py-2.5 text-sm">
                      <span className="tm-mono text-ink-muted">×{r.quantity}</span>
                      <span className="min-w-0">
                        <span className="flex min-w-0 items-center gap-2">
                          <span title={r.setName || undefined} className="tm-mono truncate font-semibold">{(r.set ?? "").toUpperCase()} {r.collectorNumber}</span>
                          {r.foil !== "normal" && (
                            <span className="shrink-0 rounded-full bg-violet-tint px-2 py-0.5 text-xs font-semibold text-action">Foil</span>
                          )}
                        </span>
                        <span className="mt-0.5 block truncate text-xs text-ink-muted">
                          {r.rarity && r.rarity[0].toUpperCase() + r.rarity.slice(1)}
                          {r.binder && <> · {r.binder}</>}
                        </span>
                      </span>
                      <span className="text-right">
                        <span className="tm-mono block">{r.priceUsd != null ? usd(r.priceUsd) : "—"}</span>
                        {!!r.purchasePrice && <span className="tm-mono block text-xs text-ink-muted">paid {usd(r.purchasePrice)}</span>}
                      </span>
                    </li>
                  ))}
                </ul>

                <h3 className="mt-6 tm-h3">Buy and sell</h3>
                <div className="mt-2">
                  <BuyLinks name={selected.name} price={selected.price != null ? priceText(selected) : null} />
                </div>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}

function Select({
  label,
  value,
  onChange,
  options,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: (readonly [string, string])[] | [string, string][];
}) {
  return (
    <label className="text-sm">
      <span className="mb-1.5 block text-xs font-semibold text-ink-muted">{label}</span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-11 w-full rounded-md border border-border-strong bg-surface px-2 text-sm sm:h-9"
      >
        {options.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Two-thumb range over integer stops 0..max. */
function Range({
  label,
  max,
  value,
  onChange,
  format,
}: {
  label: string;
  max: number;
  value: [number, number];
  onChange: (v: [number, number]) => void;
  format: (i: number) => string;
}) {
  const [lo, hi] = value;
  return (
    <div className="w-full text-sm">
      <span className="mb-1.5 flex items-baseline gap-1.5 text-xs font-semibold text-ink-muted">
        {label}
        <span className={cn("font-normal", lo === 0 && hi === max ? "text-ink-muted" : "tm-mono text-ink")}>
          {lo === 0 && hi === max ? "Any" : `${format(lo)} – ${format(hi)}`}
        </span>
      </span>
      <div className="tm-dual">
        <span className="track" />
        <span className="fill" style={{ left: `${(lo / max) * 100}%`, right: `${100 - (hi / max) * 100}%` }} />
        <input
          type="range"
          min={0}
          max={max}
          value={lo}
          aria-label={`${label} minimum`}
          onChange={(e) => onChange([Math.min(Number(e.target.value), hi), hi])}
        />
        <input
          type="range"
          min={0}
          max={max}
          value={hi}
          aria-label={`${label} maximum`}
          onChange={(e) => onChange([lo, Math.max(Number(e.target.value), lo)])}
        />
      </div>
    </div>
  );
}
