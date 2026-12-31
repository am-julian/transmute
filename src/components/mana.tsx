"use client";

import { useState } from "react";
import { brokenCheck } from "@/components/brew-ui";

// Official mana symbols from Scryfall, shown unaltered as card information (brand rule: never recoloured,
// never used as icons or decoration).
const SYMBOL = (s: string) => `https://svgs.scryfall.io/card-symbols/${s.replace(/\//g, "")}.svg`;

export function ManaPips({ colors, size = "sm" }: { colors: string[]; size?: "sm" | "md" }) {
  const shown = colors.length ? colors : ["C"];
  const dim = size === "md" ? "size-5" : "size-4";
  return (
    <span className="inline-flex items-center gap-0.5">
      {shown.map((color) => (
        <Symbol key={color} code={color} className={dim} />
      ))}
    </span>
  );
}

/** Plain text with any {T}, {1}{B}{R} runs drawn as mana symbols (rules text, plan summaries). */
export function ManaText({ text }: { text: string }) {
  return (
    <>
      {text.split(/((?:\{[^}]+\})+)/).map((part, i) =>
        i % 2 ? (
          <span key={i} className="mx-0.5 inline-block align-[-0.15em]">
            <ManaCost cost={part} />
          </span>
        ) : (
          part
        ),
      )}
    </>
  );
}

export function ManaCost({ cost }: { cost: string }) {
  if (!cost) return null;
  const symbols = cost.match(/\{[^}]+\}/g) ?? [];
  return (
    <span className="inline-flex shrink-0 items-center gap-0.5">
      {symbols.map((symbol, index) => (
        <Symbol key={`${symbol}-${index}`} code={symbol.slice(1, -1)} className="size-4" />
      ))}
    </span>
  );
}

/** One mana symbol; offline it falls back to a plain round token with its letters. */
function Symbol({ code, className }: { code: string; className: string }) {
  const [failed, setFailed] = useState(false);
  if (failed) {
    return (
      <span role="img" aria-label={`{${code}}`} className={`tm-pip-fallback ${className}`}>
        {code.replace(/\//g, "").slice(0, 2)}
      </span>
    );
  }
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={SYMBOL(code)} alt={`{${code}}`} ref={brokenCheck(setFailed)} onError={() => setFailed(true)} className={className} />;
}
