"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ListFilter } from "lucide-react";
import { ImportDeck } from "@/components/import-deck";
import { Locked, useGuest, useReadOnly, useWhose } from "@/components/locked";
import { type Bracket, BracketMini, brew, btn, money, Pips, Thumb } from "@/components/brew-ui";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

type DeckLite = {
  slug: string;
  commander: { name: string; image: string | null };
  theme_label: string | null;
  colors: string;
  spend: number;
  budget?: number | null;
  build?: "free" | "finish" | "imported";
  playstyle_label?: string | null;
  /** The playgroup rater who built it (their sign-in id); absent for the owner's own. */
  creator?: string | null;
  bracket?: Bracket | null;
  rating?: number | null;
  version?: number | null;
  /** The deck's name (people can rename it), whether it's a base, an upgrade or an import, and an upgrade's base. */
  title?: string | null;
  deck_type?: "base" | "upgrade" | "import";
  parent?: string | null;
};
/** Every saved build of one commander, newest first. */
type Group = { name: string; lead: DeckLite; decks: DeckLite[]; order: number };

const SORTS = { bracket: "Estimated bracket", name: "Name" } as const;
type Sort = keyof typeof SORTS;
const BUILD_ORDER = { free: 0, finish: 1, imported: 2 } as const;

function buildLabel(d: DeckLite, n: number) {
  const v = d.version && d.version > 1 ? ` #${d.version}` : "";
  if (d.build === "imported") return n > 1 ? `imported list ${n}` : "imported list";
  if (d.build === "finish") return `${money(d.budget ?? 100)} upgrade${v}`;
  return `free build${v}`;
}

function group(decks: DeckLite[]): Group[] {
  const by = new Map<string, Group>();
  decks.forEach((d, i) => {
    const g = by.get(d.commander.name) ?? { name: d.commander.name, lead: d, decks: [], order: i };
    g.decks.push(d);
    by.set(d.commander.name, g);
  });
  // Each base deck with its upgrades under it (cheapest first), then imports.
  const family = (d: DeckLite) => (d.deck_type === "upgrade" && d.parent ? d.parent : d.slug);
  const base = (d: DeckLite) => g0.get(family(d));
  const g0 = new Map(decks.map((d) => [d.slug, d]));
  for (const g of by.values())
    g.decks.sort(
      (a, b) =>
        BUILD_ORDER[(base(a) ?? a).build ?? "free"] - BUILD_ORDER[(base(b) ?? b).build ?? "free"] ||
        ((base(a) ?? a).version ?? 1) - ((base(b) ?? b).version ?? 1) ||
        family(a).localeCompare(family(b)) ||
        BUILD_ORDER[a.build ?? "free"] - BUILD_ORDER[b.build ?? "free"] ||
        (a.budget ?? 100) - (b.budget ?? 100),
    );
  return [...by.values()];
}

const best = (g: Group, f: (d: DeckLite) => number | null | undefined) => Math.max(...g.decks.map((d) => f(d) ?? -1));

/** For sorting: the bracket, and within it the end the deck leans to. */
const strength = (d: DeckLite) => (d.bracket ? d.bracket.low + (d.bracket.lean === "high" ? 0.3 : d.bracket.lean === "low" ? -0.3 : 0) : null);

