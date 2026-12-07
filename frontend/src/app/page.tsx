import Link from "next/link";

import { BackendStatus } from "@/components/BackendStatus";

export default function Home() {
  return (
    <main id="main" className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-6 py-24">
      <h1 className="text-4xl font-semibold tracking-tight">Bug Hunter</h1>
      <p className="text-lg text-zinc-700">
        AI exploratory testing: enter a URL, and an agent explores your site in a real browser and
        reports the bugs it finds.
      </p>
      <div className="flex gap-3">
        <Link
          href="/login"
          className="rounded-md bg-blue-700 px-4 py-2 text-sm font-medium text-white hover:bg-blue-800"
        >
          Sign in
        </Link>
        <Link
          href="/register"
          className="rounded-md border border-zinc-400 px-4 py-2 text-sm font-medium hover:bg-zinc-100"
        >
          Create an account
        </Link>
      </div>
      <BackendStatus />
    </main>
  );
}
