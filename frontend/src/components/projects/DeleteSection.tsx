"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { Icon } from "@/components/ui/Icon";
import { projectErrorMessage, useDeleteProject, type Project } from "@/lib/projects";

/** Deleting asks once more, naming what goes with the project (US-4). */
export function DeleteSection({ project }: { project: Project }) {
  const router = useRouter();
  const remove = useDeleteProject(project.id);
  const [asking, setAsking] = useState(false);
  const question = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (asking) question.current?.focus(); // so keyboard and screen-reader users land on it
  }, [asking]);

  return (
    <section aria-labelledby="delete-heading" className="card-danger flex flex-col gap-4">
      <div className="flex items-center gap-3">
        <span aria-hidden="true" className="grid size-8 place-items-center rounded-lg bg-red-50 text-red-600">
          <Icon name="trash" className="size-[18px]" />
        </span>
        <h2 id="delete-heading" className="card-title">
          Delete project
        </h2>
      </div>
      {!asking ? (
        <div className="flex flex-col items-start gap-3">
          <p className="text-sm text-slate-600">Removes the project with all its runs, bugs and screenshots.</p>
          <Button variant="secondary" onClick={() => setAsking(true)} className="text-red-700 hover:border-red-300 hover:bg-red-50">
            Delete project…
          </Button>
        </div>
      ) : (
        <div ref={question} tabIndex={-1} role="group" aria-labelledby="delete-question" className="flex animate-slide-up flex-col gap-3 rounded-lg bg-red-50 p-4 outline-none">
          <p id="delete-question" className="text-sm text-slate-800">
            Delete <strong>{project.name}</strong> with all its runs, bugs and screenshots? This
            cannot be undone.
          </p>
          <FormError message={remove.error ? projectErrorMessage(remove.error) : null} />
          <div className="flex gap-3">
            <Button
              variant="danger"
              busy={remove.isPending}
              onClick={() =>
                remove.mutate(undefined, { onSuccess: () => router.replace("/projects?deleted=1") })
              }
            >
              Yes, delete it
            </Button>
            <Button variant="secondary" onClick={() => setAsking(false)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}
