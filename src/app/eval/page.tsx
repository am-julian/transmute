import { EvalPage } from "@/components/eval";
import { OWNER } from "@/lib/access";

export default function Page() {
  return <EvalPage whose={`${OWNER}’s`} />;
}
