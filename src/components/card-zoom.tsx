"use client";

import { createContext, useContext, useEffect, useState } from "react";
import { Dialog, DialogContent, DialogHeader, DialogTitle, useBackToClose } from "@/components/ui/dialog";
import { ManaCost, ManaText } from "@/components/mana";
import { Thumb, btn } from "@/components/brew-ui";
import { ReplaceForm } from "@/components/replace-form";
import { cn } from "@/lib/utils";

/** What the page already knows about a card; Scryfall fills in the rest when it can be reached. */
export type ZoomCard = {
  name: string;
  image?: string | null;
  cost?: string;
  type?: string;
  usd?: number | null;
  buy?: boolean;
  why?: string | null;
  /** In an upgraded deck: the card it came in for. */
  replaced?: { name: string; image: string | null };
  /** On a deck you can edit: take this card out (with an optional reason for Claude). Works on every device. */
  onReplace?: (note?: string) => void;
};

type Face = { name: string; mana_cost?: string; type_line?: string; oracle_text?: string; image_uris?: { large?: string; normal?: string } };
type Scry = Face & {
  set_name?: string;
  card_faces?: Face[];
  prices?: { usd?: string | null; usd_foil?: string | null; usd_etched?: string | null };
  purchase_uris?: { tcgplayer?: string };
  scryfall_uri?: string;
};

const Ctx = createContext<(card: ZoomCard) => void>(() => {});

/** Any card on a page opens here: call useCardZoom()(card). */
export const useCardZoom = () => useContext(Ctx);

const cache = new Map<string, Scry | null>();

export function CardZoomProvider({ children }: { children: React.ReactNode }) {
  const [card, setCard] = useState<ZoomCard | null>(null);
  const close = useBackToClose(!!card, () => setCard(null));
  return (
    <Ctx.Provider value={setCard}>
      {children}
      <Dialog open={!!card} onOpenChange={(o) => !o && close()}>
        <DialogContent className="sm:max-w-3xl sm:[&>[data-slot=dialog-body]]:p-8">
          {card && <CardDetail card={card} onClose={close} />}
        </DialogContent>
      </Dialog>
    </Ctx.Provider>
  );
}

const usd = (v: string | number | null | undefined) => (v == null || v === "" ? null : `$${Number(v).toFixed(2)}`);

/** Store links. Scryfall carries TCGplayer's price; the others are a search away. */
export function buyLinks(name: string, tcgplayer?: string) {
  const front = name.split(" // ")[0];
  const q = encodeURIComponent(front);
  // Each store's own search format: Mana Pool drops the comma, TCGplayer writes spaces as "+".
  const manapool = encodeURIComponent(front.replace(/,/g, ""));
  const tcg = encodeURIComponent(front).replace(/%20/g, "+").replace(/%2C/g, ",");
  return [
    { store: "TCGplayer", href: tcgplayer ?? `https://www.tcgplayer.com/search/all/product?q=${tcg}&view=grid` },
    { store: "Mana Pool", href: `https://manapool.com/cards?q=${manapool}` },
    { store: "Card Kingdom", href: `https://www.cardkingdom.com/catalog/search?search=header&filter%5Bname%5D=${q}` },
  ];
}

/** Where to buy it, in three lines: TCGplayer with its price, the other stores, and the card's page on Scryfall. */
export function BuyLinks({ name, tcgplayer, price, scryfall }: { name: string; tcgplayer?: string; price?: string | null; scryfall?: string }) {
  const [tcg, ...others] = buyLinks(name, tcgplayer);
  const link = (href: string, text: React.ReactNode) => (
    <a key={href} href={href} target="_blank" rel="noreferrer" className="inline-flex min-h-6 items-center font-semibold text-action hover:underline">
      {text}&nbsp;↗
    </a>
  );
  return (
    <div className="space-y-1 text-sm">
      <p>{link(tcg.href, price ? <>{tcg.store}:&nbsp;<span className="tm-mono">{price}</span></> : tcg.store)}</p>
      <p className="flex flex-wrap gap-x-4">{others.map((l) => link(l.href, l.store))}</p>
      <p>{link(scryfall ?? `https://scryfall.com/search?q=${encodeURIComponent(`!"${name}"`)}`, "Scryfall")}</p>
    </div>
  );
}

