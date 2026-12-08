import { Suspense } from "react";

import { AppShell } from "@/components/AppShell";
import { AuthGuard } from "@/components/AuthGuard";

/** Every page in this group needs a signed-in user. */
export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <Suspense fallback={<p role="status" className="px-6 py-16 text-center text-slate-600">Loading…</p>}>
      <AuthGuard>
        <AppShell>{children}</AppShell>
      </AuthGuard>
    </Suspense>
  );
}
