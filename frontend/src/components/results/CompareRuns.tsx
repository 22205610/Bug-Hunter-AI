"use client";

import { useId, useState } from "react";

import { formatDateTime } from "@/components/projects/format";
import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { INPUT } from "@/components/ui/field";
import { resultErrorMessage, useComparison, useEarlierRuns, type Bug } from "@/lib/results";
import { STATUS_TEXT, type Run } from "@/lib/runs";

import { BugRow } from "./RunResults";

const GROUPS = [
  { key: "new", title: "New", hint: "Found in this run, not in the earlier one." },
  { key: "fixed", title: "Fixed", hint: "Found in the earlier run, not in this one." },
  { key: "persisting", title: "Still there", hint: "Found in both runs." },
] as const;

function Group({ title, hint, bugs }: { title: string; hint: string; bugs: Bug[] }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-1">
      <h3 id={id} className="font-medium">
        {title} ({bugs.length})
      </h3>
      <p className="text-sm text-zinc-600">{hint}</p>
      {bugs.length > 0 && (
        <ul className="flex flex-col divide-y divide-zinc-100">
          {bugs.map((bug) => (
            <BugRow key={bug.id} bug={bug} triage={false} />
          ))}
        </ul>
      )}
    </section>
  );
}

/** US-26: this run against an earlier finished run of the same project, bug by bug. */
export function CompareRuns({ run }: { run: Run }) {
  const earlier = useEarlierRuns(run);
  const [chosen, setChosen] = useState<string | null>(null);
  const base = chosen ?? earlier.data?.[0]?.id ?? null;
  const comparison = useComparison(run.id, base);
  const selectId = useId();

  let body;
  if (earlier.isPending) {
    body = <p className="text-zinc-600">Loading earlier runs…</p>;
  } else if (earlier.isError) {
    body = <FormError message={resultErrorMessage(earlier.error)} />;
  } else if (earlier.data.length === 0) {
    body = <p className="text-zinc-700">There is no earlier finished run of this project to compare with.</p>;
  } else {
    body = (
      <>
        <div className="flex flex-col gap-1">
          <label htmlFor={selectId} className="text-sm font-medium">
            Compare with
          </label>
          <select
            id={selectId}
            value={base ?? ""}
            onChange={(e) => setChosen(e.target.value)}
            className={`${INPUT} w-auto self-start text-sm`}
          >
            {earlier.data.map((r) => (
              <option key={r.id} value={r.id}>
                {`${formatDateTime(r.created_at)} · ${STATUS_TEXT[r.status]} · ${r.stats.bugs} ${r.stats.bugs === 1 ? "bug" : "bugs"}`}
              </option>
            ))}
          </select>
        </div>
        {comparison.isPending ? (
          <p className="text-zinc-600">Comparing…</p>
        ) : comparison.isError ? (
          <div className="flex flex-col items-start gap-3">
            <FormError message={resultErrorMessage(comparison.error)} />
            <Button variant="secondary" onClick={() => comparison.refetch()}>
              Try again
            </Button>
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            {GROUPS.map((g) => (
              <Group key={g.key} title={g.title} hint={g.hint} bugs={comparison.data[g.key]} />
            ))}
          </div>
        )}
      </>
    );
  }

  return (
    <section aria-labelledby="compare-heading" className="flex flex-col gap-4 rounded-lg border border-zinc-200 p-5">
      <h2 id="compare-heading" className="text-lg font-semibold">
        Compare with an earlier run
      </h2>
      {body}
    </section>
  );
}
