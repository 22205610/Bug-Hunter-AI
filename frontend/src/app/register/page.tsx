import type { Metadata } from "next";
import { Suspense } from "react";

import { AuthForm } from "@/components/auth/AuthForm";
import { AuthLayout } from "@/components/auth/AuthLayout";

export const metadata: Metadata = { title: "Create an account · Bug Hunter" };

export default function Page() {
  return (
    <AuthLayout>
      {/* AuthForm reads ?next=, which is only known at request time. */}
      <Suspense fallback={<p role="status" className="mx-auto text-slate-600">Loading…</p>}>
        <AuthForm mode="register" />
      </Suspense>
    </AuthLayout>
  );
}
