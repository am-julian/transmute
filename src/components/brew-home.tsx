"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, useTransition } from "react";
import { cn } from "cn";
import { CODE_NOTE, Locked, useAskCode, useGuest, useReadOnly, useWhose } from "@/components/locked";
import Link from "next/link";
import { BracketMini, BracketScale, brew, BrewError, btn, deckLabel, Eyebrow, money, Num, Pips, shortDate, Thumb, type Readout } from "@/components/brew-ui";
import { DemoPicker, inOrder, type Ready } from "@/components/demo-picker";
import { Dialog, DialogContent, DialogTitle, useBackToClose } from "@/components/ui/dialog";
import { STAGES, Transmuting, Working, type PlanFor, type Stage } from "@/components/transmuting";

type Hit = { name: string; ci: string; image: string | null; owned: boolean; type: string; decks?: number };
/** via: the other word for it that was typed ("draw matters" for Wheels). part: only the start of a creature type was. */
type Style = { key: string; label: string; via?: string; part?: boolean };
type Option = { kind: "style"; style: Style } | { kind: "commander"; hit: Hit } | { kind: "free"; text: string };
type Scout = { readouts: Readout[]; playstyle: Style | null };
/** What's running: the title and stages the Transmuting card shows while it works ("open" and "budget" show on the reveal card). */
type Busy = { title: string; stages: Stage[]; kind: "reveal" | "playstyle" | "build" | "open" | "budget"; plan?: PlanFor; budget?: number };

/** What a deck may cost beyond the cards already owned. Guests and raters get two (pinnedBudget in src/lib/access.ts). */
const BUDGETS = [0, 25, 50, 100, 250];
const FEW_BUDGETS = [0, 100];

/** The pipeline's "no stored plan" error for a guest (pipeline/api.py): a code opens it. */
const NOT_IN_DEMO = "in the demo yet";
/** The commander a guest asked for when the code prompt opened (sessionStorage), and how long it's worth resuming. */
const RESUME = "tm_resume";
const RESUME_MS = 10 * 60 * 1000;

