"use client";

import Link from "next/link";
import { useEffect } from "react";
import { btn, Eyebrow } from "@/components/brew-ui";

/** A page that broke while loading: say so plainly, offer a retry and a way home. */
export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => console.error(error), [error]);
  return (
    <div className="mx-auto max-w-sm space-y-4 py-12">
      <Eyebrow>Something went wrong</Eyebrow>
      <h1 className="tm-h1">That didn&apos;t load</h1>
      <p className="text-ink-muted">Something broke on our side. Try again, or head back home.</p>
      <div className="flex gap-2">
        <button type="button" onClick={reset} className={btn("primary")}>
          Try again
        </button>
        <Link href="/" className={btn("quiet")}>
          Home
        </Link>
      </div>
    </div>
  );
}
