"use client";

import { useRef, useState } from "react";
import { flushSync } from "react-dom";
import { Pips, Thumb, btn } from "@/components/brew-ui";
import { cn } from "@/lib/utils";

/** A commander the public demo can build without Claude (pipeline/api.py demo_commanders). */
export type Ready = { name: string; ci: string; image: string | null; type: string; line: string };

/** The commanders a guest sees first, in order: picked for a mix of colors and playstyles whose decks fill well from the
 * sample collection. One whose plan is gone is skipped. scripts/access_check.mjs reads this list. */
export const FEATURED = [
  "Omnath, Locus of Rage",
  "Meren of Clan Nel Toth",
  "Talrand, Sky Summoner",
  "Light-Paws, Emperor's Voice",
  "Maelstrom Wanderer",
  "Liesa, Forgotten Archangel",
];

/** What each one plays like, in a word or two. Display only, and the owner's to edit: one that isn't here shows no word. */
const PLAYS: Record<string, string> = {
  "Omnath, Locus of Rage": "Landfall",
  "Meren of Clan Nel Toth": "Aristocrats",
  "Talrand, Sky Summoner": "Spellslinger",
  "Light-Paws, Emperor's Voice": "Voltron",
  "Maelstrom Wanderer": "Cascade",
  "Liesa, Forgotten Archangel": "Aristocrats",
  "Abuelo, Ancestral Echo": "Blink",
  "Amalia Benavides Aguirre": "Lifegain",
  "Avatar Aang // Aang, Master of Elements": "Bending",
  "Baylen, the Haymaker": "Tokens",
  "Betor, Ancestor's Voice": "Reanimator",
  "Eladamri, Korvecdal": "Creature cheat",
  "Ghalta, Primal Hunger": "Big creatures",
  "Ixhel, Scion of Atraxa": "Poison",
  "Joel, Resolute Survivor + Abby, Merciless Soldier": "Aristocrats",
  "Julian Bashir, Frontier Doctor": "Card draw",
  "Kagha, Shadow Archdruid": "Self-mill",
  "Krenko, Mob Boss": "Goblins",
  "Magar of the Magic Strings": "Free spells",
  "Princess Irulan Corrino": "Group slug",
  "Sephara, Sky's Blade": "Flyers",
  "Sygg, River Cutthroat": "Drain",
  "Tannuk, Steadfast Second": "Warp",
  "Tatyova, Steward of Tides": "Landfall",
  "The Gitrog, Ravenous Ride": "Landfall",
  "Thor, God of Thunder": "Spellslinger",
  "Vraska, Soul of Stone": "Artifact tokens",
};

/** "Ghalta", "Joel + Abby": a name as people say it. */
const short = (name: string) =>
  name
    .split(" // ")[0]
    .split(" + ")
    .map((n) => n.split(",")[0])
    .join(" + ");

/** Featured first, then the rest by name. */
export function inOrder(ready: Ready[]): Ready[] {
  const at = (r: Ready) => (FEATURED.includes(r.name) ? FEATURED.indexOf(r.name) : FEATURED.length);
  return [...ready].sort((a, b) => at(a) - at(b));
}

/** Where a guest starts: six commanders to click, and the rest one tap away. `ready` is empty until it loads. */
export function DemoPicker({ ready, onPick }: { ready: Ready[]; onPick: (name: string) => void }) {
  const [all, setAll] = useState(false);
  const grid = useRef<HTMLUListElement>(null);
  const more = useRef<HTMLButtonElement>(null);
  const tiles: { name: string; card?: Ready }[] = ready.length ? inOrder(ready).map((r) => ({ name: r.name, card: r })) : FEATURED.map((name) => ({ name }));
  const first = ready.length ? tiles.filter((t) => FEATURED.includes(t.name)).length : tiles.length;
  function toggle() {
    flushSync(() => setAll(!all));
    // Opening: on to the first commander that was added. Closing: they're gone, so stay on the button.
    if (!all) grid.current?.querySelectorAll("button")[first]?.focus({ preventScroll: true });
    else more.current?.scrollIntoView({ block: "center" });
  }
  return (
    <div className="mx-auto mt-16 text-left max-sm:max-w-[320px]">
      <h2 className="tm-h3 sm:tm-h2">Explore sample decks</h2>
      <ul ref={grid} className="mt-6 grid grid-cols-2 gap-6 sm:grid-cols-3 sm:gap-x-4 lg:grid-cols-6" aria-label="Commanders to try">
        {(all ? tiles : tiles.slice(0, first)).map(({ name, card }) => (
          <li key={name}>
            <button type="button" onClick={() => onPick(name)} className="group block w-full rounded-xl text-left">
              {card ? (
                <Thumb card={card} className="w-full rounded-xl shadow-sm transition-transform duration-[160ms] group-hover:-translate-y-1" />
              ) : (
                <span aria-hidden className="block aspect-[488/680] w-full rounded-xl border border-hairline bg-surface-alt" />
              )}
              <span className="mt-3 flex items-start justify-between gap-2">
                <span className="min-w-0 leading-5 font-semibold">{short(name)}</span>
                {card && <span className="shrink-0 pt-0.5"><Pips ci={card.ci} /></span>}
              </span>
              {PLAYS[name] && <span className="mt-1 block text-sm leading-5 text-ink-muted">{PLAYS[name]}</span>}
            </button>
          </li>
        ))}
      </ul>
      {ready.length > first && (
        <div className="mt-8 text-center">
          <button ref={more} type="button" aria-expanded={all} onClick={toggle} className={cn(btn("link"), "min-h-11 px-3")}>
            {all ? "Show fewer" : "See more commanders"}
          </button>
        </div>
      )}
    </div>
  );
}
