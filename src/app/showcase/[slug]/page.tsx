import { DeckView } from "@/components/deck-view";

/** A showcase deck for a guest of the public demo: one of the owner's sim-checked builds, to look at, not change.
 * The address tells the page's requests to read the owner's decks (brew() in src/components/brew-ui.tsx). */
export default async function ShowcaseDeckPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  return <DeckView slug={slug} />;
}
