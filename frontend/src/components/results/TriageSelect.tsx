"use client";

import { useId } from "react";

import { INPUT } from "@/components/ui/field";
import { useToast } from "@/components/ui/Toast";
import { TRIAGES, TRIAGE_TEXT, resultErrorMessage, useTriage, type Bug, type Triage } from "@/lib/results";

/** FR-29: one control per bug; the choice is saved at once. */
export function TriageSelect({ bug, label }: { bug: Bug; label: string }) {
  const triage = useTriage(bug);
  const toast = useToast();
  const id = useId();
  const error = triage.error ? resultErrorMessage(triage.error) : null;
  const value = triage.isPending && triage.variables ? triage.variables : bug.triage;
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <select
        id={id}
        value={value}
        disabled={triage.isPending}
        aria-describedby={error ? `${id}-error` : undefined}
        onChange={(e) => {
          const next = e.target.value as Triage;
          triage.mutate(next, { onSuccess: () => toast(`Marked as ${TRIAGE_TEXT[next].toLowerCase()}`) });
        }}
        className={`${INPUT} py-1.5 text-sm`}
      >
        {TRIAGES.map((t) => (
          <option key={t} value={t}>
            {TRIAGE_TEXT[t]}
          </option>
        ))}
      </select>
      {error && (
        <p id={`${id}-error`} role="alert" className="text-xs text-red-700">
          Not saved: {error}
        </p>
      )}
    </div>
  );
}
