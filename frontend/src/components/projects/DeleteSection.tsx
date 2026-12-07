"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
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
    <section aria-labelledby="delete-heading" className="flex flex-col gap-3 rounded-lg border border-red-200 p-5">
      <h2 id="delete-heading" className="text-lg font-semibold">
        Delete project
      </h2>
      {!asking ? (
        <div>
          <Button variant="secondary" onClick={() => setAsking(true)}>
            Delete project…
          </Button>
        </div>
      ) : (
        <div ref={question} tabIndex={-1} role="group" aria-labelledby="delete-question" className="flex flex-col gap-3">
          <p id="delete-question" className="text-sm text-zinc-800">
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
