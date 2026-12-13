import { Suspense } from "react";

import { AlertQueue } from "@/components/AlertQueue";

export default function Home() {
  return (
    <Suspense fallback={<p className="text-sm text-stone-500">Loading alerts…</p>}>
      <AlertQueue />
    </Suspense>
  );
}
