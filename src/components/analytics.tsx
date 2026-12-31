"use client";

import { useEffect } from "react";
import { usePathname } from "next/navigation";
import { startAnalytics, trackPageView, type ViewerKind } from "@/lib/analytics";

/** Starts Amplitude in the browser and sends a page view per page (src/lib/analytics.ts). Rendered by the root
 * layout only when a key is set. */
export function Analytics({ apiKey, viewer, raterId, serverZone, trackOwner }: { apiKey: string; viewer: ViewerKind; raterId?: string; serverZone: "US" | "EU"; trackOwner: boolean }) {
  const pathname = usePathname();
  useEffect(() => startAnalytics(apiKey, viewer, { serverZone, raterId, trackOwner }), [apiKey, viewer, raterId, serverZone, trackOwner]);
  useEffect(() => trackPageView(pathname), [pathname]);
  return null;
}
