import type { MetadataRoute } from "next";
import { publicDemo } from "@/lib/access";

export const dynamic = "force-dynamic";

/** The public demo's pages (empty while the site is sign-in only, or before SITE_URL says where it lives). */
export default function sitemap(): MetadataRoute.Sitemap {
  const site = process.env.SITE_URL?.replace(/\/$/, "");
  if (!publicDemo() || !site) return [];
  return ["", "/decks"].map((path) => ({ url: `${site}${path}` }));
}
