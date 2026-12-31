"use client";

import { useState } from "react";
import { btn } from "@/components/brew-ui";

/** For someone without a code: an email to hear when Transmute opens (src/app/api/waitlist). */
export function WaitlistForm() {
  const [email, setEmail] = useState("");
  const [website, setWebsite] = useState("");
  const [state, setState] = useState<"idle" | "busy" | "done">("idle");
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setState("busy");
    setError(null);
    try {
      const res = await fetch("/api/waitlist", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, website }) });
      if (!res.ok) throw new Error((await res.json().catch(() => null))?.error);
      setState("done");
    } catch (err) {
      setError((err instanceof Error && !(err instanceof TypeError) && err.message) || "Something went wrong. Please try again later.");
      setState("idle");
    }
  }

  return (
    <div className="space-y-3 border-t border-hairline pt-5">
      {state === "done" ? (
        <p role="status">Thanks. We&rsquo;ll email you when it opens.</p>
      ) : (
        <>
          <p className="text-sm text-ink-muted">
            Don&rsquo;t have a code yet? Enter your email below and we&rsquo;ll notify you when Transmute opens to the general public.
          </p>
          {/* amp-mask: session replay never shows the address. Keep it, on both fields (src/lib/analytics.ts). */}
          <form onSubmit={submit} className="flex gap-2">
            <input
              className="amp-mask h-9 min-w-0 flex-1 rounded-sm border border-border-strong bg-surface px-3 text-sm"
              type="email"
              autoComplete="email"
              required
              maxLength={254}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              aria-label="Your email"
            />
            {/* Nobody sees this one: a bot that fills it in isn't added. */}
            <input
              className="amp-mask absolute -left-[9999px] size-px"
              type="text"
              name="website"
              tabIndex={-1}
              autoComplete="off"
              aria-hidden="true"
              value={website}
              onChange={(e) => setWebsite(e.target.value)}
            />
            <button type="submit" disabled={state === "busy"} className={btn("quiet", "sm")}>
              {state === "busy" ? "Saving\u2026" : "Notify me"}
            </button>
          </form>
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        </>
      )}
    </div>
  );
}
