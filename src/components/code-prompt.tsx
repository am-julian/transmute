"use client";

import { useCallback, useState } from "react";
import { btn } from "@/components/brew-ui";
import { AskCode } from "@/components/locked";
import { Dialog, DialogContent, DialogHeader, DialogTitle, useBackToClose } from "@/components/ui/dialog";
import { WaitlistForm } from "@/components/waitlist-form";

export const CODE_TITLE = "Please enter your access code.";
const FAILED = "That code didn't work. Please try again.";

/** The owner's password or a personal code they sent (src/lib/access.ts). */
function CodeField({ onDone }: { onDone: (next: string) => void }) {
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code }),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.error ?? FAILED);
      onDone(body.next ?? "/");
    } catch (err) {
      setError(err instanceof Error ? err.message : FAILED);
      setBusy(false);
    }
  }

  return (
    <>
      {/* amp-mask: session replay never shows the code. Keep it (src/lib/analytics.ts). */}
      <form onSubmit={submit} className="flex gap-2">
        <input
          type="password"
          autoComplete="current-password"
          autoFocus
          required
          value={code}
          onChange={(e) => setCode(e.target.value)}
          aria-label="Your code"
          className="amp-mask h-9 min-w-0 flex-1 rounded-sm border border-border-strong bg-surface px-3 text-sm"
        />
        <button type="submit" disabled={busy} className={btn("primary", "sm")}>
          {busy ? "Checking…" : "Continue"}
        </button>
      </form>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    </>
  );
}

/** The one box for a code, in the prompt and at /login, and under it the waitlist for someone without one. onDone gets
 * where the server would send them next. */
export function CodeForm({ onDone }: { onDone: (next: string) => void }) {
  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <CodeField onDone={onDone} />
      </div>
      <WaitlistForm />
    </div>
  );
}

/** Where a guest lands once signed in. Their own page, except a deck's: a demo build lives in the sample collection,
 * which a signed-in viewer isn't reading (so its address would show another deck or none), and a showcase deck's
 * address for someone signed in is /decks/<slug>. */
export function afterCode(pathname: string): string {
  if (pathname.startsWith("/showcase/")) return pathname.replace("/showcase/", "/decks/");
  if (pathname.startsWith("/decks/")) return "/";
  return pathname;
}

/**
 * The public demo's code prompt: a guest who tries something that isn't open to guests (it would ask Claude, or change
 * saved decks) is asked for a code here instead of hitting a dead control. A code signs them in as whoever it belongs
 * to, on the page they were on (afterCode). The server decides what a guest may do either way (src/lib/access.ts).
 */
export function CodePrompt({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const ask = useCallback(() => setOpen(true), []);
  const close = useBackToClose(open, () => setOpen(false));
  return (
    <AskCode.Provider value={ask}>
      {children}
      <Dialog open={open} onOpenChange={(o) => !o && close()}>
        <DialogContent>
          <div className="space-y-5">
            <DialogHeader>
              <DialogTitle className="tm-h2 max-sm:pr-10">{CODE_TITLE}</DialogTitle>
            </DialogHeader>
            <CodeForm onDone={() => window.location.assign(afterCode(window.location.pathname))} />
          </div>
        </DialogContent>
      </Dialog>
    </AskCode.Provider>
  );
}
