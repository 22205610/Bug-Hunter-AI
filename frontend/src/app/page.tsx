import Link from "next/link";

import { Logo } from "@/components/AppShell";
import { BackendStatus } from "@/components/BackendStatus";
import { STYLES } from "@/components/ui/Button";
import { Icon, type IconName } from "@/components/ui/Icon";

const FEATURES: { icon: IconName; title: string; text: string }[] = [
  { icon: "sparkles", title: "AI explores your site", text: "It clicks, types and fills in forms in a real browser, step by step, and says why." },
  { icon: "bug", title: "Finds real bugs", text: "Script errors, broken links, slow pages, layout problems and forms that accept bad input." },
  { icon: "list", title: "Reports you can act on", text: "Severity, steps to reproduce and a screenshot for every bug, as HTML or PDF." },
];

export default function Home() {
  return (
    <main id="main" className="relative flex flex-1 flex-col overflow-hidden bg-slate-950 text-white">
      <div aria-hidden="true" className="absolute top-[-12rem] left-1/2 size-[40rem] -translate-x-1/2 rounded-full bg-brand-600/30 blur-3xl" />
      <div className="relative mx-auto flex w-full max-w-5xl flex-1 flex-col gap-16 px-6 py-10">
        <div className="flex items-center gap-3 text-lg font-semibold">
          <Logo />
          Bug Hunter
        </div>
        <div className="flex animate-slide-up flex-col items-center gap-6 pt-10 text-center">
          <p className="rounded-full bg-white/10 px-4 py-1 text-sm text-brand-100 ring-1 ring-white/15">AI exploratory testing</p>
          <h1 className="text-5xl font-bold tracking-tight sm:text-6xl">
            Bug Hunter
          </h1>
          <p className="max-w-2xl text-lg text-slate-300">
            AI exploratory testing: enter a URL, and an agent explores your site in a real browser and
            reports the bugs it finds.
          </p>
          <div className="flex flex-wrap justify-center gap-3">
            <Link href="/login" className={`${STYLES.primary} px-6 py-3 text-base`}>
              Sign in
            </Link>
            <Link href="/register" className={`${STYLES.sidebar} px-6 py-3 text-base`}>
              Create an account
            </Link>
          </div>
        </div>
        <ul className="grid gap-4 sm:grid-cols-3">
          {FEATURES.map((f) => (
            <li key={f.title} className="flex flex-col gap-3 rounded-2xl bg-white/5 p-6 ring-1 ring-white/10 backdrop-blur transition-colors hover:bg-white/10">
              <span aria-hidden="true" className="grid size-10 place-items-center rounded-lg bg-brand-600/30 text-brand-100">
                <Icon name={f.icon} className="size-5" />
              </span>
              <span className="font-semibold">{f.title}</span>
              <span className="text-sm text-slate-300">{f.text}</span>
            </li>
          ))}
        </ul>
        <div className="mt-auto flex justify-center">
          <BackendStatus />
        </div>
      </div>
    </main>
  );
}
