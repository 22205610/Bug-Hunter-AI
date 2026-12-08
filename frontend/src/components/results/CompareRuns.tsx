"use client";

import { useId, useState } from "react";

import { formatDateTime } from "@/components/projects/format";
import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { CardHeading } from "@/components/ui/PageHeader";
import { INPUT } from "@/components/ui/field";
import { resultErrorMessage, useComparison, useEarlierRuns, type Bug } from "@/lib/results";
import { STATUS_TEXT, type Run } from "@/lib/runs";

import { BugRow } from "./RunResults";

const GROUPS = [
  { key: "new", title: "New", hint: "Found in this run, not in the earlier one.", look: "border-red-200 bg-red-50/60", dot: "bg-red-500" },
  { key: "fixed", title: "Fixed", hint: "Found in the earlier run, not in this one.", look: "border-emerald-200 bg-emerald-50/60", dot: "bg-emerald-500" },
  { key: "persisting", title: "Still there", hint: "Found in both runs.", look: "border-amber-200 bg-amber-50/60", dot: "bg-amber-500" },
] as const;

function Group({ title, hint, bugs, look, dot }: { title: string; hint: string; bugs: Bug[]; look: string; dot: string }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className={`flex min-w-0 flex-col gap-3 rounded-xl border p-4 ${look}`}>
      <div className="flex flex-col gap-0.5">
        <h3 id={id} className="flex items-center gap-2 font-semibold text-slate-900">
          <span aria-hidden="true" className={`size-2 rounded-full ${dot}`} />
          {title} ({bugs.length})
        </h3>
        <p className="text-sm text-slate-600">{hint}</p>
      </div>
      {bugs.length > 0 && (
        <ul className="flex flex-col gap-2">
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
    body = <p className="text-slate-600">Loading earlier runs…</p>;
  } else if (earlier.isError) {
    body = <FormError message={resultErrorMessage(earlier.error)} />;
  } else if (earlier.data.length === 0) {
    body = <p className="text-slate-700">There is no earlier finished run of this project to compare with.</p>;
  } else {
    body = (
      <>
        <div className="flex flex-col gap-1">
          <label htmlFor={selectId} className="text-sm font-medium text-slate-800">
            Compare with
          </label>
          <select
            id={selectId}
            value={base ?? ""}
            onChange={(e) => setChosen(e.target.value)}
            className={`${INPUT} self-start text-sm`}
          >
            {earlier.data.map((r) => (
              <option key={r.id} value={r.id}>
                {`${formatDateTime(r.created_at)} · ${STATUS_TEXT[r.status]} · ${r.stats.bugs} ${r.stats.bugs === 1 ? "bug" : "bugs"}`}
              </option>
            ))}
          </select>
        </div>
        {comparison.isPending ? (
          <p className="text-slate-600">Comparing…</p>
        ) : comparison.isError ? (
          <div className="flex flex-col items-start gap-3">
            <FormError message={resultErrorMessage(comparison.error)} />
            <Button variant="secondary" onClick={() => comparison.refetch()}>
              Try again
            </Button>
          </div>
        ) : (
          <div className="grid items-start gap-4 lg:grid-cols-3">
            {GROUPS.map((g) => (
              <Group key={g.key} title={g.title} hint={g.hint} look={g.look} dot={g.dot} bugs={comparison.data[g.key]} />
            ))}
          </div>
        )}
      </>
    );
  }

  return (
    <section aria-labelledby="compare-heading" className="card flex flex-col gap-5">
      <CardHeading id="compare-heading" icon="compare" title="Compare with an earlier run" />
      {body}
    </section>
  );
}