function CardDetail({ card, onClose }: { card: ZoomCard; onClose: () => void }) {
  const [replacing, setReplacing] = useState(false);
  const [s, setS] = useState<Scry | null | undefined>(cache.get(card.name));
  useEffect(() => {
    if (cache.has(card.name)) return setS(cache.get(card.name));
    let live = true;
    fetch(`https://api.scryfall.com/cards/named?exact=${encodeURIComponent(card.name)}`)
      .then(async (r) => {
        const got: Scry | null = r.ok ? await r.json() : null;
        if (r.ok || r.status === 404) cache.set(card.name, got); // a network error or 5xx is retried next open
        return got;
      })
      .catch(() => null)
      .then((got) => live && setS(got));
    return () => {
      live = false;
    };
  }, [card.name]);

  const faces: Face[] = s?.card_faces?.length ? s.card_faces : s ? [s] : [{ name: card.name, mana_cost: card.cost, type_line: card.type }];
  const image = s?.image_uris?.large ?? s?.card_faces?.[0]?.image_uris?.large ?? card.image ?? null;
  const price = usd(s?.prices?.usd) ?? usd(s?.prices?.usd_foil) ?? usd(card.usd);
  return (
    <div className="sm:grid sm:grid-cols-[260px_minmax(0,1fr)] sm:gap-8">
      <Thumb card={{ name: card.name, image }} className="w-[132px] rounded-lg max-sm:float-left max-sm:mr-4 max-sm:mb-2 sm:w-full sm:rounded-xl" />
      <div className="min-w-0 space-y-4">
        <DialogHeader>
          <DialogTitle className="tm-h3 max-sm:pr-10 sm:tm-h2">{card.name}</DialogTitle>
        </DialogHeader>
        {card.replaced && (
          <div className="flex items-center gap-3 text-sm">
            {card.replaced.image && <Thumb card={card.replaced} className="w-12 shrink-0 rounded-sm opacity-60 grayscale" />}
            <p>
              Replaced {card.replaced.name === "Basic land" ? "a basic land" : card.replaced.name}
              {card.buy && card.usd != null && <> · <span className="tm-mono">{usd(card.usd)}</span></>}
            </p>
          </div>
        )}
        {faces.map((f) => (
          <div key={f.name} className="space-y-1.5">
            {faces.length > 1 && <p className="text-sm font-semibold">{f.name}</p>}
            <div className="flex flex-wrap items-center gap-2">
              {f.mana_cost && <ManaCost cost={f.mana_cost} />}
              {f.type_line && <span className="text-sm text-ink-muted">{f.type_line}</span>}
            </div>
            {f.oracle_text && (
              <p className="text-sm whitespace-pre-wrap">
                <ManaText text={f.oracle_text} />
              </p>
            )}
          </div>
        ))}
        {s === null && <p className="text-xs text-ink-muted">Couldn&rsquo;t reach Scryfall for rules text and prices.</p>}
        {card.why && (
          <div className="clear-both">
            <p className="text-xs text-ink-muted">In this deck</p>
            <p className="mt-0.5 text-sm">{card.why}</p>
          </div>
        )}
        {card.onReplace &&
          (replacing ? (
            <ReplaceForm
              label="Why replace it, or with what?"
              className="clear-both"
              onClose={() => setReplacing(false)}
              onReplace={(note) => {
                card.onReplace!(note);
                onClose();
              }}
            />
          ) : (
            <button type="button" onClick={() => setReplacing(true)} className={cn(btn("quiet", "sm"), "clear-both")}>
              Replace this card
            </button>
          ))}
        {s?.set_name && <p className="clear-both text-xs text-ink-muted">{s.set_name}</p>}
        <BuyLinks name={card.name} tcgplayer={s?.purchase_uris?.tcgplayer} price={price} scryfall={s?.scryfall_uri} />
      </div>
    </div>
  );
}
