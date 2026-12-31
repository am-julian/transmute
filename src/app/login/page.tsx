"use client";

import { CODE_TITLE, CodeForm } from "@/components/code-prompt";

/** One box: the owner's password or a rater's personal code (src/lib/access.ts). */
export default function LoginPage() {
  return (
    <div className="mx-auto max-w-md space-y-5 py-12">
      <h1 className="tm-h2">{CODE_TITLE}</h1>
      <CodeForm onDone={(next) => window.location.assign(next)} />
    </div>
  );
}
