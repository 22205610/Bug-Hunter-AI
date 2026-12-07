import type { Metadata } from "next";

export const metadata: Metadata = { title: "Projects · Bug Hunter" };

export default function ProjectsPage() {
  return (
    <section aria-labelledby="projects-heading" className="flex flex-col gap-4">
      <h1 id="projects-heading" className="text-2xl font-semibold tracking-tight">
        Projects
      </h1>
      <p className="text-zinc-700">Your projects will appear here.</p>
    </section>
  );
}