export function DecksPage() {
  const whose = useWhose();
  const readOnly = useReadOnly();
  const guest = useGuest(); // the public demo: this page is the showcase, the owner's sim-checked builds
  const [decks, setDecks] = useState<DeckLite[] | null>(null);
  const [evalActive, setEvalActive] = useState(false);
  const [sort, setSort] = useState<Sort | null>(guest ? "name" : null); // null: newest first, the order they come in;
  const [importing, setImporting] = useState(false);
  const [owner, setOwner] = useState<string | null>(null);

  useEffect(() => {
    brew<{ decks: DeckLite[]; eval_active?: boolean }>("decks", guest ? { showcase: true } : {})
      .then((r) => {
        setDecks(r.decks);
        setEvalActive(!!r.eval_active);
      })
      .catch(() => setDecks([]));
    if (guest) return;
    fetch("/api/collections")
      .then((r) => (r.ok ? r.json() : null))
      .then((s: { collections: { id: string; label: string }[]; current: string } | null) =>
        setOwner(s?.collections.find((c) => c.id === s.current)?.label ?? null),
      )
      .catch(() => {});
  }, [guest]);

  // An eval round hides scores so its raters score blind; the server never sets it for a guest (op "decks" in pipeline/api.py).
  const showScores = !evalActive;
  const groups = decks ? group(decks) : [];
  const sorted =
    !sort
      ? groups
      : [...groups].sort((a, b) =>
          (sort === "bracket" ? best(b, strength) - best(a, strength) : 0) || a.name.localeCompare(b.name),
        );
  const sorts = (Object.keys(SORTS) as Sort[]).filter((k) => showScores || k !== "bracket");

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="tm-h1">{guest ? "Showcase" : readOnly ? "Sample decks" : "Decks"}</h1>
          <p className="mt-2 text-ink-muted">
            {guest ? (
              "Sample decks built from a real MTG collection, tested in simulated games against precons."
            ) : readOnly ? `Built from ${owner ? `${owner}’s` : "the owner’s"} collection.` : "Every deck you’ve transmuted or imported."}
          </p>
        </div>
        {!guest && <Locked>
          <button type="button" aria-expanded={importing} onClick={() => setImporting((o) => !o)} className={btn("quiet")}>
            Import deck
          </button>
        </Locked>}
      </div>
      {importing && !readOnly && <ImportDeck onClose={() => setImporting(false)} />}

      {decks?.length === 0 && (
        <div className="tm-empty">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/brand/transmute-mark-violet.svg" alt="" className="mx-auto size-10" />
          <h3>The deck was in there all along.</h3>
          <p>
            <Link href="/" className="font-semibold text-action hover:underline">
              Name a commander
            </Link>{" "}
            and every deck you transmute lands here.
          </p>
        </div>
      )}
      {!decks && (
        <div className="overflow-hidden rounded-lg border border-hairline bg-surface" aria-busy>
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="flex items-center gap-4 border-b border-hairline px-6 py-4 last:border-b-0">
              <div className="tm-skel aspect-[488/680] w-11 rounded-md" />
              <div className="flex-1 space-y-2">
                <div className="tm-skel h-4 w-1/3" />
                <div className="tm-skel h-3 w-1/5" />
              </div>
            </div>
          ))}
        </div>
      )}

      {!!decks?.length && (
        // One grid for every row, so the commanders' column is as wide as the longest of them and the builds start beside it.
        <div className="overflow-hidden rounded-lg border border-hairline bg-surface sm:grid sm:grid-cols-[fit-content(50%)_minmax(0,1fr)_auto]">
          {/* Title row: column names, and the sort */}
          <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-4 border-b border-hairline bg-surface-alt/60 px-4 py-2 text-xs font-semibold tracking-wide text-ink-muted uppercase sm:col-span-3 sm:grid-cols-subgrid sm:gap-x-10 sm:px-6">
            <span>
              Commander <span className="tm-mono font-normal normal-case">({groups.length})</span>
            </span>
            <span className="hidden sm:block">Builds</span>
            <DropdownMenu>
              <DropdownMenuTrigger
                aria-label={sort ? `Sort decks: ${SORTS[sort]}` : "Sort decks"}
                title={sort ? `Sort: ${SORTS[sort]}` : "Sort"}
                className="-my-1 flex min-h-11 items-center gap-1.5 justify-self-end rounded-md px-1.5 sm:min-h-9 text-ink-muted normal-case transition-colors hover:bg-surface hover:text-ink"
              >
                <span className="text-xs font-semibold">{sort ? SORTS[sort] : "Sort"}</span>
                <ListFilter className="size-4" />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-44">
                <DropdownMenuRadioGroup value={sort ?? ""} onValueChange={(v) => setSort(v as Sort)}>
                  {sorts.map((k) => (
                    <DropdownMenuRadioItem key={k} value={k} closeOnClick>
                      {SORTS[k]}
                    </DropdownMenuRadioItem>
                  ))}
                </DropdownMenuRadioGroup>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>

          {sorted.map((g) => {
            const labels = g.decks.map((d, i) => buildLabel(d, g.decks.slice(0, i + 1).filter((x) => x.build === "imported").length));
            // Two builds of the same kind (a playstyle version beside the default): say which is which.
            const base = [...labels];
            base.forEach((l, i) => {
              if (base.filter((x) => x === l).length > 1) labels[i] = `${l} · ${g.decks[i].playstyle_label ?? "default"}`;
            });
            const short = g.name.split(",")[0];
            const style = g.lead.playstyle_label ?? g.lead.theme_label;
            return (
              <div
                key={g.name}
                className="grid grid-cols-1 items-center gap-x-4 gap-y-3 border-b border-hairline px-4 py-4 last:border-b-0 sm:col-span-3 sm:grid-cols-subgrid sm:gap-x-10 sm:px-6"
              >
                {/* The commander isn't a link: each build below is, so it's clear which one opens. */}
                <div className="flex min-w-0 items-center gap-4">
                  <Thumb card={g.lead.commander} className="w-11 shrink-0 rounded-md" />
                  <span className="min-w-0">
                    <span className="flex items-center gap-2">
                      <span className="truncate font-semibold">{g.name}</span>
                      <Pips ci={g.lead.colors} />
                    </span>
                    {style && <span className="block truncate text-sm text-ink-muted">{style}</span>}
                  </span>
                </div>

                <ul className="space-y-1 sm:col-span-2">
                  {g.decks.map((d, i) => (
                    <li key={d.slug} className="flex flex-wrap items-baseline gap-x-3">
                      <Link
                        href={`${guest ? "/showcase" : "/decks"}/${d.slug}`}
                        title={d.spend > 0 ? `${money(d.spend)} to buy` : `Every card in ${whose} binders`}
                        className="font-semibold text-action underline-offset-2 hover:underline max-sm:py-2.5"
                      >
                        {d.title ?? `${short} ${labels[i]}`}
                      </Link>
                      {showScores && d.bracket && <BracketMini bracket={d.bracket} />}
                      {d.rating ? <span className="text-sm text-action" aria-label={`Rated ${d.rating} of 5`}>{"★".repeat(d.rating)}</span> : null}
                      {d.creator && <span className="text-xs text-ink-muted">by {d.creator}</span>}
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
