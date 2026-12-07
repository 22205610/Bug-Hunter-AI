"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { authErrorMessage, useLogout, useMe } from "@/lib/auth";

/** The signed-in layout: skip link, header with navigation and the user's account, content. */
export function AppShell({ children }: { children: ReactNode }) {
  const me = useMe();
  const logout = useLogout();

  return (
    <>
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:rounded focus:bg-white focus:px-3 focus:py-2 focus:shadow"
      >
        Skip to content
      </a>
      <header className="border-b border-zinc-200">
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-6 py-3">
          <nav aria-label="Main" className="flex items-center gap-6">
            <Link href="/projects" className="text-lg font-semibold tracking-tight">
              Bug Hunter
            </Link>
            <Link href="/projects" className="text-sm text-zinc-700 hover:text-zinc-900">
              Projects
            </Link>
          </nav>
          <div className="flex items-center gap-3">
            <span className="text-sm text-zinc-700">{me.data?.email}</span>
            <Button
              variant="secondary"
              busy={logout.isPending}
              onClick={() => logout.mutate()} // the guard then sends the user to /login
            >
              Sign out
            </Button>
          </div>
        </div>
      </header>
      {logout.error && (
        <div className="mx-auto w-full max-w-5xl px-6 pt-4">
          <FormError message={authErrorMessage(logout.error, "login")} />
        </div>
      )}
      <main id="main" tabIndex={-1} className="mx-auto w-full max-w-5xl flex-1 px-6 py-8">
        {children}
      </main>
    </>
  );
}
