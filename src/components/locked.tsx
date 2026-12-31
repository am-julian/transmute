"use client";

import { createContext, useContext, useEffect, useState } from "react";

/** True for a playgroup rater: they can look around, but nothing that calls Claude or changes the owner's data. */
export const ReadOnly = createContext(false);
export const useReadOnly = () => useContext(ReadOnly);

/** Whose binders the page shows, for copy: "your", or "the owner's" for a rater looking at those (src/lib/collections.ts). */
export const Whose = createContext("your");
export const useWhose = () => useContext(Whose);

/**
 * A guest of the public demo (src/lib/access.ts), and where they are: "demo" on the pages that build from the sample
 * collection, "showcase" on the owner's sim-checked decks (look only). null for anyone signed in. Guests are read-only
 * too; `guestOk` on a Locked opens that one control (a build) to them on the demo pages, and to raters.
 */
export type GuestMode = "demo" | "showcase" | null;
export const Guest = createContext<GuestMode>(null);
export const useGuest = () => useContext(Guest);
/** Where a deck's page lives for this viewer: the showcase's decks have their own address. */
export const useDeckBase = () => (useContext(Guest) === "showcase" ? "/showcase" : "/decks");

/** A signed-in playgroup rater: read-only, except that they can build decks (a Locked with `guestOk` opens for them). */
export const Builder = createContext(false);

export const LOCKED_NOTE = "Disabled in this round of testing";
export const GUEST_NOTE = "Not part of the public demo";
export const CODE_NOTE = "Login required";

/** Opens the public demo's code prompt (src/components/code-prompt.tsx). Does nothing outside it. */
export const AskCode = createContext<() => void>(() => {});
export const useAskCode = () => useContext(AskCode);

/** The page tells the header that it doesn't exist, so no nav link lights up (src/app/not-found.tsx). */
export const Missing = createContext<(missing: boolean) => void>(() => {});
export const useMissing = () => useContext(Missing);

/**
 * Greys out what it wraps for raters, with a note on hover, and on tap or keyboard focus (phones have no hover); the
 * server refuses the call either way (api/brew). For a guest, a click on a `guestOk` control that is closed to them
 * (a build, on the showcase) asks for a code instead: a code opens those. Nothing else asks, since a rater's code
 * wouldn't open it.
 */
export function Locked({ children, note, className, block, guestOk }: { children: React.ReactNode; note?: string; className?: string; block?: boolean; guestOk?: boolean }) {
  const readOnly = useReadOnly();
  const guest = useGuest();
  const builder = useContext(Builder);
  const askCode = useAskCode();
  // Only what a code opens asks for one: a `guestOk` control (a build) opens for anyone signed in. The rest stay
  // closed to a rater's code too, so they keep the plain note.
  const ask = guest && guestOk && !note ? () => askCode() : null;
  note ??= ask ? CODE_NOTE : guest ? GUEST_NOTE : LOCKED_NOTE;
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!shown) return;
    const t = setTimeout(() => setShown(false), 2500);
    return () => clearTimeout(t);
  }, [shown]);
  if (!readOnly || (guestOk && (guest === "demo" || builder))) return <>{children}</>;
  return (
    <span
      aria-label={note}
      role={ask ? "button" : undefined}
      tabIndex={0}
      onClick={ask ?? (() => setShown(true))}
      onKeyDown={ask ? (e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), ask()) : undefined}
      onBlur={() => setShown(false)}
      className={`group relative outline-none ${ask ? "cursor-pointer focus-visible:ring-2 focus-visible:ring-action rounded-sm" : "cursor-not-allowed"} ${block ? "flex w-full" : "inline-flex"} ${className ?? ""}`}
    >
      <span inert className={`pointer-events-none select-none ${ask ? "" : "grayscale"} ${block ? "block w-full" : "inline-flex"}`}>
        {children}
      </span>
      <span
        role="tooltip"
        className={`pointer-events-none absolute bottom-full left-1/2 z-50 mb-1.5 -translate-x-1/2 rounded-sm bg-ink px-2 py-1 text-xs font-medium whitespace-nowrap text-background transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100 ${shown ? "opacity-100" : "opacity-0"}`}
      >
        {note}
      </span>
    </span>
  );
}
