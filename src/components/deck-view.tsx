"use client";

import { Locked, useDeckBase, useGuest, useReadOnly, useWhose } from "@/components/locked";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import { ChevronDown, Layers, LifeBuoy, Map as MapIcon, Pencil, ShoppingCart, Star } from "lucide-react";
import { cn } from "cn";
import { EvalPanel, type EvalState } from "@/components/eval";
import { ManaCost, ManaPips, ManaText } from "@/components/mana";
import { type Cut, DeckSearch, skippedLine, UpgradePanel } from "@/components/upgrade-panel";
import { replacedLine, type Replaced, UpgradeChanges } from "@/components/upgrade-changes";
import { useCardZoom, type ZoomCard } from "@/components/card-zoom";
import { ReplaceForm } from "@/components/replace-form";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { STAGES, TransmutingRow, Working, type Stage } from "@/components/transmuting";
import { isShortfall, onlyCommanderToBuy, strengths, tradeLine, upgradeRows, verdict } from "@/lib/deck";
import {
  brew,
  type Bracket,
  BracketMini,
  BracketScale,
  btn,
  deckLabel,
  Eyebrow,
  money,
  Num,
  Pips,
  Reveal,
  ROLE_LABEL,
  ROLE_RULE,
  Stars,
  Thumb,
  type PCard,
  type Readout,
  useStillHere,
} from "@/components/brew-ui";

type Variants = { list?: string; list_up?: string; scratch?: string; scratch_up?: string };
type Sibling = { slug: string; title?: string; build: string; budget: number | null; playstyle_label: string | null; score: number | null; grade: string | null; bracket?: Bracket | null; version: number; built_at: string };
type Family = { base: string | null; upgrades: { slug: string; budget: number | null; title: string }[] };
type Deck = {
  /** The deck's name: "Ghalta", "Ghalta v2", "Ghalta $100 Upgrade", "Ghalta - Imported". People can rename it. */
  title?: string;
  deck_type?: "base" | "upgrade" | "import";
  /** An upgrade's base deck. */
  parent?: string | null;
  /** This deck's base and every upgrade of it (one per budget). */
  family?: Family;
  /** The commander's other saved decks: a commander can have any number. */
  siblings?: Sibling[];
  version?: number;
  built_at?: string;
  /** Saved versions of a commander with an imported deck: the list, +$50, Transmute from scratch, +$50. */
  variants?: Variants;
  /** On a Transmute build beside the player's list: nonland cards and combos of that list it kept. */
  from_list?: { kept: number; of: number; combos: number; combos_kept: number };
  /** Whose collection it was built from, when not the owner's (a rater's own cards). */
  collection?: string;
  slug: string;
  build?: "free" | "finish" | "imported";
  playstyle?: string | null;
  playstyle_label?: string | null;
  readout?: Readout | null;
  /** The last upgrade made in place: the swaps put in and the score before. */
  optimized?: { applied: { in: string; out: string }[]; before: number | null; at: string };
  rating?: number | null;
  commander: PCard;
  theme: string;
  theme_label: string;
  colors: string;
  mode: string;
  budget: number;
  spend: number;
  total: number;
  counts: Record<string, number>;
  basics: Record<string, number>;
  cards: PCard[];
  buy_list: PCard[];
  upgrades: PCard[];
  valid: boolean;
  errors: string[];
  warnings: string[];
  moxfield: string;
  plan: Plan | null;
  score?: DeckScore;
  /** The estimated bracket, worked out as the page is read: it isn't saved in the deck. */
  bracket?: Bracket | null;
  /** An eval round is on and this went to a rater: the server left the scores out, all but the mana curve. */
  scores_hidden?: boolean;
  /** What the guarded swap pass changed after the first build: owned card in, card out, points gained. */
  swaps?: { in: string; out: string; gain: number }[];
  /** What the builder's reviewer changed in an upgrade. */
  reviewer_swaps?: { in: string; out: string }[];
  /** Pictures of the cards that `replaces` names: they aren't in the deck any more. */
  replaced_images?: Record<string, string>;
  baseline?: { score: number; grade: string; spend: number } | null;
};
type DeckScore = {
  score: number;
  grade: string;
  parts: { plan: number | null; staples: number; mana: number };
  buckets?: { key: string; label: string; part: string; fill: number; cards: number }[];
  curve: {
    lands: number;
    avg_mv: number;
    hist: number[];
    early: number;
    top: number;
    ramp?: number;
    pips: Record<string, number>;
    sources: Record<string, number>;
    want: Record<string, number>;
    types: Record<string, number>;
  };
};
type FantasyCard = PCard & { where: "deck" | "buy" | "out" };

/** The planner writes the fantasy around its ideal cards before the build picks what fits the collection and budget.
 * When the line names a card this build left out, show the game plan's line instead, so the page never promises a
 * card the deck doesn't have. */
function fantasyLine(plan: Plan): string {
  const text = plan.fantasy || plan.line || plan.summary || "";
  const missing = (plan.fantasy_cards ?? []).filter((c) => c.where === "out" && plan.fantasy?.includes(c.name.split(" // ")[0]));
  return missing.length && plan.line ? plan.line : text;
}
type Combo = { cards: string[]; how: string; missing: string[]; tiles: PCard[] };
type Step = { label: string; kind?: "enabler" | "payoff"; why: string; need?: string; win?: string; example?: string | null; have: number; target: number; cards: string[] };
type Plan = {
  summary: string;
  line?: string;
  fantasy?: string;
  fantasy_cards?: FantasyCard[];
  theme: string | null;
  score: number;
  steps: Step[];
  avoid: { label: string; cards: string[] }[];
  lessons: string[];
  drafted: string | null;
  /** A pasted deck's combos, read from its list: Upgrade never cuts a piece. */
  combos?: { cards: string[]; how: string; missing: string[] }[];
};
type FeedEntry = {
  ts: number;
  card: string;
  note: string | null;
  action: "replace" | "ban_everywhere" | "keep" | "undo" | "add";
  reply: string | null;
  cut?: string;
  added?: string[];
  /** The deck it happened in; the history is the commander's, across its decks. Older entries don't say. */
  slug?: string;
  lesson?: string | null;
};
/** What a one-card change is doing or did. thinking: the swap is made, and Claude is still reading the reason. */
type Outcome =
  | { kind: "busy"; text: string }
  | { kind: "done"; text: string; more?: string[] }
  | { kind: "failed"; card: string; reply: string }
  | { kind: "swapped"; card: string; added: string[]; thinking: boolean; reply?: string; everywhere?: boolean };
type DeckLite = Pick<Deck, "slug" | "commander" | "theme_label" | "colors" | "spend" | "valid" | "counts">;

const VEG = ["ramp", "draw", "removal", "wipe", "protection"];
// Decklist groups, Moxfield-style. A card goes in the first that its front face matches.
const TYPE_GROUPS = [
  ["Lands", "Land"],
  ["Creatures", "Creature"],
  ["Planeswalkers", "Planeswalker"],
  ["Battles", "Battle"],
  ["Instants", "Instant"],
  ["Sorceries", "Sorcery"],
  ["Artifacts", "Artifact"],
  ["Enchantments", "Enchantment"],
] as const;
const DECKLIST_ORDER = ["Creatures", "Planeswalkers", "Battles", "Instants", "Sorceries", "Artifacts", "Enchantments", "Other", "Lands"];

type LineCtx = {
  /** Something is changing the deck: no other change can start. */
  held: boolean;
  hover: { card: PCard; rect: DOMRect } | null;
  pending: string | null;
  fresh: Set<string>;
  noteFor: string | null;
  setNoteFor: (k: string | null) => void;
  onReplace: (card: string) => void;
  onNote: (card: string, note: string) => void;
  frozen?: boolean;
  planTag: (c: PCard) => string | null;
  /** Opens the card dialog, with what the card replaced. */
  open: (c: PCard, onReplace?: (note?: string) => void) => void;
  setHover: (h: { card: PCard; rect: DOMRect } | null) => void;
};

function typeGroup(c: PCard) {
  const front = (c.type ?? "").split("//")[0];
  return TYPE_GROUPS.find(([, t]) => front.includes(t))?.[0] ?? "Other";
}

const byImpact = (a: PCard, b: PCard) => (b.impact ?? 0) - (a.impact ?? 0) || (a.rank ?? 1e9) - (b.rank ?? 1e9);

