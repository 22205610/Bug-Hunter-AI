"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";

import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { Icon, type IconName } from "@/components/ui/Icon";
import { authErrorMessage, useLogout, useMe } from "@/lib/auth";

/** The product mark: a bug on the brand gradient. */
export function Logo({ size = "md" }: { size?: "md" | "lg" }) {
  const box = size === "lg" ? "size-11 rounded-xl" : "size-8 rounded-lg";
  return (
    <span
      aria-hidden="true"
      className={`grid ${box} place-items-center bg-gradient-to-br from-brand-500 to-violet-600 text-white shadow-lg shadow-brand-600/30`}
    >
      <Icon name="bug" className={size === "lg" ? "size-6" : "size-[18px]"} />
    </span>
  );
}

const NAV: { href: string; label: string; icon: IconName; exact?: boolean }[] = [
  { href: "/projects", label: "Projects", icon: "folder" },
  { href: "/projects/new", label: "New project", icon: "plus", exact: true },
];

function isCurrent(pathname: string, href: string, exact?: boolean) {
  if (exact) return pathname === href;
  if (href === "/projects") {
    const inProjects = pathname.startsWith("/projects") && pathname !== "/projects/new";
    return inProjects || pathname.startsWith("/runs") || pathname.startsWith("/bugs");
  }
  return pathname.startsWith(href);
}

function initials(email?: string) {
  return (email ?? "?").slice(0, 1).toUpperCase();
}

/** The signed-in layout: skip link, a sidebar with navigation and the user's account, content. */
export function AppShell({ children }: { children: ReactNode }) {
  const me = useMe();
  const logout = useLogout();
  const pathname = usePathname() ?? "";
  // The menu (small screens) is open on the page it was opened on; following a link closes it.
  const [openOn, setOpenOn] = useState<string | null>(null);
  const open = openOn === pathname;
  const setOpen = (value: boolean) => setOpenOn(value ? pathname : null);

  return (
    <div className="flex min-h-screen flex-1 bg-slate-50">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-lg focus:bg-white focus:px-4 focus:py-2 focus:font-medium focus:shadow-lifted"
      >
        Skip to content
      </a>

      {/* Small screens: a top bar with the menu button. */}
      <div className="fixed inset-x-0 top-0 z-30 flex h-14 items-center justify-between border-b border-slate-800 bg-slate-950 px-4 lg:hidden">
        <Link href="/projects" className="flex items-center gap-2.5 font-semibold text-white">
          <Logo />
          <span>Bug Hunter</span>
        </Link>
        <button
          type="button"
          aria-expanded={open}
          aria-controls="sidebar"
          onClick={() => setOpen(!open)}
          className="rounded-lg p-2 text-slate-300 hover:bg-white/10 hover:text-white focus-visible:outline-2 focus-visible:outline-white"
        >
          <Icon name={open ? "x" : "menu"} className="size-5" />
          <span className="sr-only">{open ? "Close menu" : "Open menu"}</span>
        </button>
      </div>
      {open && (
        <div aria-hidden="true" onClick={() => setOpen(false)} className="fixed inset-0 z-30 animate-fade-in bg-slate-950/50 lg:hidden" />
      )}

      {/* The sidebar is the page's banner: product, navigation and the signed-in account. */}
      <header
        id="sidebar"
        className={`fixed inset-y-0 left-0 z-40 w-64 flex-col bg-slate-950 text-slate-300 lg:flex ${open ? "flex animate-fade-in" : "hidden"}`}
      >
        <div className="flex h-16 items-center gap-3 px-5">
          <Logo />
          <div className="flex flex-col leading-tight">
            <span className="font-semibold text-white">Bug Hunter</span>
            <span className="text-xs text-slate-400">AI exploratory testing</span>
          </div>
        </div>

        <nav aria-label="Main" className="flex flex-1 flex-col gap-1 px-3 py-4">
          <p className="px-3 pb-2 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">Workspace</p>
          {NAV.map((item) => {
            const current = isCurrent(pathname, item.href, item.exact);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={current ? "page" : undefined}
                className={`group flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-brand-500 ${
                  current ? "bg-white/10 text-white" : "text-slate-300 hover:bg-white/5 hover:text-white"
                }`}
              >
                <Icon name={item.icon} className={`size-[18px] ${current ? "text-brand-200" : "text-slate-400 group-hover:text-slate-200"}`} />
                {item.label}
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-white/10 p-4">
          <div className="flex items-center gap-3">
            <span aria-hidden="true" className="grid size-9 shrink-0 place-items-center rounded-full bg-gradient-to-br from-slate-600 to-slate-700 text-sm font-semibold text-white">
              {initials(me.data?.email)}
            </span>
            <div className="flex min-w-0 flex-col">
              <span className="text-xs text-slate-400">Signed in as</span>
              <span className="truncate text-sm font-medium text-white" title={me.data?.email}>
                {me.data?.email}
              </span>
            </div>
          </div>
          <Button
            variant="sidebar"
            busy={logout.isPending}
            onClick={() => logout.mutate()} // the guard then sends the user to /login
            className="mt-3 w-full"
          >
            <Icon name="logout" />
            Sign out
          </Button>
        </div>
      </header>

      <div className="flex min-w-0 flex-1 flex-col pt-14 lg:pt-0 lg:pl-64">
        {logout.error && (
          <div className="mx-auto w-full max-w-6xl px-4 pt-6 sm:px-8">
            <FormError message={authErrorMessage(logout.error, "login")} />
          </div>
        )}
        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 outline-none sm:px-8 lg:py-10">
          {children}
        </main>
      </div>
    </div>
  );
}
