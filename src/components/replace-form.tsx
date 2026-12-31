"use client";

import { useEffect, useRef, useState } from "react";
import { RefreshCw, X } from "lucide-react";
import { cn } from "cn";
import { btn } from "@/components/brew-ui";

const HINT = "Why replace, or replace with what?";

/** The one form for taking a card out of a deck: a decklist row, a card to buy, the card dialog. The text is optional.
 * With it, the swap still happens at once; then Claude reads the note and may put a card that suits it better in the slot. */
export function ReplaceForm({ label, onReplace, onClose, className }: { label?: string; onReplace: (note?: string) => void; onClose: () => void; className?: string }) {
  const [text, setText] = useState("");
  const form = useRef<HTMLFormElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    // click, not pointerdown: a touch that starts a scroll isn't a click, and the page doesn't move under a press.
    const away = (e: MouseEvent) => !form.current?.contains(e.target as Node) && close.current();
    // Not the click that opened the form, which is still on its way up.
    const t = setTimeout(() => document.addEventListener("click", away));
    return () => {
      clearTimeout(t);
      document.removeEventListener("click", away);
    };
  }, []);
  const field = (
    <input
      autoFocus
      value={text}
      onChange={(e) => setText(e.target.value)}
      maxLength={500}
      placeholder={HINT}
      aria-label={label ?? HINT}
      className="h-9 min-w-0 flex-1 rounded-sm border border-border-strong bg-surface px-2 text-sm placeholder:text-xs"
    />
  );
  return (
    <form
      ref={form}
      className={className}
      onSubmit={(e) => {
        e.preventDefault();
        onClose();
        onReplace(text.trim() || undefined);
      }}
      onKeyDown={(e) => {
        if (e.key !== "Escape") return;
        e.stopPropagation(); // in the card dialog, Escape closes the form first
        onClose();
      }}
    >
      {label && <p className="mb-2 text-sm font-semibold">{label}</p>}
      <div className="flex gap-2">
        {field}
        <button type="submit" aria-label="Replace" title="Replace" className={cn(btn("quiet", "sm"), "w-9 shrink-0 px-0!")}>
          <RefreshCw className="size-4" aria-hidden />
        </button>
        <button type="button" onClick={onClose} aria-label="Close" title="Close" className={btn("icon")}>
          <X className="size-4" aria-hidden />
        </button>
      </div>
    </form>
  );
}
