"use client";

import { useState, type FormEvent } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { CheckboxField } from "@/components/ui/CheckboxField";
import { FormError } from "@/components/ui/FormError";
import { CardHeading } from "@/components/ui/PageHeader";
import { useToast } from "@/components/ui/Toast";
import { projectErrorMessage, useConfirmConsent, type Project } from "@/lib/projects";

import { formatDateTime } from "./format";

export const CONSENT_LABEL = "I own this site or have permission to test it"; // US-6

/** Testing permission (FR-6): runs are refused until it is confirmed. */
export function ConsentSection({ project }: { project: Project }) {
  const confirm = useConfirmConsent(project.id);
  const toast = useToast();
  const [ticked, setTicked] = useState(false);
  const [error, setError] = useState<string>();

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!ticked) {
      setError("Tick the box to confirm.");
      return;
    }
    setError(undefined);
    confirm.mutate(undefined, { onSuccess: () => toast("Permission confirmed") });
  }

  return (
    <section aria-labelledby="consent-heading" className="card flex flex-col gap-4">
      <CardHeading id="consent-heading" icon="shield" title="Testing permission">
        {project.has_consent ? (
          <Badge tone="good">Confirmed</Badge>
        ) : (
          <Badge tone="warning">Needed before a run</Badge>
        )}
      </CardHeading>
      {project.has_consent ? (
        <p className="text-sm text-slate-700">
          You confirmed that you may test {project.base_url}
          {project.consent_confirmed_at && <> on {formatDateTime(project.consent_confirmed_at)}</>}.
          Changing the site URL asks for this again.
        </p>
      ) : (
        <form noValidate onSubmit={submit} aria-label="Testing permission" className="flex flex-col gap-3">
          <p className="text-sm text-slate-700">
            The agent clicks, types and submits forms on the site, like a tester would. Only test
            sites you own or have written permission to test. Your confirmation is recorded with
            your account and the time.
          </p>
          <FormError message={confirm.error ? projectErrorMessage(confirm.error) : null} />
          <CheckboxField
            label={`${CONSENT_LABEL} (${project.base_url})`}
            checked={ticked}
            onChange={(e) => setTicked(e.target.checked)}
            error={error}
          />
          <div>
            <Button type="submit" busy={confirm.isPending}>
              Confirm permission
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}
