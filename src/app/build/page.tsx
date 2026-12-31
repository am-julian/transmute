import { Suspense } from "react";
import { BuildView } from "@/components/build-view";

export default function BuildPage() {
  return (
    <Suspense fallback={<p className="text-muted-foreground">Loading…</p>}>
      <BuildView />
    </Suspense>
  );
}
