"use client";

import Link from "next/link";
import { useParams } from "next/navigation";

import { RunHistory } from "@/components/runs/RunHistory";
import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { Icon } from "@/components/ui/Icon";
import { PageHeader } from "@/components/ui/PageHeader";
import { projectErrorMessage, useProject } from "@/lib/projects";

import { ConsentSection } from "./ConsentSection";
import { DeleteSection } from "./DeleteSection";
import { EditSection } from "./EditSection";
import { SiteLoginSection } from "./SiteLoginSection";
import { formatDateTime } from "./format";

const BACK = (
  <Link href="/projects" className="back-link">
    ← All projects
  </Link>
);


export function ProjectDetail() {
  const { projectId } = useParams<{ projectId: string }>();
  const project = useProject(projectId);

  if (project.isPending) {
    return <p role="status" className="text-slate-600">Loading project…</p>;
  }
  if (project.isError) {
    // Another user's project is a 404 as well (US-3); a malformed id is a 422.
    const missing = project.error.status === 404 || project.error.status === 422;
    return (
      <div className="flex flex-col items-start gap-4">
        {BACK}
        <h1 className="page-title">
          {missing ? "Project not found" : "Project unavailable"}
        </h1>
        {missing ? (
          <p className="text-slate-700">It may have been deleted, or the link is wrong.</p>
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
    <div className="flex flex-col gap-8">
      <PageHeader back={{ href: "/projects", label: "All projects" }} icon="globe" eyebrow="Project" title={p.name}>
        <p className="flex items-center gap-1.5 break-all text-slate-700">
          <Icon name="link" className="size-4 text-slate-400" />
          {p.base_url}
        </p>
        {p.description && <p className="whitespace-pre-line text-slate-600">{p.description}</p>}
        <p className="text-sm text-slate-500">Created {formatDateTime(p.created_at)}</p>
      </PageHeader>
      <div className="grid items-start gap-6 xl:grid-cols-3">
        <div className="flex min-w-0 flex-col gap-6 xl:col-span-2">
          <RunHistory project={p} />
          <EditSection project={p} />
        </div>
        <div className="flex min-w-0 flex-col gap-6">
          <ConsentSection project={p} />
          <SiteLoginSection project={p} />
          <DeleteSection project={p} />
        </div>
      </div>
    </div>
  );
}
