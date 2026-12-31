import type { MetadataRoute } from "next";
import { publicDemo } from "@/lib/access";

export const dynamic = "force-dynamic";

/** Search engines get the public pages while the demo is open, and nothing while the site is sign-in only. */
export default function robots(): MetadataRoute.Robots {
  if (!publicDemo()) return { rules: { userAgent: "*", disallow: "/" } };
  return {
    rules: { userAgent: "*", allow: ["/$", "/decks$", "/showcase/"], disallow: ["/api/", "/decks/", "/login"] },
    sitemap: process.env.SITE_URL ? `${process.env.SITE_URL.replace(/\/$/, "")}/sitemap.xml` : undefined,
  };
}
