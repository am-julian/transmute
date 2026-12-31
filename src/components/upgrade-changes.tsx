"use client";

import { useState } from "react";
import { cn } from "cn";
import { btn, money, Num, Thumb, type PCard } from "@/components/brew-ui";
import type { UpgradeRow } from "@/lib/deck";

export type Replaced = { name: string; image: string | null };

/** "Topiary Stomper replaced Traxos, Scourge Eternal, $0.92": the same words on a card's label and in its preview. */
export function replacedLine(name: string, replaced: Replaced) {
  return `${name} replaced ${replaced.name === "Basic land" ? "a basic land" : replaced.name}`;
}

const FAN = 9; // cards in one fan: each still shows 26px of itself on a phone, enough to tap

/** What an upgrade changed: a row for each part of the plan, with its new cards fanned beside it. */
export function UpgradeChanges({
  rows,
  spend,
  buys,
  whose,
  replacedBy,
  onOpen,
  onHover,
}: {
  rows: UpgradeRow<PCard>[];
  spend: number;
  /** The names of the cards to buy. */
  buys: string[];
  whose: string;
  replacedBy: (card: PCard) => Replaced | null;
  onOpen: (card: PCard) => void;
  onHover: (h: { card: PCard; rect: DOMRect } | null) => void;
}) {
  const [copied, setCopied] = useState(false);
  const paid = rows.filter((r) => r.spend > 0);
  const steps = paid.filter((r) => r.kind === "step").length;
  const went = [
    steps > 0 && `${steps} ${steps === 1 ? "part" : "parts"} of the plan`,
    paid.some((r) => r.kind === "support") && "the support",
    paid.some((r) => r.kind === "commander") && "the commander",
  ].filter((x): x is string => !!x);
  const cards = rows.reduce((n, r) => n + r.cards.length, 0);
  return (
    <section id="upgrade" className="scroll-mt-24 rounded-lg border border-hairline bg-surface p-5 sm:p-6" aria-labelledby="upgrade-title">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="upgrade-title" className="tm-h3 sm:tm-h2">
          {spend > 0 ? (
            <>
              <Num>{money(spend)}</Num> went to {went.length > 1 ? `${went.slice(0, -1).join(", ")} and ${went[went.length - 1]}` : went[0]}
            </>
          ) : (
            `${cards} better ${cards === 1 ? "card" : "cards"} from ${whose} binders`
          )}
        </h2>
        {buys.length > 0 && (
          <button
            type="button"
            className={btn("quiet", "sm")}
            onClick={async () => {
              await navigator.clipboard.writeText(buys.join("\n"));
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            }}
          >
            <span aria-live="polite">{copied ? "Copied" : "Buy list"}</span>
          </button>
        )}
      </div>
      <ul className="mt-4 divide-y divide-hairline border-t border-hairline">
        {rows.map((r) => (
          <li key={`${r.kind} ${r.label}`} className="flex flex-col gap-3 py-4 last:pb-0 sm:flex-row sm:items-center sm:justify-between sm:gap-8">
            <div className="min-w-0 sm:w-56 sm:shrink-0">
              <h3 className="font-semibold">{r.label}</h3>
              <p className="text-sm text-ink-muted">
                {r.kind !== "commander" && `${r.cards.length} better ${r.cards.length === 1 ? "card" : "cards"} · `}
                {r.spend > 0 ? <Num>{money(r.spend)}</Num> : `from ${whose} binders`}
              </p>
            </div>
            <div className="min-w-0 flex-1 space-y-2">
              {Array.from({ length: Math.ceil(r.cards.length / FAN) }, (_, n) => (
                <ul key={n} className="flex sm:justify-end">
                  {r.cards.slice(n * FAN, (n + 1) * FAN).map((c) => {
                    const old = replacedBy(c);
                    const show = (e: React.SyntheticEvent<HTMLElement>) => onHover({ card: c, rect: e.currentTarget.getBoundingClientRect() });
                    return (
                      // Each card but the last gives way, so any number of them fits on one line.
                      <li key={c.oid} className="min-w-[26px] flex-[0_1_60px] last:flex-none">
                        <button
                          type="button"
                          aria-label={[old ? replacedLine(c.name, old) : c.name, c.buy && money(c.usd)].filter(Boolean).join(", ")}
                          onClick={() => {
                            onHover(null);
                            onOpen(c);
                          }}
                          onMouseEnter={show}
                          onMouseLeave={() => onHover(null)}
                          onFocus={(e) => e.currentTarget.matches(":focus-visible") && show(e)}
                          onBlur={() => onHover(null)}
                          className={cn(
                            "relative block w-[76px] rounded-sm transition-transform duration-[160ms] ease-[cubic-bezier(0.2,0,0,1)] motion-reduce:transition-none",
                            "hover:z-20 hover:-translate-y-1.5 focus-visible:z-20 focus-visible:-translate-y-1.5",
                          )}
                        >
                          <Thumb card={c} className="w-full rounded-sm" />
                        </button>
                      </li>
                    );
                  })}
                </ul>
              ))}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
