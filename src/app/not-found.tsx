"use client";

import Link from "next/link";
import { useEffect } from "react";
import { btn } from "@/components/brew-ui";
import { useGuest, useMissing } from "@/components/locked";
import { Sigil } from "@/components/transmuting";

/** Any page that doesn't exist (a deck that was renamed or removed, a mistyped link). */
export default function NotFound() {
  const guest = useGuest();
  const missing = useMissing();
  useEffect(() => {
    missing(true); // no nav link is this page's
    return () => missing(false);
  }, [missing]);
  return (
    <div className="mx-auto flex max-w-xl flex-col items-center py-8 text-center">
      {/* A card face down: our own back, never Wizards'. */}
      <div data-theme="midnight" aria-hidden className="tm-facedown">
        <Sigil size={112} />
      </div>
      <h1 className="mt-10 tm-h2 sm:tm-h1">This content was exiled.</h1>
      <p className="mt-3 text-ink-muted">It isn&rsquo;t in the graveyard either. We checked.</p>
      <div className="mt-8 flex flex-wrap justify-center gap-3">
        <Link href="/" className={btn("primary")}>
          Back to Transmute
        </Link>
        <Link href="/decks" className={btn("quiet")}>
          {guest ? "See the showcase" : "See your decks"}
        </Link>
      </div>
    </div>
  );
}
