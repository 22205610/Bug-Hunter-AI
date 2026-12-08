"use client";

import { useEffect, useRef, useState } from "react";

import { CardHeading } from "@/components/ui/PageHeader";
import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { resultErrorMessage, useDeleteScreenshots } from "@/lib/results";

/** NFR-20: the user decides how long images of their site are kept. */
export function DeleteScreenshots({ runId }: { runId: string }) {
  const remove = useDeleteScreenshots(runId);
  const [asking, setAsking] = useState(false);
  const question = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (asking) question.current?.focus();
  }, [asking]);

  return (
    <section aria-labelledby="shots-heading" className="card-danger flex flex-col gap-4">
      <CardHeading id="shots-heading" icon="camera" title="Screenshots" />
      {remove.isSuccess ? (
        <p role="status" className="text-sm text-slate-700">
          The screenshots of this run were deleted. Its bugs and steps are kept.
        </p>
      ) : !asking ? (
        <div className="flex flex-col items-start gap-3">
          <p className="text-sm text-slate-700">
            Screenshots can show what was on your site. Delete them when you no longer need them.
          </p>
          <Button variant="secondary" onClick={() => setAsking(true)}>
            Delete screenshots…
          </Button>
        </div>
      ) : (
        <div ref={question} tabIndex={-1} role="group" aria-labelledby="shots-question" className="flex flex-col gap-3">
          <p id="shots-question" className="text-sm text-slate-800">
            Delete every screenshot of this run? Its bugs and steps are kept, without images, and
            reports made later have none. This cannot be undone.
          </p>
          <FormError message={remove.error ? resultErrorMessage(remove.error) : null} />
          <div className="flex gap-3">
            <Button variant="danger" busy={remove.isPending} onClick={() => remove.mutate()}>
              Yes, delete them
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
