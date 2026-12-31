import { DeckView } from "@/components/deck-view";

export default async function DeckPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  return <DeckView slug={slug} />;
}
