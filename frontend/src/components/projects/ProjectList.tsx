"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ButtonLink } from "@/components/ui/ButtonLink";
import { FormError } from "@/components/ui/FormError";
import { Icon } from "@/components/ui/Icon";
import { PAGE_SIZE, projectErrorMessage, useProjects, type Project } from "@/lib/projects";

/** The page number from `?page=`; anything that is not a positive whole number is page 1. */
export function pageFrom(value: string | null): number {
  const page = Number(value);
  return Number.isInteger(page) && page >= 1 ? page : 1;
}

const AVATARS = [
  "from-brand-500 to-violet-600",
  "from-sky-500 to-blue-600",
  "from-emerald-500 to-teal-600",
  "from-amber-500 to-orange-600",
  "from-rose-500 to-pink-600",
];

/** The same colour for the same project, every time. */
function avatar(name: string) {
  let sum = 0;
  for (const ch of name) sum = (sum * 31 + ch.charCodeAt(0)) % 997;
  return AVATARS[sum % AVATARS.length];
}

function ProjectRow({ project }: { project: Project }) {
  return (
    <li className="group card relative flex flex-col gap-4 transition-all duration-200 focus-within:ring-2 focus-within:ring-brand-600 hover:-translate-y-0.5 hover:border-brand-200 hover:shadow-lifted">
      <div className="flex items-start gap-3">
        <span
          aria-hidden="true"
          className={`grid size-11 shrink-0 place-items-center rounded-xl bg-gradient-to-br text-lg font-semibold text-white shadow-sm ${avatar(project.name)}`}
        >
          {project.name.slice(0, 1).toUpperCase()}
        </span>
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <Link
            href={`/projects/${project.id}`}
            className="truncate font-semibold text-slate-900 outline-none after:absolute after:inset-0 after:rounded-xl group-hover:text-brand-700"
          >
            {project.name}
          </Link>
          <span className="flex items-center gap-1 truncate text-sm text-slate-600">
            <Icon name="link" className="size-3.5 text-slate-400" />
            <span className="truncate">{project.base_url}</span>
          </span>
        </div>
        <Icon name="chevronRight" className="size-5 text-slate-400 transition-transform group-hover:translate-x-0.5 group-hover:text-brand-600" />
      </div>
      {project.description && <p className="line-clamp-2 text-sm text-slate-600">{project.description}</p>}
      <div className="mt-auto flex flex-wrap gap-2 border-t border-slate-100 pt-4">
        {project.has_consent ? (
          <Badge tone="good">Permission confirmed</Badge>
        ) : (
          <Badge tone="warning">Permission needed</Badge>
        )}
        {project.has_credentials && <Badge tone="neutral">Login saved</Badge>}
      </div>
    </li>
  );
}

export function ProjectList() {
  const params = useSearchParams();
  const page = pageFrom(params.get("page"));
  const projects = useProjects((page - 1) * PAGE_SIZE);
  const deleted = params.get("deleted");

  const data = projects.data;
  const first = data ? data.offset + 1 : 0;
  const last = data ? data.offset + data.items.length : 0;

  return (
    <section aria-labelledby="projects-heading" className="flex flex-col gap-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-1.5">
          <p className="eyebrow">Workspace</p>
          <h1 id="projects-heading" className="page-title">
            Projects
          </h1>
          <p className="text-slate-600">Each project is a website the agent explores and tests.</p>
        </div>
        <ButtonLink href="/projects/new">
          <Icon name="plus" />
          New project
        </ButtonLink>
      </div>

      {deleted && (
        <p role="status" className="notice-success">
          The project was deleted.
        </p>
      )}

      {projects.isPending && (
        <div role="status" className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
          <span className="sr-only">Loading projects…</span>
          {[0, 1, 2].map((i) => (
            <div key={i} aria-hidden="true" className="card h-40 animate-pulse bg-slate-100" />
          ))}
        </div>
      )}

      {projects.isError && (
        <div className="flex flex-col items-start gap-3">
          <FormError message={projectErrorMessage(projects.error)} />
          <Button variant="secondary" onClick={() => projects.refetch()}>
            Try again
          </Button>
        </div>
      )}

      {data && data.total === 0 && (
        <div className="flex flex-col items-center gap-4 rounded-2xl border-2 border-dashed border-slate-300 bg-white px-6 py-16 text-center">
          <span aria-hidden="true" className="grid size-14 place-items-center rounded-2xl bg-brand-50 text-brand-600">
            <Icon name="bug" className="size-7" />
          </span>
          <p className="max-w-md text-slate-700">
            No projects yet. A project is a site you want to test, such as your shop&apos;s
            staging server.
          </p>
          <ButtonLink href="/projects/new">
            <Icon name="plus" />
            Create your first project
          </ButtonLink>
        </div>
      )}

      {data && data.total > 0 && data.items.length === 0 && (
        <p className="text-slate-700">
          This page is empty. <Link href="/projects" className="link">Go to the first page</Link>.
        </p>
      )}

      {data && data.items.length > 0 && (
        <>
          <ul className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3" aria-busy={projects.isPlaceholderData || undefined}>
            {data.items.map((project) => (
              <ProjectRow key={project.id} project={project} />
            ))}
          </ul>
          {data.total > PAGE_SIZE && (
            <nav aria-label="Pages" className="flex items-center justify-between gap-4 text-sm">
              <span className="text-slate-700">
                {first}–{last} of {data.total}
              </span>
              <div className="flex gap-3">
                {page > 1 && (
                  <Link href={`/projects?page=${page - 1}`} className="link">
                    Previous page
                  </Link>
                )}
                {last < data.total && (
                  <Link href={`/projects?page=${page + 1}`} className="link">
                    Next page
                  </Link>
                )}
              </div>
            </nav>
          )}
        </>
      )}
    </section>
  );
}