export function DeckView({ slug }: { slug: string }) {
  const whose = useWhose();
  const [deck, setDeck] = useState<Deck | null>(null);
  const readOnly = useReadOnly(); // a playgroup rater: look, don't change (src/components/locked.tsx)
  const guest = useGuest(); // the public demo: a sample-collection build ("demo") or one of the showcase decks
  const base = useDeckBase();
  const [error, setError] = useState<string | null>(null);
  const router = useRouter();
  const [copied, setCopied] = useState(false);
  const [switching, setSwitching] = useState(false);
  const [rateNote, setRateNote] = useState<{ open: boolean; text: string }>({ open: false, text: "" });
  const [replanning, setReplanning] = useState(false);
  const [feed, setFeed] = useState<FeedEntry[]>([]);
  const [pending, setPending] = useState<string | null>(null);
  const [noteFor, setNoteFor] = useState<string | null>(null);
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  const [actionError, setActionError] = useState<string | null>(null);
  const [toast, setToast] = useState(false);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [hover, setHover] = useState<{ card: PCard; rect: DOMRect } | null>(null);
  // On a phone the preview opens on tap; it is placed where the row was, so a scroll closes it.
  useEffect(() => {
    if (!hover) return;
    const close = () => setHover(null);
    window.addEventListener("scroll", close, { passive: true, once: true });
    return () => window.removeEventListener("scroll", close);
  }, [hover]);
  const [evalState, setEvalState] = useState<EvalState | null>(null);
  const [upgrading, setUpgrading] = useState(false);
  // A guest's own stars, shown until they leave the page: nothing about them is read back.
  const [starred, setStarred] = useState<{ score: number | null; said: string } | null>(null);
  const zoom = useCardZoom();
  const [applying, setApplying] = useState(false); // the Upgrade panel is saving its swaps
  const upgradeButton = useRef<HTMLButtonElement>(null);
  const here = useStillHere();
  const [naming, setNaming] = useState<string | null>(null);
  // What a long action is doing, said where it was started: the row of buttons, or the plan's own form.
  const [working, setWorking] = useState<{ stages: Stage[]; at: "actions" | "plan" } | null>(null);
  useEffect(() => {
    if (guest) return; // the eval is for people with a sign-in
    brew<EvalState>("eval_state").then(setEvalState).catch(() => setEvalState(null));
  }, [slug, guest]);

  useEffect(() => {
    // Arriving from a fresh build (?transmuted=1): confirm once, then drop the flag from the URL.
    if (new URLSearchParams(window.location.search).has("transmuted")) {
      setToast(true);
      window.history.replaceState(null, "", window.location.pathname);
    }
  }, []);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(false), 4000);
    return () => clearTimeout(t);
  }, [toast]);

  useEffect(() => {
    brew<Deck>("deck", { slug })
      .then((d) => {
        setDeck(d);
        if (guest) return; // the notes on a commander's cards are the owner's
        brew<{ entries: FeedEntry[] }>("card_feedback", { commander: d.commander.name }).then((r) => setFeed(r.entries)).catch(() => {});
      })
      .catch((e: Error) => setError(e.message));
  }, [slug, guest]);

  // Upgrade, Re-plan and edit replies are the bare deck: keep what only the "deck" op adds (its other decks,
  // its variants, its family, its rating), or the Upgrade and Free build buttons would stop seeing a saved deck and build over it.
  const update = (next: Deck) =>
    setDeck((d) => ({
      ...next,
      siblings: next.siblings ?? d?.siblings,
      variants: next.variants ?? d?.variants,
      family: next.family ?? d?.family,
      parent: next.parent ?? d?.parent,
      // A swap names cards this page hasn't a picture for only when they were in the deck a moment ago.
      replaced_images: { ...Object.fromEntries((d?.cards ?? []).map((c) => [c.name, c.image ?? ""])), ...d?.replaced_images, ...next.replaced_images },
      deck_type: next.deck_type ?? d?.deck_type,
      rating: next.rating ?? d?.rating,
    }));

  // A list nobody has looked up yet (a new deck, or one card changed): the combos come a few seconds after the page.
  const unchecked = deck?.bracket && !deck.bracket.combos_checked ? deck : null;
  useEffect(() => {
    if (!unchecked) return;
    let gone = false;
    const timers = [3, 9, 25].map((s) =>
      setTimeout(() => {
        brew<Deck>("deck", { slug: unchecked.slug })
          .then((d) => !gone && d.bracket?.combos_checked && setDeck((cur) => (cur === unchecked ? { ...cur, bracket: d.bracket } : cur)))
          .catch(() => {});
      }, s * 1000),
    );
    return () => {
      gone = true;
      timers.forEach(clearTimeout);
    };
  }, [unchecked]);

  if (error)
    return (
      <div className="tm-empty">
        <h3>That deck didn&rsquo;t open.</h3>
        <p>{error}</p>
        <Link href={guest === "demo" ? "/" : "/decks"} className={btn("quiet")}>
          {guest === "demo" ? "Back to the demo" : guest ? "Back to the showcase" : "Back to your decks"}
        </Link>
      </div>
    );
  if (!deck) return <DeckSkeleton />;

  type Acted = Partial<Deck> & { added?: string[] };
  /** One card changes and the rest of the deck stays, so this takes a second or two and the page stays usable.
   * `doing` is said while it runs; `show` says what came of it. Returns the new deck, or null if it didn't work. */
  async function act(card: string, doing: string, run: () => Promise<Acted>, show: (added: string[]) => Outcome): Promise<Acted | null> {
    if (pending || holds()) return null;
    setPending(card);
    setActionError(null);
    setOutcome({ kind: "busy", text: doing });
    try {
      const next = await run();
      if (!next.valid) throw new Error(`That change wasn\u2019t saved: ${next.errors?.join("; ") || "the deck wouldn\u2019t be legal"}.`);
      update(next as Deck);
      setFresh(new Set(next.added ?? []));
      setOutcome(show(next.added ?? []));
      return next;
    } catch (e) {
      setOutcome({ kind: "failed", card, reply: e instanceof Error ? e.message : "That didn't work." });
      return null;
    } finally {
      refreshFeed();
      setPending(null);
    }
  }
  /** A whole-deck change is on its way and would write over this one: says so, and whether it is. */
  function holds() {
    if (!working && !applying) return false;
    setOutcome({ kind: "failed", card: "", reply: "This deck is still changing. Try again when it\u2019s done." });
    return true;
  }
  const refreshFeed = () =>
    brew<{ entries: FeedEntry[] }>("card_feedback", { commander: deck.commander.name }).then((f) => setFeed(f.entries)).catch(() => {});

  const who = { commander: deck.commander.name, slug: deck.slug };
  const swapOut = (card: string, thinking: boolean) =>
    act(card, `Finding a card for ${card}\u2019s slot`, () => brew("replace_card", { ...who, card }), (added) => ({ kind: "swapped", card, added, thinking }));
  const replaceCard = (card: string) => swapOut(card, false);
  const undo = (card: string) =>
    act(card, `Putting ${card} back`, () => brew("unban_card", { ...who, card }), (added) => ({
      kind: "done",
      text: added.length ? `${card} is back in the deck` : `${card} can be picked again. Its old slot has changed, so add it from \u201cAdd a card\u201d.`,
    }));
  const undoAdd = (card: string, cut?: string) =>
    act(card, `Taking ${card} out`, () => brew("undo_add", { ...who, card, cut }), (added) => ({ kind: "done", text: added.length ? `${card} → ${added[0]}` : `${card} is out` }));
  const addCard = (card: string, cut: string) =>
    act(card, `Adding ${card}`, () => brew("add_card", { ...who, card, cut }), () => ({ kind: "done", text: `${cut} → ${card}` }));
  /** The swap happens at once; Claude reads the reason after, and may put a card that suits it better in the slot. */
  const sendNote = async (card: string, note: string) => {
    if (holds()) return; // the form stays open, with what was typed
    setNoteFor(null);
    const into = (await swapOut(card, true))?.added?.[0];
    if (!into) return;
    // Its card may be gone by the time Claude answers (dismissed, undone, or another swap): then only the history shows it.
    const settle = (change: Partial<Extract<Outcome, { kind: "swapped" }>>) =>
      setOutcome((o) => (o?.kind === "swapped" && o.card === card && o.thinking ? { ...o, thinking: false, ...change } : o));
    try {
      const r = await brew<{ action: FeedEntry["action"]; reply: string; added: string[]; deck?: Deck }>("card_note", { ...who, card, note, into });
      settle({ reply: r.reply, added: r.added.length ? r.added : [into], everywhere: r.action === "ban_everywhere" });
      if (r.deck) {
        // Read it again rather than use the reply's copy: another swap may have finished since.
        update(await brew<Deck>("deck", { slug: who.slug }));
        setFresh((f) => new Set([...f].filter((n) => n !== into).concat(r.added)));
      }
    } catch (e) {
      settle({ reply: `Claude couldn\u2019t weigh in: ${e instanceof Error ? e.message : "no answer"}` });
    } finally {
      refreshFeed();
    }
  };
  const mode = deck.build ?? "free";
  // Eval mode: this deck is under eval, so the score stays hidden and nothing may change the deck.
  const evalRow = evalState?.active ? evalState.decks.find((d) => d.slug === deck.slug) ?? null : null;
  const frozen = !!evalRow;
  // An imported list changes only through Upgrade.
  const fixed = mode === "imported";
  const hasVariants = Object.keys(deck?.variants ?? {}).length > 1 && Object.values(deck?.variants ?? {}).includes(deck.slug);
  // No playstyle and no theme: say nothing rather than a made-up label.
  const style = deck.playstyle_label ?? deck.theme_label;

  async function deleteDeck() {
    if (!window.confirm(`Delete "${deck!.title ?? deck!.commander.name}"?`)) return;
    try {
      await brew("delete_deck", { slug: deck!.slug });
      router.push("/decks");
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Couldn't delete that deck.");
    }
  }

  async function saveTitle() {
    const title = (naming ?? "").trim();
    setNaming(null);
    if (!title || title === deck!.title) return;
    const before = deck!.title;
    setDeck((d) => (d ? { ...d, title } : d));
    try {
      await brew("rename_deck", { slug: deck!.slug, title });
    } catch (e) {
      setDeck((d) => (d ? { ...d, title: before } : d));
      setActionError(e instanceof Error ? e.message : "Couldn't rename that deck.");
    }
  }

  async function rateDeck(score: number, note?: string) {
    setDeck((d) => (d ? { ...d, rating: score } : d));
    await brew("rate", {
      kind: "deck",
      commander: deck!.commander.name,
      playstyle: deck!.playstyle,
      mode,
      score,
      note,
      scope: "commander",
      readiness: deck!.readout?.readiness,
      basis: deck!.readout?.basis,
      slug: deck!.slug,
    });
  }

  /** A guest's stars. They go in a file of their own and are never read back (pipeline/public_ratings.py). */
  async function rateAsGuest(score: number) {
    if (starred?.score) return;
    setStarred({ score, said: "" });
    try {
      await brew("rate_public", { slug: deck!.slug, score });
      setStarred({ score, said: "Thanks for rating." });
    } catch (e) {
      setStarred({ score: null, said: e instanceof Error ? e.message : "That didn\u2019t work." }); // the stars take another try
    }
  }

  /** A guest's or a rater's upgrade: one tap, up to $100. */
  async function upgradeTo(budget: number) {
    setSwitching(true);
    setWorking({ stages: STAGES.build(deck!.commander.name, true), at: "actions" });
    setActionError(null);
    setOutcome(null);
    try {
      // A budget is part of an upgrade: another budget opens that upgrade of the same base, or builds it beside this one.
      const got = await brew<{ slug: string; built: boolean }>("upgrade", { slug: deck!.slug, budget });
      if (here()) router.push(`${base}/${got.slug}${got.built ? "?transmuted=1" : ""}`);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Couldn't build the upgrade at that budget.");
      setSwitching(false);
      setWorking(null);
    }
  }

  // A base deck and its upgrades are a family. For a guest or a rater, a base's button opens its $100 upgrade or builds one
  // (on the showcase, where nothing is built, its first one). From an upgrade, anyone's opens its base, or builds a missing base where it was.
  const other = mode === "free" ? "finish" : "free";
  const ups = deck.family?.upgrades ?? [];
  const pairUp = ups.find((u) => (u.budget ?? 100) === 100) ?? (guest === "showcase" ? ups[0] : undefined);
  const pairUpgradeLabel = pairUp?.budget === 0 ? "$0 upgrade" : `Upgrade · up to $${pairUp?.budget ?? 100}`;
  const pairSlug =
    other === "finish" ? (pairUp?.slug ?? "") : (deck.parent ?? deck.slug.replace(/--finish$/, ""));
  const pairSaved = other === "finish" ? !!pairSlug : !!deck.family?.base;
  async function switchMode() {
    if (pairSaved) return router.push(`${base}/${pairSlug}`);
    if (other === "finish") return upgradeTo(100);
    setSwitching(true);
    setWorking({ stages: STAGES.build(deck!.commander.name, false), at: "actions" });
    setActionError(null);
    setOutcome(null);
    try {
      const d = await brew<Deck>("brew", { commander: deck!.commander.name, playstyle: deck!.playstyle, mode: other, slug: pairSlug });
      if (!d.valid) throw new Error(d.errors.join("; "));
      if (here()) router.push(`${base}/${d.slug}?transmuted=1`);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Couldn't build that version.");
      setSwitching(false);
      setWorking(null);
    }
  }

  async function replan(instruction?: string) {
    setReplanning(true);
    setWorking({ stages: STAGES.replan(), at: "plan" });
    setActionError(null);
    setOutcome(null);
    try {
      update(await brew<Deck>("replan", { ...who, instruction }));
      setFresh(new Set());
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Couldn't re-plan.");
    } finally {
      setReplanning(false);
      setWorking(null);
    }
  }

  // ---- The story's material: payoffs (why you play it), enablers (how you get there), support. ----
  const plan = deck.plan;
  const steps = (plan?.steps ?? []).map((st, i) => ({ ...st, i, kind: st.kind ?? "enabler" }));
  const payoffSteps = steps.filter((s) => s.kind === "payoff");
  const payoffIdx = new Set(payoffSteps.map((s) => s.i));
  const spells = deck.cards.filter((c) => c.role !== "land");
  const lands = deck.cards.filter((c) => c.role === "land");
  const cardsFor = (i: number) => deck.cards.filter((c) => c.steps?.includes(i)).sort(byImpact);
  const payoffCards = deck.cards.filter((c) => c.steps?.some((i) => payoffIdx.has(i))).sort(byImpact);
  // The plan step a card pushes, in a few words, for labels on support cards and decklist hovers.
  const planTag = (c: PCard) => {
    const i = c.steps?.[0];
    return i == null || !steps[i] ? null : steps[i].label;
  };
  // What an upgrade changed, by part of the plan, and what each of those cards replaced.
  const changes = upgradeRows(deck);
  const replaces = new Map(changes.flatMap((r) => r.cards).map((c) => [c.name, c.replaces]));
  const replacedBy = (c: PCard): Replaced | null => {
    const name = replaces.get(c.name) ?? c.replaces;
    return name ? { name, image: deck.replaced_images?.[name] || (deck.cards.find((x) => x.name === name)?.image ?? null) } : null;
  };
  const showChanges = mode === "finish" || changes.some((r) => r.kind !== "commander" && r.cards.some((c) => c.buy));
  const canEdit = !frozen && !readOnly && !fixed;
  const held = !!pending || !!working || applying;
  const openCard = (c: PCard, onReplace?: (note?: string) => void) => {
    const replaced = replacedBy(c);
    zoom({ ...c, why: whyOf(c, replaced), replaced: replaced ?? undefined, onReplace } satisfies ZoomCard);
  };
  const replaceFrom = (c: PCard) => (canEdit && c.role !== "commander" && !c.qty && !held ? (note?: string) => void (note ? sendNote(c.name, note) : replaceCard(c.name)) : undefined);
  // A tile in the plan or the support: the same dialog as in the decklist, when the card is in the deck.
  const openTile = (c: PCard) => {
    const mine = deck.cards.find((x) => x.name === c.name);
    if (mine) openCard(mine, replaceFrom(mine));
    else zoom(c);
  };
  const ctx: LineCtx = { held, hover, planTag, open: openCard, setHover, pending, fresh, noteFor, setNoteFor, onReplace: replaceCard, onNote: sendNote, frozen: frozen || readOnly || fixed };

  // Fantasy cards lead the showcase (from the deck when they're in it), then the strongest payoffs.
  const fantasy = (plan?.fantasy_cards ?? []).filter((c) => c.name !== deck.commander.name);
  const fantasyNames = new Set(fantasy.map((c) => c.name));
  const showcase: (PCard & { where?: FantasyCard["where"] })[] = [
    ...fantasy.map((f) => ({ ...(deck.cards.find((c) => c.name === f.name) ?? f), where: f.where })),
    ...payoffCards.filter((c) => !fantasyNames.has(c.name)),
  ].slice(0, 6);

  // The plan as a short story (eval round 3): each step with one card that shows it, ending in how the deck wins.
  // The plan's own example when it's in the deck, else the step's strongest card in the deck.
  // Each step shows its own card: a card that serves two steps shows once, and the later step takes its next best.
  const shown = new Set<string>();
  const story = steps.map((s) => {
    const ex = deck.cards.find((c) => c.name === s.example);
    const card = (ex && !shown.has(ex.name) ? ex : null) ?? cardsFor(s.i).find((c) => !shown.has(c.name)) ?? ex ?? null;
    if (card) shown.add(card.name);
    return { ...s, card };
  });
  // "How it plays" rows: each row leads with cards the rows above haven't shown, so a card that serves
  // two steps (a creature that is also a sacrifice outlet) shows once up top; repeats stay under "Show all".
  const seenInBeats = new Set<string>();
  const beatCards = steps.map((s) => {
    const all = cardsFor(s.i);
    const ordered = [...all.filter((c) => !seenInBeats.has(c.name)), ...all.filter((c) => seenInBeats.has(c.name))];
    ordered.slice(0, 6).forEach((c) => seenInBeats.add(c.name));
    return ordered;
  });
  // A pasted deck's combos (Commander Spellbook), with their cards: the last story step shows them.
  const combos: Combo[] = (plan?.combos ?? []).map((c) => ({
    ...c,
    tiles: c.cards
      .map((n) => (n === deck.commander.name ? (deck.commander as PCard) : deck.cards.find((x) => x.name === n)))
      .filter((x): x is PCard => Boolean(x)),
  }));

  const support = VEG.map((r) => {
    const cards = spells.filter((c) => (c.roles?.length ? c.roles : [c.role]).includes(r));
    return { role: r, cards, double: cards.filter((c) => c.steps?.length).sort(byImpact) };
  });
  // What the deck does well and badly is said once, from its score; the builder's own notes on missed targets aren't shown.
  const standing = strengths(deck.score?.buckets, Object.fromEntries(support.map((g) => [g.role, g.cards.length])), deck.commander.name);
  const warnings = deck.warnings.filter((w) => !isShortfall(w));
  // Spells with a land on the back count toward the land total but sit with their front face in the decklist.
  const mdfcs = spells.filter(isMdfcLand);
  const landCount = deck.counts.land ?? lands.reduce((s, c) => s + (c.qty ?? 1), 0) + mdfcs.length;
  const realLands = landCount - mdfcs.length;


  // ---- Decklist by card type ----
  const groups = new Map<string, PCard[]>();
  for (const c of deck.cards) {
    const g = typeGroup(c);
    groups.set(g, [...(groups.get(g) ?? []), c]);
  }
  const decklist = DECKLIST_ORDER.filter((g) => groups.get(g)?.length).map((g) => {
    const cards = [...groups.get(g)!].sort((a, b) => a.cmc - b.cmc || a.name.localeCompare(b.name));
    return { title: g, cards, n: cards.reduce((s, c) => s + (c.qty ?? 1), 0) };
  });

  const nonland = deck.cards.filter((c) => !c.qty && typeGroup(c) !== "Lands" && !(c.name !== deck.commander.name && deck.commander.name.split(" + ").includes(c.name))).map((c) => c.name).sort();
  const moreUpgrades = readOnly ? [] : ups.filter((u) => u.slug !== deck.slug && !Object.values(deck.variants ?? {}).includes(u.slug));
  const linked = new Set([...moreUpgrades.map((u) => u.slug), ...(mode === "finish" ? [deck.family?.base] : [])]);
  // "#2" tells two builds apart: with no other one this viewer can open, it says nothing.
  const numbered = (deck.version ?? 1) > 1 && (deck.siblings ?? []).some((x) => x.version !== deck.version && (x.build === "imported") === fixed);
  const siblings = (deck.siblings ?? []).filter((x) => !linked.has(x.slug));

  const toc: TocItem[] = [
    ...(showChanges && changes.length > 0 ? [{ id: "upgrade", label: "Upgrades", icon: ShoppingCart }] : []),
    { id: "plan", label: "Plan", icon: MapIcon },
    { id: "support", label: "The support", icon: LifeBuoy },
    { id: "decklist", label: "Decklist", icon: Layers },
    ...(frozen && evalRow ? [{ id: "rate", label: "Rate", icon: Star }] : []),
  ];

  return (
    <Imported.Provider value={fixed}>
    <Lead.Provider value={deck.commander.name}>
    <OpenTile.Provider value={openTile}>
    <div className="lg:grid lg:grid-cols-[136px_minmax(0,1fr)] lg:gap-10">
    <DeckToc items={toc} />
    <div className="min-w-0 space-y-12" aria-busy={!!working}>
      {/* ---- Header ---- */}
      <div>
      <p className="tm-eyebrow flex flex-wrap items-center gap-x-2 gap-y-1">
        <Link href={guest === "demo" ? "/" : "/decks"} className="-my-3 inline-block py-3 hover:underline">{guest === "demo" ? "← Demo" : guest ? "← Showcase" : "← Decks"}</Link>
        {[!fixed && style, fixed && (deck.slug === deck.variants?.list_up ? "Your list + $50 upgrade" : "Imported deck"), mode === "free" && "Free build", numbered && `#${deck.version}`]
          .filter(Boolean)
          .map((x) => <span key={String(x)}>· {x}</span>)}
        {mode === "finish" && <span className="rounded-full bg-mint-tint px-2.5 py-0.5 text-mint-text">Upgraded</span>}
      </p>
      <div className="mt-4 flow-root sm:flex sm:items-start sm:gap-8">
        <Thumb card={deck.commander} className="w-20 shrink-0 rounded-md max-sm:float-left max-sm:mr-4 sm:w-40" />
        {/* Two columns that start level: the deck and what you do with it, then how strong it is. Neither stretches the other. */}
        <div className="min-w-0 flex-1 lg:grid lg:grid-cols-[minmax(0,1fr)_280px] lg:items-start lg:gap-x-8">
        <div className="min-w-0">
              {naming != null ? (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    saveTitle();
                  }}
                >
                  <input
                    autoFocus
                    aria-label="Deck name"
                    maxLength={80}
                    value={naming}
                    onChange={(e) => setNaming(e.target.value)}
                    onBlur={saveTitle}
                    onKeyDown={(e) => e.key === "Escape" && setNaming(null)}
                    className="w-full rounded-md border border-border-strong bg-surface px-2 tm-h2 focus-visible:ring-2 focus-visible:ring-action focus-visible:outline-none sm:tm-h1"
                  />
                </form>
              ) : (
                <h1 className="tm-h2 sm:tm-h1">
                  {deck.title ?? deck.commander.name}
                  {!frozen && !readOnly && (
                    <button
                      type="button"
                      aria-label="Rename this deck"
                      title="Rename this deck"
                      disabled={held}
                      onClick={() => setNaming(deck.title ?? deck.commander.name)}
                      className={cn(btn("icon"), "ml-2 align-middle")}
                    >
                      <Pencil className="size-4" aria-hidden />
                    </button>
                  )}
                </h1>
              )}
              {deck.title && deck.title !== deck.commander.name && <p className="mt-1 text-sm text-ink-muted">{deck.commander.name}</p>}
          <p className="mt-1 text-sm">
            {deck.spend > 0 ? (
              <>
                {onlyCommanderToBuy(deck) ? "To buy: only the commander," : "To buy"} <Num>{money(deck.spend)}</Num>
              </>
            ) : (
              `Every card in ${whose} binders`
            )}
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-4 text-sm">
            <Pips ci={deck.colors} size="md" />
            {/* Only legal 100s are saved, so a saved deck is always valid; errors show only on a fresh, failed rebuild. */}
            {!deck.valid && <span className="text-destructive">{deck.errors.join("; ")}</span>}
            {deck.collection && <span className="font-semibold text-action">Built from {deck.collection}&rsquo;s collection</span>}
          </div>
          {deck.bracket && !frozen && (
            <div className="mt-5 clear-both lg:hidden">
              <StrengthBlock bracket={deck.bracket} standing={standing} />
            </div>
          )}
          {!frozen && guest && (
            <div className="mt-3 flex min-h-8 flex-wrap items-center gap-x-2 text-sm text-ink-muted">
              Rate this deck
              <span className={starred?.score ? "pointer-events-none" : undefined}>
                <Stars value={starred?.score ?? null} label="Rate this deck" onRate={rateAsGuest} />
              </span>
              <span role="status">{starred?.said}</span>
            </div>
          )}
          {!frozen && !guest && <div className="mt-3"><Locked><span className="flex items-center gap-1 text-sm text-ink-muted">
              Rate this deck
              <Stars
                value={deck.rating ?? null}
                label="Rate this deck"
                onRate={(n) => {
                  rateDeck(n);
                  setRateNote((s) => ({ ...s, open: true }));
                }}
              />
            </span></Locked></div>}
          {rateNote.open && !frozen && (
            <form
              className="mt-2 flex max-w-2xl flex-wrap gap-2"
              onSubmit={async (e) => {
                e.preventDefault();
                if (rateNote.text.trim() && deck.rating != null) await rateDeck(deck.rating, rateNote.text.trim());
                setRateNote({ open: false, text: "" });
              }}
            >
              <input
                autoFocus
                value={rateNote.text}
                onChange={(e) => setRateNote((s) => ({ ...s, text: e.target.value }))}
                placeholder="Why? (optional)"
                aria-label="Why this rating? (optional)"
                className="h-9 min-w-0 flex-1 rounded-sm border border-border-strong bg-surface px-3 text-sm"
              />
              <button type="submit" className={btn("quiet", "sm")}>
                {rateNote.text.trim() ? "Save" : "Done"}
              </button>
            </form>
          )}
          {warnings.map((w) => {
            // Someone's own list runs the land count they chose: state it, don't flag it.
            const lands = fixed && w.match(/^Only (\d+) lands/);
            return (
              <p key={w} className={cn("mt-1 text-sm", lands ? "text-ink-muted" : "text-caution")}>
                {lands ? `${lands[1]} lands` : w}
              </p>
            );
          })}
          {deck.from_list && (
            <p className="mt-2 max-w-xl text-sm text-ink-muted">
              Built from scratch for {deck.commander.name.split(",")[0]}&rsquo;s own plan, not from your list: it keeps{" "}
              {deck.from_list.kept} of your {deck.from_list.of} nonland cards
              {deck.from_list.combos > 0 && (
                <>
                  {" "}and {deck.from_list.combos_kept === 0 ? "none" : deck.from_list.combos_kept} of your {deck.from_list.combos} combos
                </>
              )}
              .
            </p>
          )}
          {/* Actions: one primary (Export), the deck's next steps, and the rare or destructive ones in a menu. */}
          <div className="mt-6 flex flex-wrap items-center gap-2">
            {frozen && evalRow && (
              <a href="#rate" className={btn("primary")}>
                {evalRow.mine ? "Your ratings" : "Rate this deck"}
              </a>
            )}
            <DropdownMenu>
              <DropdownMenuTrigger className={cn(btn(frozen ? "quiet" : "primary"), "gap-1.5")}>
                {copied ? "Copied" : "Export"}
                <ChevronDown className="size-4" aria-hidden />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="w-60">
                <DropdownMenuItem
                  onClick={async () => {
                    await navigator.clipboard.writeText(deck.moxfield);
                    setCopied(true);
                    setTimeout(() => setCopied(false), 1500);
                  }}
                >
                  Copy decklist
                </DropdownMenuItem>
                <DropdownMenuItem
                  onClick={async () => {
                    await navigator.clipboard.writeText(deck.moxfield);
                    window.open("https://moxfield.com/decks/personal", "_blank", "noopener");
                  }}
                >
                  Copy and open Moxfield ↗
                </DropdownMenuItem>
                {guest !== "showcase" && <DropdownMenuItem onClick={() => (window.location.href = `/api/decks/${deck.slug}/export`)}>Download .txt</DropdownMenuItem>}
              </DropdownMenuContent>
            </DropdownMenu>
            {/* On the showcase a saved version is only a page to look at, so it opens without a code; building one asks for it. */}
            {!frozen && !readOnly && (
              <button ref={upgradeButton} type="button" aria-expanded={upgrading} onClick={() => setUpgrading((o) => !o)} disabled={!!working} className={btn("quiet")}>
                Upgrade
              </button>
            )}
            {!frozen && !fixed && !hasVariants && guest === "showcase" && pairSaved && (
              <Link href={`${base}/${pairSlug}`} className={btn("quiet")}>
                {mode === "free" ? pairUpgradeLabel : "Free build"}
              </Link>
            )}
            {!frozen && !fixed && !hasVariants && (readOnly || mode === "finish") && !(guest === "showcase" && pairSaved) && (
              <Locked guestOk>
                <button
                  type="button"
                  disabled={switching || !!working}
                  onClick={switchMode}
                  title={
                    pairSaved
                      ? `Open this deck's ${mode === "free" ? "upgrade" : "free build"}`
                      : mode === "free"
                        ? "This deck improved with a few bought cards, up to $100. Saved as its own deck."
                        : "The same plan from your binders only. Saved as its own deck."
                  }
                  className={btn("quiet")}
                >
                  {mode === "free" ? "Upgrade · up to $100" : "Free build"}
                </button>
              </Locked>
            )}
            {hasVariants && <VariantLinks deck={deck} />}
            {frozen && (() => {
              const other = mode === "finish" ? deck.slug.replace(/--finish$/, "") : `${deck.slug}--finish`;
              return evalState?.decks.some((d) => d.slug === other) ? (
                <Link href={`${base}/${other}`} className={btn("quiet")}>
                  {mode === "finish" ? "Free build" : "Upgrade"}
                </Link>
              ) : null;
            })()}
            {!frozen && !readOnly && (
              <DropdownMenu>
                <DropdownMenuTrigger className={cn(btn("quiet"), "gap-1.5")}>
                  More
                  <ChevronDown className="size-4" aria-hidden />
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-56">
                  <DropdownMenuItem variant="destructive" disabled={held} onClick={deleteDeck}>
                    Delete this deck…
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            )}
            {working?.at === "actions" && <TransmutingRow stages={working.stages} plan={{ commander: deck.commander.name, playstyle: deck.playstyle }} className="mt-2" />}
          </div>
          {deck.bracket && !frozen && (
            <BracketWhy key={`${deck.slug} ${deck.bracket.low}`} bracket={deck.bracket} />
          )}
          {moreUpgrades.length > 0 && (
            <p className="mt-4 flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
              <span className="text-ink-muted">{mode === "finish" ? "Other upgrades:" : "Upgrades of this deck:"}</span>
              {moreUpgrades.map((x) => (
                <Link key={x.slug} href={`${base}/${x.slug}`} className="inline-flex min-h-6 items-center font-semibold text-action hover:underline">
                  {x.title}
                </Link>
              ))}
            </p>
          )}
          {siblings.length > 0 && (
            <p className="mt-4 flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
              <span className="text-ink-muted">Other {deck.commander.name.split(",")[0]} decks:</span>
              {siblings.slice(0, 5).map((x) => (
                <Link key={x.slug} href={`${base}/${x.slug}`} className="inline-flex min-h-6 items-center font-semibold text-action hover:underline">
                  {deckLabel(x)}
                  {x.bracket && !evalState?.active && <BracketMini bracket={x.bracket} className="ml-2 font-normal" />}
                </Link>
              ))}
            </p>
          )}
        </div>
        {deck.bracket && !frozen && (
          <div className="hidden lg:block">
            <StrengthBlock bracket={deck.bracket} standing={standing} />
          </div>
        )}
        </div>
      </div>
      </div>

      {actionError && <p className="text-sm text-destructive">{actionError}</p>}
      {upgrading && !frozen && !readOnly && (
        <UpgradePanel<Deck>
          slug={deck.slug}
          free={mode === "free"}
          locked={!!working || !!pending}
          version={deck.cards.map((c) => c.oid).join()}
          onBusy={setApplying}
          base={base}
          saved={ups}
          cards={nonland}
          commander={deck.commander.name}
          onClose={() => {
            setUpgrading(false);
            upgradeButton.current?.focus();
          }}
          onCopy={(slug) => router.push(`${base}/${slug}?transmuted=1`)}
          onApplied={(next, skipped) => {
            update(next);
            const n = next.optimized?.applied.length ?? 0;
            setFresh(new Set(next.optimized?.applied.map((a) => a.in) ?? []));
            setUpgrading(false);
            setOutcome({ kind: "done", text: `${n} ${n === 1 ? "swap" : "swaps"} made`, more: skipped.map(skippedLine) });
          }}
        />
      )}
      {showChanges &&
        (changes.length > 0 ? (
          <UpgradeChanges
            rows={changes}
            // An imported list's own cards to buy aren't part of its upgrades.
            spend={fixed ? changes.reduce((n, r) => n + r.spend, 0) : deck.spend}
            buys={fixed ? changes.flatMap((r) => r.cards).filter((c) => c.buy).map((c) => c.name) : deck.buy_list.map((c) => c.name)}
            whose={whose}
            replacedBy={replacedBy}
            onOpen={(c) => openCard(c, replaceFrom(c))}
            onHover={setHover}
          />
        ) : (
          <p id="upgrade" className="text-sm text-ink-muted">Nothing to change at this budget: the free build is already the best it can do.</p>
        ))}

      <div id="plan" className="scroll-mt-24 space-y-12">
      {/* ---- Chapter 1: the fantasy ---- */}
      {plan ? (
        <Reveal>
          <FantasyChapter
            plan={plan}
            commander={deck.commander}
            showcase={showcase}
            payoffSteps={payoffSteps}
            story={story}
            combos={combos}
            payoffCount={payoffCards.length}
            busy={replanning || held}
            onReplan={replan}
            progress={working?.at === "plan" ? <TransmutingRow stages={working.stages} plan={{ commander: deck.commander.name, playstyle: deck.playstyle }} className="mt-4" /> : null}
            frozen={frozen || fixed}
          />
        </Reveal>
      ) : fixed ? null : (
        <section className="rounded-lg border border-dashed border-border-strong p-5">
          <h2 className="tm-h3">No game plan yet</h2>
          <p className="mt-1 text-sm text-ink-muted">Claude reads the commander and writes one.</p>
          <Locked note="Coming soon" className="mt-3">
            <button type="button" disabled={replanning} onClick={() => replan()} className={btn("quiet")}>
              Draft a plan and rebuild
            </button>
          </Locked>
          {working?.at === "plan" && <TransmutingRow stages={working.stages} plan={{ commander: deck.commander.name, playstyle: deck.playstyle }} className="mt-4" />}
        </section>
      )}

      {/* ---- Chapter 2: what it takes ---- */}
      {steps.length > 0 && (
        <section>
          <Reveal>
            <Eyebrow>How it plays</Eyebrow>
          </Reveal>
          <div className="mt-4 divide-y divide-hairline border-y border-hairline">
            {steps.map((s, n) => (
              <Reveal key={s.i}>
                <Beat n={n} step={s} cards={beatCards[n]} win={s.kind === "payoff" && n === steps.length - 1} />
              </Reveal>
            ))}
          </div>
        </section>
      )}

      </div>

      {/* ---- Chapter 3: the support ---- */}
      <section id="support" className="scroll-mt-24">
        <Reveal>
          <Eyebrow>The support</Eyebrow>
          <p className="mt-2 max-w-2xl text-sm text-ink-muted">The staples every deck needs, whatever its plan. Cards that also push the plan come first.</p>
        </Reveal>
        <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-2">
          {support.map((g, n) => (
            <Reveal key={g.role} delay={(n % 2) * 80}>
              <SupportCard
                title={ROLE_LABEL[g.role]}
                rule={ROLE_RULE[g.role]}
                count={g.cards.length}
                empty={emptyLine(g.role, deck.commander.name, plan, !ctx.frozen)}
                cards={[...g.double, ...g.cards.filter((c) => !c.steps?.length).sort(byImpact)]}
              />
            </Reveal>
          ))}
          <Reveal delay={(support.length % 2) * 80}>
            <SupportCard
              title="Lands"
              rule={ROLE_RULE.land}
              count={landCount}
              countNote={mdfcs.length ? `${realLands} lands + ${mdfcs.length} ${mdfcs.length === 1 ? "spell" : "spells"} with a land on the back` : undefined}
              cards={[...mdfcs.sort(byImpact), ...lands.filter((c) => !c.qty).sort(byImpact)]}
              tagFor={(c) => (isMdfcLand(c) ? "Land on back" : null)}
            />
          </Reveal>
        </div>
      </section>

      {/* ---- The decklist, Moxfield-style: quantity, name, mana cost ---- */}
      <section id="decklist" className="scroll-mt-24">
        <div className="flex flex-wrap items-end justify-between gap-4 border-t border-hairline pt-8">
          <div>
            <Eyebrow>Decklist</Eyebrow>
            <h2 className="mt-2 tm-h2">
              The <Num>{deck.total}</Num>
            </h2>
          </div>
          <p className="text-sm text-ink-muted">{ctx.frozen ? "Tap a card for details." : "Tap a card for details or to replace it."}</p>
        </div>
        <div className="mt-6 rounded-lg border border-hairline bg-surface px-5 pt-5 pb-1">
          <div className="gap-10 md:columns-2 xl:columns-3">
            <TypeGroup title="Commander" n={1}>
              <DeckLine card={deck.commander} where="Commander" ctx={ctx} fixed />
            </TypeGroup>
            {decklist.map((g) => (
              <TypeGroup key={g.title} title={g.title} n={g.n}>
                {g.cards.map((c) => (
                  <DeckLine key={c.oid} card={c} where={g.title} ctx={ctx} />
                ))}
              </TypeGroup>
            ))}
          </div>
        </div>
        {!frozen && !fixed && !guest && <Locked block><AddCards slug={deck.slug} commander={deck.commander.name} cards={nonland} colors={deck.colors} version={deck.cards.map((c) => c.oid).join()} busy={held} onAdd={addCard} /></Locked>}
        {feed.length > 0 && (
          <details className="mt-4 rounded-lg border border-hairline bg-surface px-5 py-3 text-sm" open={feed.length <= 3}>
            <summary className="cursor-pointer py-0.5 font-semibold">
              Your changes <span className="tm-mono font-normal text-ink-muted">{feed.length}</span>
            </summary>
            <div className="mt-2 divide-y divide-hairline">
              {feed.map((f) => (
                <div key={`${f.ts}-${f.card}`} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 py-2">
                  <span className="font-medium">{f.card}</span>
                  <span className="text-xs text-ink-muted">
                    {{ replace: "Replaced", ban_everywhere: "Banned everywhere", keep: "Kept", undo: "Undone", add: "Added" }[f.action]}
                  </span>
                  {f.action === "add" && f.cut && <span className="text-xs text-ink-muted">over {f.cut}</span>}
                  {!!f.added?.length && <span className="text-xs text-mint-text">In: {f.added.join(", ")}</span>}
                  {!frozen && !fixed && (!f.slug || f.slug === deck.slug) && (f.action === "replace" || f.action === "ban_everywhere" || f.action === "add") && (
                    <Locked className="ml-auto"><button
                      type="button"
                      disabled={held}
                      onClick={() => (f.action === "add" ? undoAdd(f.card, f.cut) : undo(f.card))}
                      className={btn("muted", "sm")}
                    >
                      Undo
                    </button></Locked>
                  )}
                  {(f.note || f.reply || f.lesson) && (
                    <p className="basis-full text-ink-muted">
                      {f.note && <>You: &ldquo;{f.note}&rdquo; </>}
                      {f.reply && <span className="text-ink">Claude: {f.reply}</span>}
                      {f.lesson && <span className="block text-xs text-action">Lesson: {f.lesson}</span>}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </details>
        )}
      </section>

      {deck.score && (
        <Reveal>
          <ManaChapter curve={deck.score.curve} colors={deck.colors} />
        </Reveal>
      )}

      {/* In an eval round the questions come after the deck they are about. */}
      {frozen && evalState && evalRow && (
        <EvalPanel
          key={deck.slug}
          row={evalRow}
          state={evalState}
          onSubmit={async (scores, note) => setEvalState(await brew<EvalState>("eval_submit", { slug: deck.slug, scores, note }))}
        />
      )}

      {hover && <CardPreview card={hover.card} rect={hover.rect} tag={planTag(hover.card)} replaced={replacedBy(hover.card)} />}
    </div>
    <PhoneBar items={toc.filter((t) => t.id !== "support")} />

    {toast && !working && (
      <div role="status" className="pointer-events-none fixed inset-x-0 bottom-6 z-50 flex justify-center max-lg:bottom-20">
        <div className="tm-toast pointer-events-auto">
          <span className="tm-toast-icon" aria-hidden>
            <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="var(--on-mint)" strokeWidth="2">
              <path d="M2 6.5 5 9l5-6" />
            </svg>
          </span>
          <span>
            <b>Transmuted.</b> {deck.commander.name.split(",")[0]} is ready to brew.
          </span>
        </div>
      </div>
    )}
    {outcome && !working && <OutcomeCard outcome={outcome} onUndo={undo} onClose={() => setOutcome(null)} />}
    </div>
    </OpenTile.Provider>
    </Lead.Provider>
    </Imported.Provider>
  );
}

/** The answer to a Replace, where the progress pill was. It stays until dismissed: Claude's reply takes a moment to read. */
function OutcomeCard({ outcome: o, onUndo, onClose }: { outcome: Outcome; onUndo: (card: string) => void; onClose: () => void }) {
  const title =
    o.kind === "swapped" ? (o.added.length ? `${o.card} → ${o.added[0]}` : `${o.card} is out`) : o.kind === "failed" ? `Couldn\u2019t change ${o.card}` : o.text;
  return (
    <div role="status" className="pointer-events-none fixed inset-x-0 bottom-6 z-50 flex justify-center max-lg:bottom-20 px-4">
      <div className="tm-toast pointer-events-auto w-full max-w-[480px] !items-start">
        <div className="min-w-0 flex-1">
          {o.kind === "busy" ? <Working>{title}</Working> : <p className="font-semibold">{title}</p>}
          {o.kind === "swapped" && o.everywhere && <p className="text-xs text-ink-muted">Banned from all your decks.</p>}
          {o.kind === "swapped" && o.thinking && (
            <p className="mt-1 text-ink-muted">
              <Working>Claude is reading your note and may pick a better fit</Working>
            </p>
          )}
          {o.kind === "swapped" && o.reply && <p className="mt-1 max-h-40 overflow-y-auto text-ink-muted">Claude: {o.reply}</p>}
          {o.kind === "done" && o.more?.map((m) => <p key={m} className="mt-1 text-ink-muted">{m}</p>)}
          {o.kind === "failed" && <p className="mt-1 max-h-40 overflow-y-auto text-ink-muted">{o.reply}</p>}
        </div>
        {o.kind === "swapped" && (
          <button type="button" onClick={() => onUndo(o.card)} className={cn(btn("link"), "shrink-0 px-1")}>
            Undo
          </button>
        )}
        {o.kind !== "busy" && (
          <button type="button" onClick={onClose} className={cn(btn("muted"), "shrink-0 px-1")}>
            Dismiss
          </button>
        )}
      </div>
    </div>
  );
}

type TocItem = { id: string; label: string; icon: React.ComponentType<{ className?: string }> };

/** The page's chapters, in a rail beside it on wide screens. The chapter in view is highlighted. */
function DeckToc({ items }: { items: TocItem[] }) {
  const [active, setActive] = useState(items[0]?.id);
  const ids = items.map((i) => i.id).join();
  useEffect(() => {
    const els = ids.split(",").map((id) => document.getElementById(id)).filter((e): e is HTMLElement => !!e);
    const pick = () => {
      // The last chapter whose top has passed a line a third of the way down the screen.
      const line = window.innerHeight / 3;
      const passed = els.filter((e) => e.getBoundingClientRect().top <= line);
      setActive((passed[passed.length - 1] ?? els[0])?.id);
    };
    pick();
    window.addEventListener("scroll", pick, { passive: true });
    return () => window.removeEventListener("scroll", pick);
  }, [ids]);
  return (
    <nav aria-label="On this page" className="hidden lg:block">
      <ul className="sticky top-28 space-y-1">
        {items.map(({ id, label, icon: Icon }) => (
          <li key={id}>
            <a
              href={`#${id}`}
              aria-current={active === id ? "location" : undefined}
              className={cn(
                "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm font-semibold transition-colors duration-[160ms]",
                active === id ? "bg-violet-tint text-action" : "text-ink-muted hover:bg-surface-alt hover:text-ink",
              )}
            >
              <Icon className="size-4 shrink-0" />
              {label}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** The page's three main parts, in reach on a phone however far down it is. It stops where the deck does, above the footer. */
function PhoneBar({ items }: { items: TocItem[] }) {
  return (
    <nav aria-label="Parts of this deck" className="sticky bottom-0 z-40 -mx-4 mt-10 border-t border-hairline bg-surface pb-[env(safe-area-inset-bottom)] lg:hidden">
      <ul className="flex">
        {items.map(({ id, label, icon: Icon }) => (
          <li key={id} className="flex-1">
            <a href={`#${id}`} className="flex min-h-12 items-center justify-center gap-2 text-sm font-semibold text-ink-muted hover:text-ink">
              <Icon className="size-4 shrink-0" />
              {label}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** Why a card is in the deck. What it replaced is left out where that is said beside it. */
const whyOf = (c: PCard, replaced: Replaced | null) => (replaced ? c.why?.replace(` Replaces ${replaced.name}.`, "") : c.why);

/** The opening chapter: the moment the deck is built to have, and the payoffs that are that moment. */
function FantasyChapter({
  plan,
  commander,
  showcase,
  payoffSteps,
  story,
  combos = [],
  payoffCount,
  busy,
  onReplan,
  progress,
  frozen,
}: {
  combos?: Combo[];
  frozen?: boolean;
  plan: Plan;
  commander: PCard;
  showcase: (PCard & { where?: FantasyCard["where"] })[];
  payoffSteps: (Step & { i: number })[];
  story: (Step & { i: number; card: PCard | null })[];
  payoffCount: number;
  busy: boolean;
  onReplan: (instruction?: string) => void;
  progress?: React.ReactNode;
}) {
  const [text, setText] = useState("");
  const readOnly = useReadOnly();
  return (
    <section data-theme="midnight" className="rounded-xl bg-surface p-6 text-ink shadow-[var(--glow-reveal)] sm:p-10">
      <Eyebrow>The fantasy</Eyebrow>
      <p className="mt-4 max-w-4xl tm-h2 sm:tm-h1">
        <ManaText text={fantasyLine(plan)} />
      </p>
      <p className="mt-4 max-w-3xl text-ink-muted">
        <ManaText text={plan.summary} />
      </p>

      {story.length > 0 ? (
        <ol className={cn("mt-8 grid grid-cols-2 gap-4", story.length >= 4 ? "sm:grid-cols-4" : "sm:grid-cols-3")}>
          {story.map((s, n) => {
            const last = n === story.length - 1;
            const comboStep = last && combos.length > 0;
            return (
              // Two shared rows, words then card, so cards side by side line up however the words wrap.
              <li key={s.i} className="row-span-2 grid grid-rows-subgrid gap-3">
                <div>
                <p className="text-sm leading-5">
                  <span className="tm-mono mr-2 text-ink-muted">{n + 1}</span>
                  <span className="font-semibold">{comboStep ? "Win with a combo" : s.label}</span>
                  {!comboStep && !stepLine(s, last).toLowerCase().includes(s.label.toLowerCase()) && (
                    <span className="mt-0.5 line-clamp-2 text-ink-muted" title={stepLine(s, last)}>{stepLine(s, last)}</span>
                  )}
                </p>
                {comboStep && <p className="mt-1 text-xs text-ink-muted">{combos[0].cards.map(short).join(" + ")}</p>}
                </div>
                {comboStep ? (
                  <ComboStep combos={combos} />
                ) : s.card ? (
                  <div className="max-w-[160px]">
                    <CardTile card={s.card} small isNew={s.card.buy} />
                  </div>
                ) : (
                  <p className="text-sm text-caution">No card for this yet.</p>
                )}
              </li>
            );
          })}
        </ol>
      ) : showcase.length > 0 && (
        <>
          <div className="mt-8 flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="font-semibold">
              The payoffs <span className="tm-mono text-sm text-ink-muted">{payoffCount}</span>
            </h3>
            <p className="text-sm text-ink-muted">The reason to play {commander.name.split(",")[0]}. Everything else gets you here.</p>
          </div>
          <div className="mt-3 grid grid-cols-3 gap-3 sm:grid-cols-6">
            {showcase.map((c) => (
              <CardTile key={c.oid} card={c} tag={c.where === "out" ? "Not in this build" : null} isNew={c.where === "buy" || c.buy} />
            ))}
          </div>
          {payoffSteps.length > 0 && (
            <p className="mt-4 flex flex-wrap gap-2 text-sm">
              {payoffSteps.map((s) => (
                <span key={s.i} title={s.why} className="cursor-help rounded-full border border-hairline px-3 py-1">
                  {s.label}
                </span>
              ))}
            </p>
          )}
        </>
      )}

      {!frozen && <form
        className="mt-8 flex max-w-2xl gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          onReplan(text.trim() || undefined);
          setText("");
        }}
      >
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          disabled={busy || readOnly}
          aria-label="How to change the fantasy"
          placeholder="e.g. more equipment"
          className="h-9 min-w-0 flex-1 rounded-sm border border-border-strong bg-transparent px-3 text-sm placeholder:text-ink-muted"
        />
        <Locked note="Coming soon">
          <button type="submit" disabled={busy} className={cn(btn("quiet", "sm"), "shrink-0")}>
            Re-plan
          </button>
        </Locked>
      </form>}
      {progress}
    </section>
  );
}

const cap = (s: string) => s[0].toUpperCase() + s.slice(1);

/** Up to the first colon, semicolon, bracket or full stop: what follows is guidance for the card rater, not the player. */
const lead = (s: string) => s.split(/[:;(]|\.(?:\s|$)/)[0].trim() || s;

/** A plan step as one short line: "Get bombs into our hand." The last step is how the deck wins. */
function stepLine(s: Step & { card?: PCard | null }, last: boolean) {
  if (last && s.kind === "payoff") {
    if (s.win) return `Win with ${lead(s.win)}.`;
    if (s.card) return `Win with ${s.card.name.split(",")[0]}.`;
    return `Win: ${s.label.toLowerCase()}.`;
  }
  return s.need ? `${cap(lead(s.need))}.` : `${cap(s.label.toLowerCase())}.`;
}

/** One step of the plan with a big number ("1  Fill the yard."), then its strongest cards.
 *  The last payoff step is how the deck wins, on its own row. */
function Beat({ n, step, cards, win }: { n: number; step: Step; cards: PCard[]; win?: boolean }) {
  const [all, setAll] = useState(false);
  const shown = all ? cards : cards.slice(0, 6);
  const line = stepLine(step, !!win);
  return (
    <div className="grid gap-6 py-8 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:items-start">
      <div className="flex gap-5">
        <span aria-hidden className={cn("tm-display leading-none! tabular-nums", win ? "text-action" : "text-ink-muted/50")}>
          {n + 1}
        </span>
        <div className="min-w-0">
        <p className="sr-only">Step {n + 1}{win ? ", the win" : ""}</p>
        {/* One name per step everywhere (reveal, header, here): the label; the sentence explains it. */}
        <h3 className="tm-h3">{step.label}</h3>
        {!line.toLowerCase().includes(step.label.toLowerCase()) && <p className="mt-1 text-ink-muted">{line}</p>}
        </div>
      </div>
      {cards.length > 0 ? (
        <div>
          <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
            {shown.map((c) => (
              <CardTile key={c.oid} card={c} small isNew={c.buy} className={!all && shown.indexOf(c) > 2 ? "max-sm:hidden" : undefined} />
            ))}
          </div>
          {/* A phone starts with three cards, so it needs the button sooner. */}
          {cards.length > 3 && (
            <button type="button" onClick={() => setAll((v) => !v)} className={cn(btn("link", "sm"), "mt-2", cards.length <= 6 && "sm:hidden")}>
              {all ? "Show fewer" : `Show all ${cards.length}`}
            </button>
          )}
        </div>
      ) : (
        <p className="text-sm text-caution">No cards for this yet. Upgrade or Re-plan.</p>
      )}
    </div>
  );
}

/** A support role (ramp, draw, …) as a card: its count and its cards, double-duty ones first. What counts is in a tooltip. */
function SupportCard({
  title,
  rule,
  count,
  cards,
  countNote,
  empty,
  tagFor,
}: {
  title: string;
  rule: string;
  count: number;
  cards: PCard[];
  countNote?: string;
  empty?: string;
  tagFor?: (c: PCard) => string | null;
}) {
  const [all, setAll] = useState(false);
  const [open, setOpen] = useState(false); // phones only: the cards stay folded until asked for
  const shown = all ? cards : cards.slice(0, 5);
  return (
    <div className="h-full rounded-lg border border-hairline bg-surface p-5">
      <div className="flex items-baseline justify-between gap-3">
        <Tooltip>
          <h3 className="tm-h3">
            <TooltipTrigger render={<button type="button" className="cursor-help rounded-sm text-left" />}>{title}</TooltipTrigger>
          </h3>
          <TooltipContent>{rule}</TooltipContent>
        </Tooltip>
        <span className="flex items-center gap-1">
          <span className="tm-figure" title={countNote}>
            {count}
          </span>
          {cards.length > 0 && (
            <button type="button" aria-expanded={open} aria-label={`${title}: ${open ? "hide" : "show"} the cards`} onClick={() => setOpen((o) => !o)} className={cn(btn("icon"), "-my-2 -mr-2 size-11 sm:hidden")}>
              <ChevronDown className={cn("size-5 transition-transform", open && "rotate-180")} aria-hidden />
            </button>
          )}
        </span>
      </div>
      {countNote && <p className="mt-1 text-xs text-ink-muted">{countNote}</p>}
      {cards.length === 0 && empty && <p className="mt-3 text-sm text-ink-muted">{empty}</p>}
      {cards.length > 0 && (
        <div className={cn(!open && "max-sm:hidden")}>
          <div className="mt-4 grid grid-cols-5 gap-2">
            {shown.map((c) => {
              return <CardTile key={c.oid} card={c} small isNew={c.buy} tag={tagFor?.(c)} />;
            })}
          </div>
          {cards.length > 5 && (
            <button type="button" onClick={() => setAll((v) => !v)} className={cn(btn("link", "sm"), "mt-2")}>
              {all ? "Show fewer" : `Show all ${cards.length}`}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

/** How strong the deck is at a table (its estimated bracket), and what it does well and badly. The builder's own score
 * stays inside the builder: it says how good a deck is for its plan, not how strong it is (Dec 28). */
function StrengthBlock({ bracket, standing }: { bracket: Bracket; standing: ReturnType<typeof strengths> }) {
  return (
    <div className="max-w-md">
      <BracketScale bracket={bracket} />
      <p className="mt-1 text-sm">{bracket.line}</p>
      {!bracket.combos_checked && <p className="mt-1 text-xs text-ink-muted">Two-card combos not checked yet.</p>}
      {standing && (
        <dl className="mt-3 space-y-1 border-t border-hairline pt-3 text-sm">
          {standing.strong.length > 0 && (
            <div>
              <dt className="inline font-semibold">Strongest parts:</dt> <dd className="inline">{standing.strong.join(", ")}</dd>
            </div>
          )}
          {standing.weak.length > 0 && (
            <div>
              <dt className="inline font-semibold">Weakest parts:</dt> <dd className="inline">{standing.weak.join(", ")}</dd>
            </div>
          )}
        </dl>
      )}
    </div>
  );
}

/** Why the deck gets its bracket: what Wizards' rules count, and the cards behind each count. */
function BracketWhy({ bracket }: { bracket: Bracket }) {
  return (
    <details open={bracket.low >= 4} className="mt-4 rounded-md border border-hairline p-3 text-sm">
      <summary className="cursor-pointer py-0.5 font-semibold">Why estimated bracket {bracket.low}?</summary>
      <ul className="mt-2 max-w-2xl space-y-1">
        {bracket.counts.map((c) => (
          <li key={c.label}>
            {c.label}: {c.n == null ? <span className="text-ink-muted">Not checked yet</span> : <span className="tm-mono">{c.n}</span>}
            {(c.cards?.length ?? 0) > 0 && <span className="text-ink-muted"> · {c.cards!.join(", ")}</span>}
            {c.combos?.map((x) => (
              <span key={x.cards.join()} className="block pl-4">
                {x.cards.join(" + ")}
                <span className="text-ink-muted">: {x.makes.join(", ").toLowerCase()}. </span>
                {x.id && (
                  <a href={`https://commanderspellbook.com/combo/${encodeURIComponent(x.id)}/`} target="_blank" rel="noreferrer" className="text-action hover:underline">
                    How it works
                  </a>
                )}
              </span>
            ))}
          </li>
        ))}
      </ul>
      {bracket.low >= 4 && bracket.reasons.filter((r) => r.bracket === bracket.low).map((r) => <p key={r.kind} className="mt-2 max-w-2xl">{r.text}</p>)}
      {bracket.lean && (
        <p className="mt-2 max-w-2xl">
          While this deck is characterized as a Bracket {bracket.low} by the guidelines above, this deck may perform {bracket.lean === "high" ? "better" : "worse"} than other decks in that bracket.
        </p>
      )}
      <p className="mt-2 text-xs text-ink-muted">
        An estimate from the card list, by Wizards&rsquo; bracket rules of December 2026.
        {bracket.combos_checked && " Two-card combos are from Commander Spellbook: only ones that can loop forever, or win on the spot, count."}
      </p>
    </details>
  );
}

/** Moxfield-style mana view: the curve, a few stats, and colored sources against what the spells ask for. */
function ManaChapter({ curve, colors }: { curve: DeckScore["curve"]; colors: string }) {
  const max = Math.max(1, ...curve.hist);
  const labels = ["0", "1", "2", "3", "4", "5", "6", "7+"];
  const stats: [string, string | number, string][] = [
    ["Average mana value", curve.avg_mv.toFixed(2), "Nonland cards. About 3.0 or under plays smoothly."],
    ["Lands", curve.lands, "38 is right for most decks. Spells with a land on the back count as half."],
    ["Plays at 2 or less", curve.early, "Early plays keep you in the game; 12 or more is comfortable."],
    ["At 5 or more", curve.top, "Big spells; more than 8 clogs the hand. Keep them for the ways you win."],
    ...(curve.ramp != null
      ? ([["Ramp at 2 or less", curve.ramp, "Castable on turn 1 or 2. Pricier commanders want more."]] as [string, number, string][])
      : []),
  ];
  return (
    <section>
      <Eyebrow>The mana</Eyebrow>
      <h2 className="mt-2 tm-h2">Can it cast its spells?</h2>
      <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="rounded-lg border border-hairline bg-surface p-5">
          <h3 className="font-semibold">Mana curve</h3>
          <div className="mt-4 flex h-40 items-end gap-2" role="img" aria-label={`Mana curve: ${curve.hist.map((n, i) => `${n} at ${labels[i]}`).join(", ")}`}>
            {curve.hist.map((n, i) => (
              <div key={i} className="flex h-full flex-1 flex-col items-center justify-end gap-1">
                <span className="tm-mono text-xs text-ink-muted">{n || ""}</span>
                <div className="w-full rounded-t-sm bg-action/80" style={{ height: `${(n / max) * 100}%`, minHeight: n ? 2 : 0 }} />
              </div>
            ))}
          </div>
          <div className="mt-1 flex gap-2 border-t border-hairline pt-1">
            {labels.map((l) => (
              <span key={l} className="tm-mono flex-1 text-center text-xs text-ink-muted">
                {l}
              </span>
            ))}
          </div>
          <p className="mt-3 text-xs text-ink-muted">
            {Object.entries(curve.types)
              .map(([t, n]) => `${t === "Sorcery" ? "Sorceries" : t + "s"} ${n}`)
              .join(" · ")}
          </p>
        </div>
        <div className="space-y-4 rounded-lg border border-hairline bg-surface p-5">
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3">
            {stats.map(([label, v, why]) => (
              <div key={label} title={why} className="cursor-help">
                <dt className="text-xs text-ink-muted">{label}</dt>
                <dd className="tm-figure">{v}</dd>
              </div>
            ))}
          </dl>
          {Object.keys(curve.want).length > 0 && (
            <div>
              <h3 className="text-xs text-ink-muted">Colored sources (have / want)</h3>
              <div className="mt-2 flex flex-wrap gap-4">
                {[...colors].filter((c) => curve.want[c]).map((c) => (
                  <span key={c} className="flex items-center gap-1.5 text-sm">
                    <ManaPips colors={[c]} />
                    <span className={cn("tm-mono", curve.sources[c] < curve.want[c] && "text-caution")}>
                      {curve.sources[c]}/{curve.want[c]}
                    </span>
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

const NEW = "rounded-full bg-mint-tint font-semibold text-mint-text";

/** An imported list's own cards to buy aren't new to it: only what was swapped in since is. Nor is the commander to any deck. */
const Imported = createContext(false);
/** The commander's name, "A + B" for partners. */
const Lead = createContext("");
const OpenTile = createContext<(card: PCard) => void>(() => {});
function useBuyLabel(card: PCard) {
  const imported = useContext(Imported);
  const lead = useContext(Lead).split(" + ").includes(card.name); // a partner is a card among the 99 too
  return lead || card.role === "commander" || (imported && !card.replaces) ? "To buy" : "New";
}

/** isNew: a card this deck still has to buy. */
function CardTile({ card, tag, small, isNew, className }: { card: PCard; tag?: string | null; small?: boolean; isNew?: boolean; className?: string }) {
  const open = useContext(OpenTile);
  const label = useBuyLabel(card);
  return (
    <button type="button" onClick={() => open(card)} title={card.name} className={cn("group block w-full min-w-0 self-start text-left", className)}>
      <Thumb
        card={card}
        className={cn("w-full transition-transform duration-[160ms] ease-[cubic-bezier(0.2,0,0,1)] group-hover:-translate-y-1", small ? "rounded-sm" : "rounded-md")}
      />
      {!small && <span className="mt-1.5 block truncate text-xs">{card.name}</span>}
      {isNew && (
        <span title="To buy" className={cn(NEW, "mt-1 block w-fit px-2 py-0.5 text-xs")}>
          {label}
        </span>
      )}
      {tag && (
        <span
          title={tag}
          className={cn(
            "mt-1 block w-fit max-w-full border border-border-strong py-0.5 text-xs font-semibold",
            // Small tiles are 45 to 60px wide on a phone: the tag wraps there rather than being cut to "La…".
            small ? "rounded-md px-1 sm:px-2" : "truncate rounded-full px-2 whitespace-nowrap",
          )}
        >
          {tag}
        </span>
      )}
    </button>
  );
}

function TypeGroup({ title, n, children }: { title: string; n: number; children: React.ReactNode }) {
  return (
    <section className="mb-5 break-inside-avoid">
      <h3 className="border-b border-hairline pb-1.5 font-semibold">
        {title} <span className="tm-mono text-sm font-normal text-ink-muted">({n})</span>
      </h3>
      <div className="divide-y divide-hairline/60">{children}</div>
    </section>
  );
}

/** One decklist line, Moxfield-style: quantity, name, mana cost. Hover shows the card; Replace floats over the cost. */
function DeckLine({ card: c, where, ctx, fixed }: { card: PCard; where: string; ctx: LineCtx; fixed?: boolean }) {
  const key = `${where}:${c.name}`;
  const isNew = ctx.fresh.has(c.name);
  const buyLabel = useBuyLabel(c);
  const open = ctx.noteFor === key;
  const canEdit = !(c.qty || fixed || ctx.frozen);
  const row = (
    <div
      className="flex min-h-11 items-center gap-3 sm:min-h-9 sm:py-1"
      onMouseEnter={(e) => !open && ctx.setHover({ card: c, rect: e.currentTarget.getBoundingClientRect() })}
      onMouseLeave={() => ctx.setHover(null)}
    >
      <span className="tm-mono w-5 shrink-0 text-right text-sm text-ink-muted">{c.qty ?? 1}</span>
      <a
        href={`https://scryfall.com/search?q=${encodeURIComponent(`!"${c.name}"`)}`}
        target="_blank"
        rel="noreferrer"
        className="min-w-0 flex-1 break-words hover:underline max-sm:py-2.5"
        onClick={(e) => {
          if (e.metaKey || e.ctrlKey || e.shiftKey) return; // new tab / window: Scryfall, as before
          e.preventDefault();
          ctx.setHover(null);
          ctx.open(c, canEdit ? (note) => (note ? ctx.onNote(c.name, note) : ctx.onReplace(c.name)) : undefined);
        }}
      >
        {c.name}
      </a>
      {c.buy && (
        <span title="To buy" className={cn(NEW, "shrink-0 px-2 py-0.5 text-xs")}>
          {buyLabel}
        </span>
      )}
      {isMdfcLand(c) && (
        <span title="A spell with a land on the back: counts toward your lands" className="shrink-0 rounded-sm bg-surface-alt px-1 text-xs font-semibold text-ink-muted">
          Land
        </span>
      )}
      {isNew && !c.buy && <span className={cn(NEW, "shrink-0 px-2 py-0.5 text-xs")}>New</span>}
      {c.cost && <ManaCost cost={c.cost} />}
    </div>
  );
  if (!canEdit) return row;
  return (
    <div className={`group ${isNew ? "-mx-2 rounded-md bg-mint-tint px-2" : ""}`}>
      <div className="relative">
        {row}
        {ctx.pending === c.name ? (
          <span className="absolute top-1/2 right-0 -translate-y-1/2 bg-surface pl-2 text-xs">
            <Working>Working</Working>
          </span>
        ) : (
          !open && (
            <div className="absolute top-1/2 right-0 flex -translate-y-1/2 bg-surface pl-2 opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100 [@media(hover:none)]:hidden">
              <button
                type="button"
                disabled={ctx.held}
                onClick={() => {
                  ctx.setHover(null);
                  ctx.setNoteFor(key);
                }}
                className={cn(btn("quiet", "sm"), "h-7! bg-surface! px-2! text-xs!")}
              >
                Replace
              </button>
            </div>
          )
        )}
      </div>
      {open && (
        <ReplaceForm
          className="pb-2"
          onClose={() => ctx.setNoteFor(null)}
          onReplace={(note) => (note ? ctx.onNote(c.name, note) : ctx.onReplace(c.name))}
        />
      )}
    </div>
  );
}

/** The card image beside a hovered or focused card, with why it's in the deck. Each fact once: `why` already names the plan
 * steps, so the step's own tag shows only on a card without one. A card that replaced another shows the old one, faded. */
function CardPreview({ card, rect, tag, replaced }: { card: PCard; rect: DOMRect; tag: string | null; replaced: Replaced | null }) {
  const W = replaced ? 320 : 240;
  const H = replaced ? 260 + 120 : 340 + 110;
  const vw = window.innerWidth;
  const right = rect.right + 16 + W < vw;
  const side = right || rect.left - 16 - W > 0;
  // Beside the row where there's room; on a phone, centred above or below it.
  const left = side ? (right ? rect.right + 16 : rect.left - 16 - W) : (vw - W) / 2;
  const top = side
    ? Math.max(72, Math.min(rect.top + rect.height / 2 - H / 2, window.innerHeight - H - 8))
    : rect.top > H + 16
      ? rect.top - H - 8
      : Math.min(rect.bottom + 8, window.innerHeight - H - 8);
  const extra = tag && !card.why?.toLowerCase().includes(tag.toLowerCase()) ? tag : null;
  const why = whyOf(card, replaced);
  return (
    <div className="pointer-events-none fixed z-50 space-y-3 rounded-xl border border-border-strong bg-surface-alt p-3 shadow-xl" style={{ left, top, width: W }}>
      {replaced ? (
        <>
          <div className="flex items-center justify-center gap-2">
            {replaced.image && <Thumb card={replaced} className="w-[104px] rounded-md opacity-50 grayscale" />}
            {replaced.image && <span aria-hidden className="text-ink-muted">→</span>}
            <Thumb card={card} className="w-[156px] rounded-md" />
          </div>
          <p className="text-sm">
            {replacedLine(card.name, replaced)}
            {card.buy && <> · <Num>{money(card.usd)}</Num></>}
          </p>
        </>
      ) : (
        <Thumb card={card} className="w-full rounded-lg" />
      )}
      {((card.buy && !replaced) || extra) && (
        <p className="flex flex-wrap gap-1 text-xs font-semibold">
          {card.buy && !replaced && <span className="rounded-full border border-border-strong px-2 py-0.5">To buy, {money(card.usd)}</span>}
          {extra && <span className="rounded-full border border-border-strong px-2 py-0.5">{extra}</span>}
        </p>
      )}
      {why && <p className="text-xs leading-snug text-ink">{why}</p>}
    </div>
  );
}

type AddRow = PCard & { delta: number };
type AddOptions = { card: PCard; cuts: Cut[] };

/** Add any card: pick one, see the three cards it could replace, best cut first.
 *  Below the search, owned cards worth a look, best first. */
function AddCards({
  slug,
  commander,
  cards,
  colors,
  version,
  busy,
  onAdd,
}: {
  slug: string;
  commander: string;
  /** The deck's nonland cards, by name. */
  cards: string[];
  colors: string;
  version: string;
  busy: boolean;
  onAdd: (card: string, cut: string) => void;
}) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<{ name: string; owned: boolean; usd: number | null }[]>([]);
  const [opts, setOpts] = useState<AddOptions | null>(null);
  const [loading, setLoading] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [others, setOthers] = useState<AddRow[]>([]);
  const [searching, setSearching] = useState(false);

  useEffect(() => {
    setOpts(null);
    brew<{ valuable: AddRow[]; near: AddRow[] }>("potential_adds", { slug })
      .then((r) => setOthers([...r.valuable, ...r.near].sort((a, b) => b.delta - a.delta).slice(0, 8)))
      .catch(() => setOthers([]));
  }, [slug, version]);

  useEffect(() => {
    if (q.trim().length < 2) return setHits([]);
    let live = true; // a reply to an earlier search changes nothing
    const t = setTimeout(() => {
      brew<{ cards: typeof hits }>("card_search", { slug, q, colors })
        .then((r) => {
          if (!live) return;
          setErr(null);
          setHits(r.cards);
        })
        .catch((e) => {
          if (!live) return;
          setErr(e instanceof Error ? e.message : "Couldn't search.");
          setHits([]);
        });
    }, 200);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [slug, q, colors]);

  async function pick(name: string) {
    setQ("");
    setHits([]);
    setErr(null);
    setSearching(false);
    setLoading(name);
    try {
      setOpts(await brew<AddOptions>("add_options", { slug, card: name }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Couldn't check that card.");
      setOpts(null);
    } finally {
      setLoading(null);
    }
  }

  const replaceWith = (cut: string) => {
    onAdd(opts!.card.name, cut);
    setOpts(null);
    setSearching(false);
  };

  return (
    <section className="mt-4 rounded-lg border border-hairline bg-surface px-5 py-4 text-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-semibold">Add a card</h3>
        <p className="text-xs text-ink-muted">Any card in these colors. You pick what it replaces.</p>
      </div>
      <div className="relative mt-3 max-w-[420px]">
        <input
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setErr(null);
          }}
          onKeyDown={(e) => e.key === "Enter" && hits[0] && pick(hits[0].name)}
          placeholder="Search a card"
          aria-label="Search a card to add"
          className="h-11 w-full rounded-md border border-border-strong bg-surface px-3 focus:border-action sm:h-9"
        />
        {hits.length > 0 && (
          <ul className="absolute inset-x-0 top-full z-20 mt-1 overflow-hidden rounded-md border border-border-strong bg-surface shadow-lg">
            {hits.map((h) => (
              <li key={h.name}>
                <button type="button" onClick={() => pick(h.name)} className="flex min-h-11 w-full items-center gap-2 px-3 py-1.5 text-left hover:bg-surface-alt sm:min-h-9">
                  <span className="flex-1">{h.name}</span>
                  {h.owned ? <span className="text-xs text-mint-text">Owned</span> : <span className="tm-mono text-xs text-ink-muted">{money(h.usd)}</span>}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      {loading && (
        <p className="mt-3">
          <Working>Checking {loading}</Working>
        </p>
      )}
      {err && <p className="mt-3 text-destructive">{err}</p>}
      {opts && !loading && (
        <div className="mt-3 flex gap-4 rounded-md border border-hairline p-3">
          <Thumb card={opts.card} className="w-20 shrink-0 self-start rounded-sm" />
          <div className="min-w-0 flex-1">
            <div className="flex items-baseline justify-between gap-2">
              <span className="font-semibold">{opts.card.name}</span>
              <button type="button" onClick={() => setOpts(null)} className={btn("muted", "sm")}>
                Close
              </button>
            </div>
            <p className="text-xs text-ink-muted">
              {opts.card.why} {opts.card.buy ? `To buy, ${money(opts.card.usd)}.` : "You own it."}
            </p>
            <p className="mt-2 text-xs font-semibold">Replace one of these, best cut first:</p>
            <div className="mt-1 flex flex-wrap gap-2">
              {opts.cuts.map((x) => (
                <button
                  key={x.card.oid}
                  type="button"
                  disabled={busy}
                  title={x.card.why}
                  onClick={() => replaceWith(x.card.name)}
                  className="rounded-md border border-border-strong px-2.5 py-1.5 text-left hover:bg-surface-alt disabled:opacity-50"
                >
                  <span className="block text-xs font-semibold">{x.card.name}</span>
                  <span className="block text-xs text-ink-muted">{verdict(x.delta)}</span>
                  {tradeLine(x, commander) && <span className="block text-xs text-ink-muted">{tradeLine(x, commander)}</span>}
                </button>
              ))}
              <button type="button" aria-expanded={searching} disabled={busy} onClick={() => setSearching((v) => !v)} className={cn(btn("quiet", "sm"), "max-sm:h-11!")}>
                Other
              </button>
            </div>
            {searching && <DeckSearch names={cards} label={`The card ${opts.card.name} replaces`} onPick={replaceWith} />}
          </div>
        </div>
      )}
      {others.length > 0 && (
        <div className="mt-4">
          <h4 className="font-semibold">Other cards to consider</h4>
          <ul className="mt-1 grid gap-x-8 lg:grid-cols-2">
            {others.map((r) => (
              <li key={r.oid} className="min-w-0 border-t border-hairline">
                <button type="button" onClick={() => pick(r.name)} className="flex min-h-11 w-full min-w-0 items-center gap-2 text-left hover:text-action sm:min-h-9">
                  <span className="max-w-[55%] shrink-0 truncate font-medium">{r.name}</span>
                  <span className="min-w-0 flex-1 truncate text-xs text-ink-muted">{whyOf(r, r.replaces ? { name: r.replaces, image: null } : null)}</span>
                  {verdict(r.delta) === "better" && <span className="shrink-0 text-xs text-mint-text">better</span>}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

export function DeckList() {
  const [decks, setDecks] = useState<DeckLite[] | null>(null);
  useEffect(() => {
    brew<{ decks: DeckLite[] }>("decks").then((r) => setDecks(r.decks)).catch(() => setDecks([]));
  }, []);
  return (
    <div className="space-y-6">
      <div>
        <Eyebrow>Decks</Eyebrow>
        <h1 className="tm-h1">Your decks</h1>
      </div>
      {decks?.length === 0 && (
        <p className="text-ink-muted">
          No decks yet. <Link href="/" className="text-primary hover:underline">Build one</Link>.
        </p>
      )}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {decks?.map((d) => (
          <Link key={d.slug} href={`/decks/${d.slug}`} className="rounded-lg border border-hairline bg-surface p-3 hover:bg-surface-alt">
            <Thumb card={d.commander} />
            <div className="mt-2 font-semibold leading-tight">{d.commander.name}</div>
            <div className="mt-1 flex items-center gap-2 text-xs text-ink-muted">
              <Pips ci={d.colors} /> {d.theme_label} · <span className="tm-mono">{money(d.spend)}</span>
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}

/** The one result of a combo worth reading first: Spellbook lists "Near-infinite artifact ETB" before "Infinite card draw". */
const RESULT_ORDER = ["loses the game", "wins the game", "damage", "lifeloss", "mill", "mana", "card draw", "draw", "lifegain"];
function result(how: string) {
  const parts = how.split(",").map((x) => x.trim()).filter(Boolean);
  const hit = RESULT_ORDER.map((k) => parts.find((p) => p.toLowerCase().includes(k))).find(Boolean);
  return cap(hit ?? parts[0] ?? "") + ".";
}

/** "Sorin of House Markov // Sorin, Ravenous Neonate" -> "Sorin of House Markov"; "Vito, Thorn of the Dusk Rose" -> "Vito". */
function short(name: string) {
  return name.split(" // ")[0].split(",")[0];
}

/** The win step of a combo deck: the top combo's pieces, what it does, and the rest behind a hover. */
function ComboStep({ combos }: { combos: Combo[] }) {
  const [top, ...rest] = combos;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex max-w-[340px] gap-2">
        {top.tiles.slice(0, 3).map((c) => (
          <div key={c.name} className="min-w-0 flex-1">
            <CardTile card={c} small />
          </div>
        ))}
      </div>
      <p className="text-xs text-ink-muted">{result(top.how)}</p>
      {rest.length > 0 && (
        <div className="group relative w-fit">
          <button
            type="button"
            className="tm-chip"
          >
            +{rest.length} more combo{rest.length > 1 ? "s" : ""}
          </button>
          <div className="invisible absolute bottom-full left-0 z-20 mb-2 w-80 rounded-lg border border-hairline bg-surface p-4 text-left opacity-0 shadow-lg transition-opacity group-focus-within:visible group-focus-within:opacity-100 group-hover:visible group-hover:opacity-100">
            <ul className="flex flex-col gap-2 text-sm">
              {combos.map((c) => (
                <li key={c.cards.join("+")}>
                  <span className="font-semibold">{c.cards.map(short).join(" + ")}</span>
                  <span className="block text-xs text-ink-muted">{result(c.how)}</span>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-xs text-ink-muted">From Commander Spellbook. Upgrade never cuts a combo piece.</p>
          </div>
        </div>
      )}
    </div>
  );
}

/** The other saved versions of a player's own deck, as links: from their list, its $50 upgrade and a Transmute built
 *  from scratch; from the Transmute build, its own $50 upgrade; from either upgrade, the deck it came from. The server
 *  leaves out what this viewer can't open: on the showcase the owner's own list, so there the builds go by plain names. */
function VariantLinks({ deck }: { deck: Deck }) {
  const base = useDeckBase();
  const whose = useWhose();
  const v = deck.variants ?? {};
  const links: [string, string, string][] = [];
  if (deck.slug === v.list) {
    if (v.list_up) links.push([v.list_up, "$50 upgrade", "Your list with up to $50 of swaps and buys; every other card stays"]);
    if (v.scratch) links.push([v.scratch, "Transmute from scratch", "The best deck for this commander from your binder, ignoring this list"]);
  } else if (deck.slug === v.list_up) {
    if (v.list) links.push([v.list, "← Your list", "The deck as you built it"]);
  } else if (deck.slug === v.scratch) {
    if (v.scratch_up) links.push([v.scratch_up, v.list ? "$50 upgrade" : "Upgrade", "This build with a few bought cards"]);
    if (v.list) links.push([v.list, "← Your list", "The deck as you built it"]);
  } else if (deck.slug === v.scratch_up) {
    if (v.scratch) links.push([v.scratch, v.list ? "← Transmute from scratch" : "← Free build", `The same build from ${whose} binders only`]);
    if (v.list) links.push([v.list, "← Your list", "The deck as you built it"]);
  }
  return (
    <>
      {links.map(([href, label, title]) => (
        <Link key={href} href={`${base}/${href}`} title={title} className={btn("quiet")}>
          {label}
        </Link>
      ))}
    </>
  );
}

/** A spell with a land on its back (MDFC): it counts as a land, but the decklist files it by its front. */
function isMdfcLand(c: PCard) {
  if (c.role === "land") return false;
  const [front, back] = (c.type ?? "").split("//");
  return !!back && back.includes("Land") && !front.includes("Land");
}

/** What an empty support section means, in a line, rather than a blank card. */
function emptyLine(role: string, commander: string, plan: Plan | null, canAdd: boolean) {
  const who = commander.split(",")[0];
  if (role === "wipe")
    return canAdd ? "None in this build. Add one with \u201cAdd a card\u201d below if your table needs it." : "None in this build. Some tables call for one.";
  if (role === "protection") return `None in this build, so ${who} has no way to dodge removal.`;
  if (role === "removal") return "None in this build. Worth adding a few: every table has something to answer.";
  return plan ? "None in this build." : "None yet.";
}

/** The deck page's shape while it opens: header, score and the fantasy panel, softly lit. */
function DeckSkeleton() {
  return (
    <div className="space-y-10" aria-busy>
      <Working>Opening the deck</Working>
      <div className="flex flex-col gap-6 sm:flex-row sm:gap-8">
        <div className="tm-skel aspect-[488/680] w-32 shrink-0 rounded-md sm:w-40" />
        <div className="flex-1 space-y-3">
          <div className="tm-skel h-10 w-3/4" />
          <div className="tm-skel h-5 w-1/3" />
          <div className="mt-6 flex gap-2">
            <div className="tm-skel h-11 w-28" />
            <div className="tm-skel h-11 w-40" />
          </div>
        </div>
      </div>
      <div data-theme="midnight" className="rounded-xl bg-surface p-6 sm:p-10">
        <div className="tm-skel h-4 w-24" />
        <div className="tm-skel mt-5 h-9 w-5/6" />
        <div className="tm-skel mt-3 h-9 w-2/3" />
        <div className="mt-8 grid grid-cols-2 gap-4 sm:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="tm-skel aspect-[488/680] max-w-[160px] rounded-sm" />
          ))}
        </div>
      </div>
    </div>
  );
}
