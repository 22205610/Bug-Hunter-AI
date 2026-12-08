import Link from "next/link";
import type { ReactNode } from "react";

import { Logo } from "@/components/AppShell";
import { Icon, type IconName } from "@/components/ui/Icon";

const POINTS: { icon: IconName; title: string; text: string }[] = [
  { icon: "sparkles", title: "Explores like a tester", text: "An AI agent clicks, types and fills in forms in a real browser." },
  { icon: "bug", title: "Five kinds of bugs", text: "Script errors, broken links, slow pages, layout and form validation." },
  { icon: "list", title: "Ready to fix", text: "Every bug with severity, steps to reproduce and a screenshot." },
];

/** Sign-in and sign-up: the product on the left (large screens), the form on the right. */
export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <main id="main" className="grid flex-1 lg:grid-cols-2">
      <div className="relative hidden overflow-hidden bg-slate-950 p-12 text-white lg:flex lg:flex-col lg:justify-between">
        <div aria-hidden="true" className="absolute -top-40 -right-40 size-[28rem] rounded-full bg-brand-600/30 blur-3xl" />
        <div aria-hidden="true" className="absolute -bottom-48 -left-24 size-[26rem] rounded-full bg-violet-600/20 blur-3xl" />
        <Link href="/" className="relative flex items-center gap-3 self-start text-lg font-semibold">
          <Logo />
          Bug Hunter
        </Link>
        <div className="relative flex max-w-md flex-col gap-8">
          <p className="text-4xl leading-tight font-semibold tracking-tight">
            Find the bugs your tests{" "}
            <span className="bg-gradient-to-r from-brand-200 to-violet-300 bg-clip-text text-transparent">never thought of.</span>
          </p>
          <ul className="flex flex-col gap-5">
            {POINTS.map((p) => (
              <li key={p.title} className="flex gap-4">
                <span aria-hidden="true" className="grid size-10 shrink-0 place-items-center rounded-lg bg-white/10 text-brand-200 ring-1 ring-white/15">
                  <Icon name={p.icon} className="size-5" />
                </span>
                <span className="flex flex-col">
                  <span className="font-semibold">{p.title}</span>
                  <span className="text-sm text-slate-300">{p.text}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
        <p className="relative text-sm text-slate-400">Runs on your own computer. Nothing is shared unless you choose Gemini.</p>
      </div>
      <div className="flex flex-col items-center justify-center bg-white px-6 py-16">
        <Link href="/" className="mb-10 flex items-center gap-3 text-lg font-semibold text-slate-900 lg:hidden">
          <Logo />
          Bug Hunter
        </Link>
        {children}
      </div>
    </main>
  );
}
