import { redirect } from "next/navigation";

/** What we record is in every page's footer (src/components/privacy-note.tsx). Old links to /privacy go there. */
export default function PrivacyPage() {
  redirect("/#privacy");
}
