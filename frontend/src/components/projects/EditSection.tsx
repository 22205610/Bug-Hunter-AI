"use client";

import { useState } from "react";

import { useUpdateProject, type Project } from "@/lib/projects";

import { ProjectForm, type ProjectValues } from "./ProjectForm";

function origin(url: string): string | undefined {
  try {
    return new URL(url).origin;
  } catch {
    return undefined;
  }
}

/** What saving a new URL will also change (the API does it; the user should know first). */
export function urlChangeHint(project: Project, url: string): string | undefined {
  if (!url || url === project.base_url) return undefined;
  const otherSite = origin(url) !== origin(project.base_url);
  if (otherSite && project.has_credentials) {
    return "Saving a different site clears the testing permission and removes the saved login, so it is never sent to another site.";
  }
  return "Saving a new URL clears the testing permission; you confirm it again for the new URL.";
}

export function EditSection({ project }: { project: Project }) {
  const update = useUpdateProject(project.id);
  const [saved, setSaved] = useState(false);
  const initial: ProjectValues = {
    name: project.name,
    base_url: project.base_url,
    description: project.description ?? "",
  };

  function submit(values: ProjectValues) {
    const changes: Partial<ProjectValues> = {};
    for (const key of Object.keys(values) as (keyof ProjectValues)[]) {
      if (values[key] !== initial[key]) changes[key] = values[key];
    }
    setSaved(false);
    if (Object.keys(changes).length === 0) {
      setSaved(true);
      return;
    }
    update.mutate(changes, { onSuccess: () => setSaved(true) });
  }

  return (
    <section aria-labelledby="edit-heading" className="flex flex-col gap-3 rounded-lg border border-zinc-200 p-5">
      <h2 id="edit-heading" className="text-lg font-semibold">
        Details
      </h2>
      <ProjectForm
        key={project.updated_at} // start from the saved values after each save
        label="Project details"
        initial={initial}
        submitLabel="Save changes"
        busyLabel="Saving…"
        pending={update.isPending}
        error={update.error}
        onSubmit={submit}
        urlHint={(url) => urlChangeHint(project, url)}
      />
      {saved && (
        <p role="status" className="text-sm text-green-800">
          Changes saved.
        </p>
      )}
    </section>
  );
}