export function BrewHome() {
  const whose = useWhose();
  const guest = useGuest();
  const askCode = useAskCode();
  // The public demo builds the commanders whose game plan is already written: offer them, so nobody has to guess.
  const [ready, setReady] = useState<Ready[]>([]);
  useEffect(() => {
    if (guest) brew<{ commanders: Ready[] }>("demo_commanders").then((r) => setReady(r.commanders)).catch(() => {});
  }, [guest]);
  const router = useRouter();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[]>([]);
  const [styles, setStyles] = useState<Style[]>([]);
  const [active, setActive] = useState(0);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<Busy | null>(null);
  const submitting = useRef(false);
  const running = useRef(false);
  const [opening, startOpening] = useTransition();
  const [built, setBuilt] = useState<Busy | null>(null); // the build whose deck page is opening
  const now = busy ?? (opening ? built : null);
  const working = now?.kind === "open" || now?.kind === "budget" ? null : now; // what gets the Transmuting card
  const [error, setError] = useState<{ message: string; suggestions: string[] } | null>(null);
  const [style, setStyle] = useState<Style | null>(null); // playstyle context: commanders get checked against it
  const [readouts, setReadouts] = useState<Readout[]>([]);
  const [focus, setFocus] = useState<{ name: string; reveal: boolean } | null>(null);
  // The playstyle panel was closed while it worked. The ref is for the work itself, which outlives a render.
  const [aside, setAside] = useState(false);
  const asideNow = useRef(false);
  const putAside = (v: boolean) => {
    asideNow.current = v;
    setAside(v);
  };
  const [show, setShow] = useState<"all" | "owned">("all");
  const [top, setTop] = useState(0); // how many commanders the playstyle list came with
  const seq = useRef(0);
  const box = useRef<HTMLInputElement>(null);
  // The query the shown results are for: Enter before they arrive searches first, so "Ghalta" + Enter is Ghalta.
  const [searched, setSearched] = useState("");
  // Eval mode hides scores everywhere, readouts included.
  const [evalActive, setEvalActive] = useState(false);
  useEffect(() => {
    if (guest) return; // the eval is for people with a sign-in
    brew<{ active?: boolean }>("eval_state")
      .then((r) => setEvalActive(!!r.active))
      .catch(() => {});
  }, [guest]);

  useEffect(() => {
    const id = ++seq.current;
    if (q.trim().length < 2) {
      setHits([]);
      setStyles([]);
      setSearched("");
      return;
    }
    const t = setTimeout(() => {
      brew<{ commanders: Hit[]; playstyles: Style[] }>("search_commanders", { q })
        .then((r) => {
          if (id === seq.current) {
            setHits(r.commanders);
            setStyles(r.playstyles ?? []);
            setSearched(q);
            setActive(0);
          }
        })
        .catch(() => {});
    }, 150);
    return () => clearTimeout(t);
  }, [q]);

  // Before a guest has typed enough to search, the box lists what the demo can build.
  const browsing = guest && q.trim().length < 2;
  const isReady = (name: string) => ready.some((r) => r.name === name);
  /** For a guest, the commanders that need no code come first among equally good matches. The search returns only its
   * top few, so ready ones it cut are put back. */
  function rank(found: Hit[], text: string) {
    if (!guest) return found;
    const t = text.trim().toLowerCase();
    const at = (h: Hit) => (h.name.toLowerCase().startsWith(t) ? 0 : 2) + (isReady(h.name) ? 0 : 1);
    const cut = ready.filter((r) => r.name.toLowerCase().includes(t) && !found.some((h) => h.name === r.name)).map((r) => ({ ...r, owned: false }));
    return [...found, ...cut].sort((a, b) => at(a) - at(b)).slice(0, Math.max(found.length, 8));
  }
  // With a playstyle's list open, the box looks for a commander to build that way. A guest's are ready as themselves only.
  const building = !guest && style && readouts.length > 0;
  /** Playstyles, then commanders. "kre" may be Kree or Krenko: when only the start of a creature type was typed, the
   * best commander whose name starts that way goes first, so Enter takes it. */
  function order(found: Style[], commanders: Hit[], text: string): Option[] {
    const rows = rank(commanders, text).map((h) => ({ kind: "commander" as const, hit: h }));
    const lead = rows[0]?.hit.name.toLowerCase().startsWith(text.trim().toLowerCase()) ? 1 : 0;
    const as = (part: boolean) => (building ? [] : found).filter((s) => !!s.part === part).map((s) => ({ kind: "style" as const, style: s }));
    return [...as(false), ...rows.slice(0, lead), ...as(true), ...rows.slice(lead)];
  }
  const options: Option[] = browsing
    ? ready.filter((r) => r.name.toLowerCase().includes(q.trim().toLowerCase())).map((r) => ({ kind: "commander" as const, hit: { ...r, owned: false } }))
    : [
        ...order(styles, hits, q),
      ];
  const fresh = !browsing && searched === q;
  if (fresh && !building && q.trim().length >= 3 && !styles.length && !hits.some((h) => h.name.toLowerCase() === q.trim().toLowerCase())) {
    options.push({ kind: "free", text: q.trim() });
  }

  // The query stays in the box while it runs and when it fails, so a typo is one edit away; it clears on success.
  async function run(what: Busy, fn: () => Promise<void>) {
    if (running.current) return; // busy state lags a render: a quick second click or Enter must not start a second run
    running.current = true;
    putAside(false);
    setOpen(false);
    setBusy(what);
    setError(null);
    try {
      await fn();
      setQ("");
    } catch (e) {
      if (guest && e instanceof Error && e.message.includes(NOT_IN_DEMO)) needsCode(what.title);
      else
        setError({
          message: e instanceof Error ? e.message : "That didn't work. Try again.",
          suggestions: e instanceof BrewError ? e.suggestions : [],
        });
    } finally {
      running.current = false;
      setBusy(null);
      if (asideNow.current) setFocus(null); // closed meanwhile: what came back is in the list
      putAside(false);
    }
  }

  /** A guest asked for a commander with no stored plan: Claude would write one, so ask for a code. The commander is
   * remembered for a few minutes, so the page they land on once signed in carries on with it (below). */
  function needsCode(name: string, as?: Style) {
    sessionStorage.setItem(RESUME, JSON.stringify({ name, as, at: Date.now() }));
    setOpen(false);
    setError(null); // from an earlier search
    askCode();
  }

  // Signed in from the code prompt: look up the commander they had asked for as a guest.
  const resumed = useRef(false);
  useEffect(() => {
    if (guest || resumed.current) return;
    resumed.current = true;
    const kept = sessionStorage.getItem(RESUME);
    sessionStorage.removeItem(RESUME);
    if (!kept) return;
    try {
      const { name, as, at } = JSON.parse(kept) as { name?: unknown; as?: Style; at?: unknown };
      if (typeof name === "string" && typeof at === "number" && Date.now() - at < RESUME_MS) {
        setQ(name);
        check(name, typeof as?.key === "string" ? as : undefined);
      }
    } catch {}
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [guest]);

  function pickStyle(text: string) {
    return run({ title: text, stages: STAGES.playstyle(text), kind: "playstyle" }, async () => {
      const r = await brew<Scout>("scout", { playstyle: text });
      if (!r.readouts.length) throw new Error(`No commander fits ${r.playstyle?.label ?? text} yet. Try another playstyle.`);
      setStyle(r.playstyle);
      setReadouts(r.readouts);
      setFocus(null);
      setShow("all");
      setTop(r.readouts.length);
    });
  }

  function switchStyle() {
    setError(null);
    setStyle(null);
    setReadouts([]);
    setFocus(null);
    setShow("all");
    setQ("");
    box.current?.focus();
  }

  /** `asked`: the playstyle a guest had open when they were asked for a code. Its list is gone, so only the card shows. */
  function check(name: string, asked?: Style) {
    // A guest's commanders are ready as themselves, not as a playstyle: picking one leaves the playstyle list.
    const listed = guest ? null : style;
    const as = asked ?? listed;
    if (guest && ready.length && !isReady(name)) return needsCode(name); // known before asking: no wait first
    return run({ title: name, stages: STAGES.reveal(name, as?.label), kind: "reveal", plan: { commander: name, playstyle: as?.key } }, async () => {
      const r = await brew<Scout>("scout", { commander: name, playstyle: as?.key });
      const got = r.readouts[0];
      setReadouts((cur) => (listed ? [got, ...cur.filter((x) => x.commander.name !== got.commander.name)] : [got]));
      setFocus({ name: got.commander.name, reveal: true });
      if (!listed) setStyle(null);
    });
  }

  /** The same commander with money to spend: the card shows that deck's bracket and cards, and Reveal builds that one. */
  function spend(r: Readout, budget: number) {
    return run({ title: r.commander.name, stages: [], kind: "budget", budget }, async () => {
      const got = (await brew<Scout>("scout", { commander: r.commander.name, playstyle: r.playstyle, budget })).readouts[0];
      setReadouts((cur) => cur.map((x) => (x.commander.name === got.commander.name ? got : x)));
    });
  }

  function build(r: Readout) {
    const mode = r.budget ? "finish" : "free"; // "finish" is the pipeline's key for a deck with cards to buy
    if (guest && r.source !== "claude") return needsCode(r.commander.name, style ?? undefined); // from a playstyle's list: no stored plan
    if (opening) return; // the last build is still opening: a second click would save a second deck
    // A scored card's deck was already built once, so Reveal waits on its button. A quick estimate from a playstyle list
    // is new work, where Claude may still have the plan to write.
    const kind = r.basis === "deck" && r.source === "claude" ? "open" : "build";
    const what: Busy = { title: r.commander.name, stages: STAGES.build(r.commander.name, mode === "finish"), kind, plan: { commander: r.commander.name, playstyle: r.playstyle } };
    return run(what, async () => {
      // new: a commander can have many decks, so a fresh Reveal saves beside the ones already built.
      const deck = await brew<{ slug: string; valid: boolean; errors: string[] }>("brew", {
        commander: r.commander.name,
        playstyle: r.playstyle,
        mode,
        budget: r.budget || undefined,
        new: true,
      });
      if (!deck.valid) throw new Error(deck.errors.join("; "));
      setBuilt(what);
      startOpening(() => router.push(`/decks/${deck.slug}?transmuted=1`));
    });
  }

  /** The arrow keys: the list scrolls, so keep the marked row in view. */
  function moveTo(i: number) {
    setActive(i);
    document.getElementById(`brew-opt-${i}`)?.scrollIntoView({ block: "nearest" });
  }

  /** Text that's no commander's name: a playstyle, unless the box is looking for a commander to build as one. */
  function free(text: string) {
    if (building) setError({ message: `No commander matches \u201c${text}\u201d.`, suggestions: [] });
    else pickStyle(text);
  }

  function choose(o: Option | undefined) {
    if (!o) {
      if (q.trim()) free(q.trim());
      return;
    }
    if (o.kind === "style") pickStyle(o.style.key);
    else if (o.kind === "free") pickStyle(o.text);
    else check(o.hit.name);
  }

  // Nothing by that name: a few things to try. A guest can't build a playstyle, so they get commanders that are ready.
  const instead = !error?.suggestions.length ? [] : (guest ? inOrder(ready).map((r) => r.name) : error.suggestions).slice(0, 6);
  const focused = focus ? readouts.find((r) => r.commander.name === focus.name) ?? null : null;
  const list = style && readouts.length > 0;
  // On a playstyle's list the card opens over it: beside it on a computer, from the bottom on a phone.
  const inPanel = !!list && !aside && (!!focused || (!!working && working.kind !== "playstyle"));
  // Work goes on behind a closed panel. A deck whose page is opening doesn't stay behind: closing would call that off.
  const closePanel = useBackToClose(inPanel, () => (running.current ? putAside(true) : setFocus(null)), !opening);
  const notice = error && (
    <div role="alert" className="mx-auto mt-5 max-w-2xl text-left max-sm:max-w-[320px]">
      <p>{error.message}</p>
      {instead.length > 0 && (
        <ul className="mt-3 grid gap-x-6 sm:grid-cols-2">
          {instead.map((name) => (
            <li key={name}>
              <button type="button" onClick={() => (guest ? check(name) : pickStyle(name))} className={btn("link")}>
                {name}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
  const card = focused && (
    <RevealCard
      key={focused.commander.name}
      r={focused}
      reveal={focus!.reveal}
      panel={!!list}
      busy={!!now}
      opening={now?.kind === "open" && now.title === focused.commander.name}
      trying={now?.kind === "budget" ? now.budget : undefined}
      onBuild={build}
      onSpend={spend}
    />
  );

  return (
    <div className="space-y-16" data-eval={evalActive ? "on" : undefined}>
      <section className={cn("mx-auto max-w-5xl text-center max-sm:px-2", readouts.length ? "pt-2" : "pt-8 sm:pt-16", working && "max-sm:pt-0")}>
        {!readouts.length && (
          <div className={cn("mx-auto max-sm:max-w-[320px]", working && "max-sm:hidden")}>
            <h1 className="tm-h1 text-balance sm:tm-display">
              The cards you have are the deck you want.
            </h1>
            <p className="mx-auto mt-5 max-w-3xl text-lg leading-7 text-balance text-ink-muted">
              {/* A guest's builds need a stored plan, and almost none exist for a commander as a playstyle. */}
              {guest
                ? "Pick a commander, and watch Transmute build a deck for it from a sample collection."
                : "Name a commander or playstyle, and Transmute will build the best deck it can from your collection."}
            </p>
          </div>
        )}

        <form
          className={cn("relative mx-auto max-w-2xl text-left max-sm:max-w-[320px]", working ? "sm:mt-10" : "mt-10")}
          onSubmit={async (e) => {
            e.preventDefault();
            // One submit at a time: a second Enter while this one looks up or runs would start a second scout.
            if (busy || submitting.current) return;
            if (!q.trim()) {
              box.current?.focus();
              return setOpen(true);
            }
            if (fresh) return choose(options[active]);
            // Too short to search, and the list is from an older query: don't open a result for text no longer typed.
            if (q.trim().length < 2) return;
            // Results for this text haven't arrived: look now and take the best match, as the list would have.
            submitting.current = true;
            try {
              const r = await brew<{ commanders: Hit[]; playstyles: Style[] }>("search_commanders", { q }).catch(() => null);
              choose(r ? order(r.playstyles ?? [], r.commanders, q)[0] : undefined);
            } finally {
              submitting.current = false;
            }
          }}
        >
          <div className="flex gap-2">
            {/* The list is as wide as the field; on phones, as the whole form. */}
            <div className="min-w-0 flex-1 sm:relative">
            <input
              ref={box}
              autoFocus
              role="combobox"
              aria-expanded={open && options.length > 0 && !busy}
              aria-controls="brew-options"
              aria-autocomplete="list"
              aria-activedescendant={open && options.length > 0 ? `brew-opt-${active}` : undefined}
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setActive(0);
                setOpen(true);
              }}
              onFocus={() => !browsing && setOpen(true)} // the page focuses the box itself: a guest's list waits for a click
              onClick={() => setOpen(true)}
              onBlur={() => setTimeout(() => setOpen(false), 120)}
              onKeyDown={(e) => {
                if (e.key === "ArrowDown") {
                  e.preventDefault();
                  if (!open) setOpen(true);
                  else moveTo(Math.min(active + 1, options.length - 1));
                } else if (e.key === "ArrowUp") {
                  e.preventDefault();
                  moveTo(Math.max(active - 1, 0));
                } else if (e.key === "Enter" && browsing && open && options[active]) {
                  e.preventDefault(); // too short to search, so the form wouldn't take it
                  choose(options[active]);
                } else if (e.key === "Escape") setOpen(false);
              }}
              disabled={!!busy}
              aria-label="Commander or playstyle"
              placeholder={building ? `Build any commander as ${style.label}` : guest ? "Search commanders" : "Ghalta · goad · dragons"}
              className="h-14 w-full min-w-0 rounded-md border border-border-strong bg-surface px-5 text-lg outline-none placeholder:text-ellipsis placeholder:text-ink-muted max-sm:px-4 max-sm:placeholder:text-sm focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-60"
            />
          {open && options.length > 0 && !busy && (
            <ul id="brew-options" role="listbox" aria-label="Commanders and playstyles" className="absolute inset-x-0 top-16 z-20 max-h-[min(480px,60vh)] overflow-y-auto rounded-md border border-hairline bg-surface shadow-[var(--lift)]">
              {options.map((o, i) => (
                <li
                  key={o.kind === "commander" ? o.hit.name : o.kind === "style" ? `s:${o.style.key}` : `f:${o.text}`}
                  id={`brew-opt-${i}`}
                  role="option"
                  aria-selected={i === active}
                  onMouseDown={(e) => e.preventDefault()}
                  onMouseMove={() => setActive(i)} // not onMouseEnter: that also fires when the arrow keys scroll a row under a still pointer
                  onClick={() => choose(o)}
                  className="cursor-pointer"
                >
                  <div className={cn("flex w-full items-center gap-3 px-4 py-2 text-left", i === active && "bg-surface-alt")}>
                    {o.kind === "commander" ? (
                      <>
                        <Thumb card={o.hit} className="w-[30px] shrink-0" />
                        {/* On phones the note goes under the name, which would be cut to a few letters beside it. */}
                        <span className="flex min-w-0 flex-1 flex-col sm:flex-row sm:items-center sm:justify-between sm:gap-3">
                          <span className="flex min-w-0 items-center gap-2">
                            <span className="truncate font-semibold">{o.hit.name}</span>
                            <span className="shrink-0"><Pips ci={o.hit.ci} /></span>
                          </span>
                          {guest
                            ? !browsing && ready.length > 0 && <span className="shrink-0 text-xs text-ink-muted sm:text-sm">{isReady(o.hit.name) ? "Ready to build" : CODE_NOTE}</span>
                            : !!o.hit.decks && <span className="shrink-0 text-xs text-ink-muted"><Num>{o.hit.decks}</Num> {o.hit.decks === 1 ? "deck" : "decks"} already created</span>}
                        </span>
                      </>
                    ) : (
                      <>
                        <span className="h-[42px] w-[30px] shrink-0 rounded-sm border border-dashed border-border-strong" aria-hidden />
                        <span className="min-w-0 flex-1">
                          <span className="block truncate font-semibold">{o.kind === "style" ? [o.style.label, o.style.via].filter(Boolean).join(" · ") : `“${o.text}”`}</span>
                          <span className="block truncate text-sm text-ink-muted">Playstyle · the top 50 commanders for it</span>
                        </span>
                      </>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
            </div>
            {/* Pressing it leaves the cursor in the box: a blur would close the list an empty search opens. */}
            <button type="submit" onMouseDown={(e) => e.preventDefault()} disabled={!!busy} className={cn(btn("primary"), "h-14! px-4 sm:px-6")}>
              Search
            </button>
          </div>
        </form>
        {!inPanel && notice}
        {list && aside && now && (
          <p className="mt-5 flex flex-wrap items-center justify-center gap-x-3 text-sm">
            <Working>Still working on {now.title}</Working>
            <button type="button" onClick={() => putAside(false)} className={btn("link")}>
              Show
            </button>
          </p>
        )}
        {guest && !busy && !error && !readouts.length && <DemoPicker ready={ready} onPick={check} />}
      </section>

      {working && (working.kind === "playstyle" || !list) && (
        <section className={cn("flex justify-center", !readouts.length && "max-sm:mt-6!")}>
          <Transmuting title={working.title} stages={working.stages} plan={working.plan} />
        </section>
      )}

      {card && !list && !working && <section className="flex justify-center">{card}</section>}

      {list && (
        <section>
          <div className="flex flex-wrap items-end justify-between gap-4 border-b border-hairline pb-5">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
              <h2 className="tm-h2">
                Top <span className="tm-mono">{top}</span> {style!.label} {top === 1 ? "commander" : "commanders"}
              </h2>
              <button type="button" onClick={switchStyle} className={btn("link", "sm")}>
                Switch playstyle
              </button>
            </div>
            <span className="flex gap-1 rounded-md border border-hairline bg-surface p-1 text-sm" role="group" aria-label="Show">
              {([["all", "All"], ["owned", "Owned"]] as const).map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  aria-pressed={show === k}
                  onClick={() => setShow(k)}
                  className={cn(
                    "rounded px-3 py-1 font-semibold transition-colors",
                    show === k ? "bg-violet-tint text-action" : "text-ink-muted hover:text-ink",
                  )}
                >
                  {label}
                </button>
              ))}
            </span>
          </div>
          <div className="mt-6 grid grid-cols-2 gap-x-5 gap-y-8 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
            {readouts
              .filter((r) => show === "all" || r.commander.owned)
              .map((r) => (
                <CommanderTile
                  key={r.commander.name}
                  r={r}
                  selected={focused?.commander.name === r.commander.name}
                  busy={aside && !!now}
                  onSelect={() => {
                    setError(null); // it was about the card open before
                    setFocus({ name: r.commander.name, reveal: false });
                  }}
                />
              ))}
            {show === "owned" && !readouts.some((r) => r.commander.owned) && (
              <p className="col-span-full text-ink-muted">None of these are in {whose} binders yet.</p>
            )}
          </div>
          <Dialog open={inPanel} onOpenChange={(o) => !o && !opening && closePanel()}>
            <DialogContent data-theme="midnight" className="tm-panel">
              <DialogTitle className="sr-only">{working?.title ?? focused?.commander.name}</DialogTitle>
              <div data-eval={evalActive ? "on" : undefined}>
                {working ? <Transmuting title={working.title} stages={working.stages} plan={working.plan} /> : card}
                {notice}
              </div>
            </DialogContent>
          </Dialog>
        </section>
      )}
    </div>
  );
}

function OwnedChip() {
  return (
    <span className="tm-chip tm-chip-owned h-6 shrink-0 cursor-default px-2 text-xs">
      <span className="tm-chip-dot" />
      Owned
    </span>
  );
}

/** What to say under a commander's name. A generic plan's line is only its step labels joined, so it isn't shown. */
const planLine = (r: Readout) => (r.source === "generic" && r.playstyle ? null : r.line);

/** One commander for a playstyle: its card, the plan in a line, and how many theme cards you own for it. */
function CommanderTile({ r, selected, busy, onSelect }: { r: Readout; selected: boolean; busy: boolean; onSelect: () => void }) {
  return (
    <button type="button" disabled={busy} onClick={onSelect} aria-pressed={selected} className="group min-w-0 text-left disabled:cursor-wait">
      <span
        className={cn(
          "relative block rounded-xl transition-all duration-[160ms] ease-[cubic-bezier(0.2,0,0,1)]",
          selected ? "ring-2 ring-action ring-offset-4 ring-offset-background" : "group-hover:-translate-y-1",
        )}
      >
        <Thumb card={r.commander} className="w-full rounded-xl shadow-sm" />
      </span>
      <span className="mt-3 block truncate font-semibold">{r.commander.name.split(",")[0]}</span>
      {planLine(r) && <span className="mt-0.5 line-clamp-2 text-sm leading-5 text-ink-muted">{planLine(r)}</span>}
      <span className="mt-2 flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-xs">
        <span className="flex items-center gap-2">
          <Pips ci={r.commander.ci} />
          {r.commander.owned ? <OwnedChip /> : <span className="tm-mono text-ink-muted">{money(r.commander.usd)}</span>}
        </span>
        {r.theme_owned != null && (
          <span className="text-ink-muted" title="On-color theme cards you own">
            <span className="tm-mono text-ink">{r.theme_owned}</span> theme {r.theme_owned === 1 ? "card" : "cards"}
          </span>
        )}
      </span>
    </button>
  );
}

/** The commander upright in front of two cards the deck is about. A quick estimate has no deck, so the commander is alone. */
function Fan({ r }: { r: Readout }) {
  const behind = (r.showcase ?? []).slice(0, 2);
  return (
    <div className="tm-fan" data-cards={behind.length + 1}>
      {behind.map((c) => (
        // eslint-disable-next-line @next/next/no-img-element
        <img key={c.name} src={c.image} alt="" className="tm-fan-card" onError={(e) => (e.currentTarget.style.visibility = "hidden")} />
      ))}
      <Thumb card={r.commander} className="tm-fan-front" />
    </div>
  );
}

/**
 * The reveal card, always in midnight. A fresh reveal crosses over from daylight; one picked from a list is there already.
 */
function RevealCard({
  r,
  reveal,
  panel,
  busy,
  opening,
  trying,
  onBuild,
  onSpend,
}: {
  r: Readout;
  reveal: boolean;
  /** In the panel over a playstyle's list, which has its own edges. */
  panel: boolean;
  busy: boolean;
  /** Reveal was pressed: the deck is being saved and opened. */
  opening: boolean;
  /** The budget being tried. */
  trying?: number;
  onBuild: (r: Readout) => void;
  onSpend: (r: Readout, budget: number) => void;
}) {
  const whose = useWhose();
  const few = useReadOnly();
  const guest = useGuest();
  const [theme, setTheme] = useState<"daylight" | "midnight">(reveal && !panel ? "daylight" : "midnight");
  const [changing, setChanging] = useState(false);
  useEffect(() => {
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const t = setTimeout(() => setTheme("midnight"), still ? 0 : 120);
    return () => clearTimeout(t);
  }, []);

  const existing = r.existing ?? [];
  const line = planLine(r) ?? r.fantasy;
  const budget = r.budget ?? 0;
  const boss = r.commander.owned ? 0 : (r.commander.usd ?? 0); // the budget is for the other 99 cards

  return (
    <article data-theme={theme} data-panel={panel || undefined} className="tm-reveal">
      <div className="tm-reveal-grid">
        <Fan r={r} />
        <div className="min-w-0">
          <Eyebrow>{r.playstyle_label ?? (r.basis === "estimate" ? "Estimate" : "Your build")}</Eyebrow>
          <h2 className="tm-commander">{r.commander.name}</h2>
          {line && <p className="tm-reveal-line">{line}</p>}
          {/* A built deck shows its estimated bracket. A playstyle list's quick look has no deck to read one off: it shows
              how many cards for the plan you own. */}
          {r.bracket ? (
            <div className="tm-reveal-fact tm-strength">
              <BracketScale bracket={r.bracket} />
              <p className="mt-2 text-sm">{r.bracket.line}</p>
              {!r.bracket.combos_checked && <p className="tm-detail-muted mt-1!">Two-card combos not checked yet.</p>}
            </div>
          ) : r.theme_owned != null ? (
            <p className="tm-reveal-fact">
              <Num>{r.theme_owned}</Num> on-color theme {r.theme_owned === 1 ? "card" : "cards"} in {whose} binder
            </p>
          ) : null}
          {r.basis === "deck" && (
            <div className="mt-5 text-sm" aria-live="polite">
              {trying != null ? (
                <p className="min-h-9 content-center text-ink-muted">Building it with <Num>${trying}</Num>&hellip;</p>
              ) : (
                <p className="flex min-h-9 flex-wrap items-center gap-x-3">
                  <span>
                    Built with <Num>${budget}</Num>
                    {budget > 0 && r.spend != null && <span className="text-ink-muted"> · <Num>{money(Math.max(0, r.spend - boss))}</Num> to buy</span>}
                    {boss > 0 && <span className="text-ink-muted"> · <Num>{money(boss)}</Num> for the commander</span>}
                  </span>
                  <button type="button" disabled={busy} aria-expanded={changing} onClick={() => setChanging((c) => !c)} className={btn("link")}>
                    Change
                  </button>
                </p>
              )}
              {changing && trying == null && (
                <div role="group" aria-label="How much to spend" className="mt-1 flex flex-wrap gap-2">
                  {(few || guest ? FEW_BUDGETS : BUDGETS).map((b) => (
                    <button
                      key={b}
                      type="button"
                      disabled={busy}
                      aria-pressed={b === budget}
                      onClick={() => {
                        setChanging(false);
                        if (b !== budget) onSpend(r, b);
                      }}
                      className="tm-chip tm-mono"
                    >
                      ${b}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
          <div className="tm-actions mt-6">
            <Locked guestOk>
              <button type="button" disabled={busy} onClick={() => onBuild(r)} className={btn("primary")} title="A full, legal 100. Your other decks stay as they are.">
                {opening ? "Revealing\u2026" : "Reveal"}
              </button>
            </Locked>
          </div>
          {existing.length > 0 && <ExistingDecks short={r.commander.name.split(",")[0]} decks={existing} busy={busy} />}
        </div>
      </div>
    </article>
  );
}

type Existing = NonNullable<Readout["existing"]>[number];

/** The decks this commander already has: a new Reveal adds one beside them, it never replaces one. */
function ExistingDecks({ short, decks, busy }: { short: string; decks: Existing[]; busy: boolean }) {
  return (
    <div className="mt-6 border-t border-hairline pt-5">
      <p className="text-sm">
        {decks.length === 1 ? `You already have 1 ${short} deck. Did you mean to search for it?` : `You already have ${decks.length} ${short} decks. Did you mean to search for them?`}
      </p>
      {/* inert while a deck is being saved: it opens when done, and would pull you off the one you picked here */}
      <ul className="mt-2" inert={busy}>
        {decks.slice(0, 4).map((d) => (
          <li key={d.slug}>
            <Link href={`/decks/${d.slug}`} className="group block rounded-sm py-2 text-sm">
              <span className="flex items-baseline justify-between gap-3">
                <span className="min-w-0 font-semibold text-action group-hover:underline">{deckLabel(d)}</span>
                <span className="shrink-0 text-xs text-ink-muted">{shortDate(d.built_at)}</span>
              </span>
              {d.bracket && <BracketMini bracket={d.bracket} className="mt-1" />}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
