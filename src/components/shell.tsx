"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { cn } from "cn";
import { CollectionSwitch } from "@/components/collection-switch";
import { CodePrompt } from "@/components/code-prompt";
import { Builder, Guest, Missing, ReadOnly, Whose } from "@/components/locked";
import { CardZoomProvider } from "@/components/card-zoom";
import { PrivacyNote } from "@/components/privacy-note";

// Exploration pages (/archetypes, /find, /build, /shells) still work by URL; they're
// off the nav while the core loop (commander in, deck out) gets polished.
const links = [
  { href: "/", label: "Brew" },
  { href: "/decks", label: "Decks" },
  { href: "/collection", label: "Collection" },
  { href: "/eval", label: "Eval" },
];
// The public demo's guests: build from the sample collection and look at the showcase decks.
const guestLinks = [
  { href: "/", label: "Try it" },
  { href: "/decks", label: "Showcase" },
];

/** rater: the signed-in playgroup rater's name; they can look around, with Claude and edits locked. Signed out: no links. analytics: Amplitude runs, so the footer says so. */
export function Shell({ children, rater = null, signedIn = true, guest = false, whose = "your", analytics = false }: { children: React.ReactNode; rater?: string | null; signedIn?: boolean; guest?: boolean; whose?: string; analytics?: boolean }) {
  const pathname = usePathname();
  const showcase = guest && pathname.startsWith("/showcase");
  const [missing, setMissing] = useState(false);
  /** A guest's own build lives under /decks/, but it comes from "Try it"; the showcase's decks are under /showcase/. */
  const lit = (href: string) => {
    if (missing) return false;
    if (guest) return href === "/" ? pathname === "/" || pathname.startsWith("/decks/") : pathname === href || showcase;
    return href === "/" ? pathname === "/" : pathname.startsWith(href);
  };
  const session = rater && (
    <span className="text-sm text-ink-muted sm:mr-2">
      Rating as {rater} ·{" "}
      <a href="/api/logout" className="underline-offset-2 max-sm:inline-block max-sm:py-3 hover:underline">
        sign out
      </a>
    </span>
  );
  const shown = guest ? guestLinks : !signedIn ? [] : rater ? [links[3], links[0], links[1], links[2]] : links;
  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-40 border-b border-hairline bg-background/90 backdrop-blur-sm">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-x-2 gap-y-1 px-4 py-2 sm:gap-x-4 sm:py-4 sm:px-8">
          <Link href={rater ? "/eval" : "/"} aria-label="Transmute home" className="grid min-h-11 min-w-8 items-center rounded-sm sm:min-h-0">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/brand/transmute-lockup-midnight.svg" alt="Transmute" className="hidden h-5 w-auto shrink-0 sm:block" />
            {/* Phones: just the mark, so the bar stays one row while it sticks. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/brand/transmute-mark-violet.svg" alt="" className="size-6 shrink-0 sm:hidden" />
          </Link>
          <nav className="flex flex-wrap items-center justify-end gap-1">
            {signedIn && (
              <span className="hidden items-center sm:flex">
                <CollectionSwitch />
                {session}
              </span>
            )}
            {shown.map((link) => {
              const active = lit(link.href);
              return (
                <Link
                  key={link.href}
                  href={link.href}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "rounded-md px-2 py-3 min-[360px]:px-2.5 text-sm font-semibold transition-colors duration-[160ms] sm:px-3 sm:py-1.5",
                    active ? "bg-violet-tint text-action" : "text-ink-muted hover:bg-surface-alt hover:text-ink",
                  )}
                >
                  {link.label}
                </Link>
              );
            })}
          </nav>
        </div>
      </header>
      {/* Phones: these scroll away with the page, so the bar above stays one row. */}
      {signedIn && (
        <div className="flex flex-wrap items-center justify-between gap-x-4 px-4 pt-2 empty:hidden sm:hidden">
          <CollectionSwitch />
          {session}
        </div>
      )}
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-8 sm:px-8 sm:py-12">
        <ReadOnly.Provider value={!!rater || guest}>
          <Guest.Provider value={guest ? (showcase ? "showcase" : "demo") : null}>
            <Builder.Provider value={!!rater}>
              <Whose.Provider value={showcase ? "the builder\u2019s" : whose}>
                <Missing.Provider value={setMissing}><CardZoomProvider>{guest ? <CodePrompt>{children}</CodePrompt> : children}</CardZoomProvider></Missing.Provider>
              </Whose.Provider>
            </Builder.Provider>
          </Guest.Provider>
        </ReadOnly.Provider>
      </main>
      <footer className="space-y-2 border-t border-hairline py-6 text-xs text-ink-muted">
        <p id="privacy" className="mx-auto max-w-7xl px-4 sm:px-8">
          <PrivacyNote on={analytics} />
        </p>
        <p className="mx-auto max-w-7xl px-4 sm:px-8">
          Card images and mana symbols from Scryfall. Transmute is unofficial Fan Content permitted under the Fan Content
          Policy. Not approved or endorsed by Wizards. Portions of the materials used are property of Wizards of the Coast.
          &copy; Wizards of the Coast LLC.
          {guest && (
            <>
              {" · "}
              <Link href="/login" className="inline-flex min-h-6 items-center underline-offset-2 hover:underline">Sign in</Link>
            </>
          )}
        </p>
      </footer>
    </div>
  );
}
