import { BackendStatus } from "@/components/BackendStatus";

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-6 py-24">
      <h1 className="text-4xl font-semibold tracking-tight">Bug Hunter</h1>
      <p className="text-lg text-zinc-700">
        AI exploratory testing: enter a URL, and an agent explores your site in a real browser and
        reports the bugs it finds.
      </p>
      <BackendStatus />
    </main>
  );
}
