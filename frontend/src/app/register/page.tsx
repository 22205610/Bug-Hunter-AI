import type { Metadata } from "next";
import { Suspense } from "react";

import { AuthForm } from "@/components/auth/AuthForm";

export const metadata: Metadata = { title: "Create an account · Bug Hunter" };

export default function Page() {
  return (
    <main id="main" className="flex flex-1 items-start px-6 py-16">
      {/* AuthForm reads ?next=, which is only known at request time. */}
      <Suspense fallback={<p role="status" className="mx-auto text-zinc-600">Loading…</p>}>
        <AuthForm mode="register" />
      </Suspense>
    </main>
  );
}
