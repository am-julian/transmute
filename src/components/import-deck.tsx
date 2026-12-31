"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { X } from "lucide-react";
import { brew, btn, useStillHere } from "@/components/brew-ui";
import { cn } from "@/lib/utils";

/**
 * Import deck: paste a decklist and it's checked, then saved as a deck exactly as listed, scored against the commander's
 * game plan. Then Upgrade suggests swaps for it. A commander with no plan yet gets one from Claude first.
 */
export function ImportDeck({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const here = useStillHere();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      const r = await brew<{ slug: string }>("import_deck", { text });
      if (here()) router.push(`/decks/${r.slug}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't import that list.");
      setBusy(false);
    }
  }

  return (
    <section className="mt-4 rounded-lg border border-border-strong bg-surface p-5" aria-label="Import a deck">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h3 className="tm-h3">Import a deck</h3>
          <p className="mt-1 max-w-xl text-sm text-ink-muted">
            Paste a list from your deckbuilding site of choice. Please put your commander as the first row. Two partners? Put
            them on the first two rows.
          </p>
        </div>
        <button type="button" disabled={busy} onClick={onClose} aria-label="Close Import" className={cn(btn("icon"), "-m-1")}>
          <X className="size-4" aria-hidden />
        </button>
      </div>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        aria-label="Your decklist"
        disabled={busy}
        rows={10}
        spellCheck={false}
        placeholder={"1 Liesa, Forgotten Archangel\n1 Sol Ring (C21) 263\n1 Swords to Plowshares\n…"}
        className="tm-mono mt-4 w-full rounded-sm border border-border-strong bg-transparent p-3 text-xs placeholder:text-ink-muted"
      />
      {error && (
        <ul role="alert" className="mt-3 space-y-1 text-sm text-destructive">
          {error.split("\n").map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <button type="button" disabled={busy || text.trim().length < 3} onClick={() => run()} className={btn("primary")}>
          {busy ? "Importing…" : "Import"}
        </button>
        {busy && <span className="text-sm text-ink-muted">A commander without a game plan takes a minute while Claude drafts one.</span>}
      </div>
    </section>
  );
}
