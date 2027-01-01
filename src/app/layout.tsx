import type { Metadata } from "next";
import { cookies } from "next/headers";
import { COOKIE, viewerFromCookie } from "@/lib/access";
import { COLLECTION_COOKIE, collectionFromCookie, whoseFor } from "@/lib/collections";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Shell } from "@/components/shell";
import { Analytics } from "@/components/analytics";
import "./globals.css";

// Fonts (Unbounded, Manrope, JetBrains Mono) load from /public/fonts via @font-face in transmute.css.

const DESCRIPTION = "Commander decks built from the cards you already own, and checked in simulated games against precons.";

export const metadata: Metadata = {
  // SITE_URL: the public address (https://...), so shared links carry absolute preview URLs.
  metadataBase: process.env.SITE_URL ? new URL(process.env.SITE_URL) : undefined,
  title: { default: "Transmute", template: "%s · Transmute" },
  description: DESCRIPTION,
  openGraph: { title: "Transmute", description: DESCRIPTION, siteName: "Transmute", type: "website", images: ["/brand/transmute-og.png"] },
  twitter: { card: "summary_large_image", title: "Transmute", description: DESCRIPTION, images: ["/brand/transmute-og.png"] },
};

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const jar = await cookies();
  const viewer = viewerFromCookie(jar.get(COOKIE)?.value);
  const whose = whoseFor(viewer, collectionFromCookie(jar.get(COLLECTION_COOKIE)?.value, viewer));
  // Amplitude (src/lib/analytics.ts): read here, at request time, so a Fly secret is enough. Unset: no analytics.
  const amplitudeKey = process.env.AMPLITUDE_API_KEY?.trim();
  return (
    <html lang="en" data-theme="daylight">
      {/* Fetched with the page, not once the CSS asks for them: titles don't start out in another typeface. */}
      <link rel="preload" href="/fonts/Unbounded-Variable.woff2" as="font" type="font/woff2" crossOrigin="anonymous" />
      <link rel="preload" href="/fonts/Manrope-Variable.woff2" as="font" type="font/woff2" crossOrigin="anonymous" />
      <body className="antialiased">
        <TooltipProvider>
          <Shell rater={viewer.kind === "rater" ? viewer.name : null} signedIn={viewer.kind === "owner" || viewer.kind === "rater"} guest={viewer.kind === "guest"} whose={whose} analytics={!!amplitudeKey}>{children}</Shell>
        </TooltipProvider>
        {amplitudeKey && viewer.kind !== "misconfigured" && (
          <Analytics
            apiKey={amplitudeKey}
            viewer={viewer.kind}
            raterId={viewer.kind === "rater" ? viewer.id : undefined}
            serverZone={process.env.AMPLITUDE_SERVER_ZONE === "EU" ? "EU" : "US"}
            trackOwner={process.env.AMPLITUDE_TRACK_OWNER === "1"}
          />
        )}
      </body>
    </html>
  );
}
