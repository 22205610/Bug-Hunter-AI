"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ButtonLink } from "@/components/ui/ButtonLink";
import { FormError } from "@/components/ui/FormError";
import { PAGE_SIZE, projectErrorMessage, useProjects, type Project } from "@/lib/projects";

/** The page number from `?page=`; anything that is not a positive whole number is page 1. */
export function pageFrom(value: string | null): number {
  const page = Number(value);
  return Number.isInteger(page) && page >= 1 ? page : 1;
}

function ProjectRow({ project }: { project: Project }) {
  return (
    <li className="flex flex-col gap-2 rounded-lg border border-zinc-200 p-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex min-w-0 flex-col gap-1">
        <Link href={`/projects/${project.id}`} className="font-medium text-blue-700 underline">
          {project.name}
        </Link>
        <span className="truncate text-sm text-zinc-600">{project.base_url}</span>
      </div>
      <div className="flex flex-wrap gap-2">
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
    <section aria-labelledby="projects-heading" className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 id="projects-heading" className="text-2xl font-semibold tracking-tight">
          Projects
        </h1>
        <ButtonLink href="/projects/new">New project</ButtonLink>
      </div>

      {deleted && (
        <p role="status" className="rounded-md border border-green-300 bg-green-50 px-3 py-2 text-sm text-green-800">
          The project was deleted.
        </p>
      )}

      {projects.isPending && <p role="status" className="text-zinc-600">Loading projects…</p>}

      {projects.isError && (
        <div className="flex flex-col items-start gap-3">
          <FormError message={projectErrorMessage(projects.error)} />
          <Button variant="secondary" onClick={() => projects.refetch()}>
            Try again
          </Button>
        </div>
      )}

      {data && data.total === 0 && (
        <div className="flex flex-col items-start gap-3 rounded-lg border border-dashed border-zinc-300 p-6">
          <p className="text-zinc-700">
            No projects yet. A project is a site you want to test, such as your shop&apos;s
            staging server.
          </p>
          <ButtonLink href="/projects/new">Create your first project</ButtonLink>
        </div>
      )}

      {data && data.total > 0 && data.items.length === 0 && (
        <p className="text-zinc-700">
          This page is empty. <Link href="/projects" className="text-blue-700 underline">Go to the first page</Link>.
        </p>
      )}

      {data && data.items.length > 0 && (
        <>
          <ul className="flex flex-col gap-3" aria-busy={projects.isPlaceholderData || undefined}>
            {data.items.map((project) => (
              <ProjectRow key={project.id} project={project} />
            ))}
          </ul>
          {data.total > PAGE_SIZE && (
            <nav aria-label="Pages" className="flex items-center justify-between gap-4 text-sm">
              <span className="text-zinc-700">
                {first}–{last} of {data.total}
              </span>
              <div className="flex gap-3">
                {page > 1 && (
                  <Link href={`/projects?page=${page - 1}`} className="text-blue-700 underline">
                    Previous page
                  </Link>
                )}
                {last < data.total && (
                  <Link href={`/projects?page=${page + 1}`} className="text-blue-700 underline">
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
