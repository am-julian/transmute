"use client";

import { useEffect, useState } from "react";
import { ChevronDown } from "lucide-react";

type Info = { id: string; label: string };

/** Whose collection the site uses. Hidden while there's only one. Switching reloads the page. */
export function CollectionSwitch() {
  const [state, setState] = useState<{ collections: Info[]; current: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    fetch("/api/collections")
      .then((r) => (r.ok ? r.json() : null))
      .then(setState)
      .catch(() => setState(null));
  }, []);
  if (!state || state.collections.length < 2) return null;
  return (
    <label className="mr-2 flex items-center gap-1.5 text-sm text-ink-muted">
      <span>Collection</span>
      <span className="relative">
      <select
        value={state.current}
        disabled={busy}
        onChange={async (e) => {
          setBusy(true);
          const r = await fetch("/api/collections", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: e.target.value }) });
          if (r.ok) window.location.assign(window.location.pathname.startsWith("/decks/") ? "/" : window.location.pathname);
          else setBusy(false);
        }}
        aria-label="Whose collection"
        className="h-10 appearance-none rounded-md border border-border-strong bg-surface pr-8 pl-3 text-sm font-semibold text-ink sm:h-8"
      >
        {state.collections.map((c) => (
          <option key={c.id} value={c.id}>
            {c.label}
          </option>
        ))}
      </select>
      <ChevronDown aria-hidden className="pointer-events-none absolute top-1/2 right-2.5 size-4 -translate-y-1/2 text-ink-muted" />
      </span>
    </label>
  );
}
