"use client";

import Link from "next/link";
import { useParams } from "next/navigation";

import { RunHistory } from "@/components/runs/RunHistory";
import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { projectErrorMessage, useProject } from "@/lib/projects";

import { ConsentSection } from "./ConsentSection";
import { DeleteSection } from "./DeleteSection";
import { EditSection } from "./EditSection";
import { SiteLoginSection } from "./SiteLoginSection";
import { formatDateTime } from "./format";

const BACK = (
  <Link href="/projects" className="text-sm text-blue-700 underline">
    ← All projects
  </Link>
);

export function ProjectDetail() {
  const { projectId } = useParams<{ projectId: string }>();
  const project = useProject(projectId);

  if (project.isPending) {
    return <p role="status" className="text-zinc-600">Loading project…</p>;
  }
  if (project.isError) {
    // Another user's project is a 404 as well (US-3); a malformed id is a 422.
    const missing = project.error.status === 404 || project.error.status === 422;
    return (
      <div className="flex flex-col items-start gap-4">
        {BACK}
        <h1 className="text-2xl font-semibold tracking-tight">
          {missing ? "Project not found" : "Project unavailable"}
        </h1>
        {missing ? (
          <p className="text-zinc-700">It may have been deleted, or the link is wrong.</p>
        ) : (
          <>
            <FormError message={projectErrorMessage(project.error)} />
            <Button variant="secondary" onClick={() => project.refetch()}>
              Try again
            </Button>
          </>
        )}
      </div>
    );
  }

  const p = project.data;
  return (
    <div className="flex max-w-3xl flex-col gap-6">
      {BACK}
      <header className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold tracking-tight break-words">{p.name}</h1>
        <p className="break-all text-zinc-700">{p.base_url}</p>
        {p.description && <p className="whitespace-pre-line text-zinc-700">{p.description}</p>}
        <p className="text-sm text-zinc-600">Created {formatDateTime(p.created_at)}</p>
      </header>
      <RunHistory project={p} />
      <ConsentSection project={p} />
      <SiteLoginSection project={p} />
      <EditSection project={p} />
      <DeleteSection project={p} />
    </div>
  );
}
