"use client";

import Link from "next/link";
import { useId, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { INPUT } from "@/components/ui/field";
import {
  CATEGORIES,
  CATEGORY_TEXT,
  NO_FILTER,
  SEVERITIES,
  SEVERITY_TEXT,
  SEVERITY_TONE,
  TRIAGES,
  TRIAGE_TEXT,
  filterBugs,
  isFiltered,
  precision,
  resultErrorMessage,
  useBugs,
  type Bug,
  type BugFilter,
  type BugList,
} from "@/lib/results";

import { TriageSelect } from "./TriageSelect";

function Counts({ counts }: { counts: BugList["counts"] }) {
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {SEVERITIES.map((s) => (
        <div key={s} className="flex flex-col rounded-md border border-zinc-200 px-3 py-2">
          <dt className="text-sm text-zinc-600">{SEVERITY_TEXT[s]}</dt>
          <dd className="text-2xl font-semibold tabular-nums">{counts[s]}</dd>
        </div>
      ))}
    </dl>
  );
}

function Precision({ bugs }: { bugs: Bug[] }) {
  const p = precision(bugs);
  return (
    <p aria-live="polite" className="text-sm text-zinc-700">
      {p.value === null ? (
        "Mark bugs as confirmed or false positive to see how precise this run was."
      ) : (
        <>
          <span className="font-medium">Precision {Math.round(p.value * 100)}%</span>
          {` (${p.confirmed} confirmed, ${p.falsePositives} false ${p.falsePositives === 1 ? "positive" : "positives"}; ${bugs.length - p.confirmed - p.falsePositives} not reviewed)`}
        </>
      )}
    </p>
  );
}

function Toggles<T extends string>({
  legend,
  options,
  text,
  chosen,
  onChange,
}: {
  legend: string;
  options: readonly T[];
  text: Record<T, string>;
  chosen: T[];
  onChange: (next: T[]) => void;
}) {
  return (
    <fieldset className="flex flex-col gap-1">
      <legend className="text-sm font-medium">{legend}</legend>
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        {options.map((o) => (
          <label key={o} className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={chosen.includes(o)}
              onChange={(e) => onChange(e.target.checked ? [...chosen, o] : chosen.filter((c) => c !== o))}
              className="size-4 accent-blue-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-700"
            />
            {text[o]}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function Filters({ filter, onChange }: { filter: BugFilter; onChange: (f: BugFilter) => void }) {
  const reviewId = useId();
  return (
    <div className="flex flex-col gap-3 rounded-md bg-zinc-50 p-3">
      <Toggles
        legend="Severity"
        options={SEVERITIES}
        text={SEVERITY_TEXT}
        chosen={filter.severities}
        onChange={(severities) => onChange({ ...filter, severities })}
      />
      <Toggles
        legend="Type"
        options={CATEGORIES}
        text={CATEGORY_TEXT}
        chosen={filter.categories}
        onChange={(categories) => onChange({ ...filter, categories })}
      />
      <div className="flex flex-col gap-1">
        <label htmlFor={reviewId} className="text-sm font-medium">
          Review
        </label>
        <select
          id={reviewId}
          value={filter.triage}
          onChange={(e) => onChange({ ...filter, triage: e.target.value as BugFilter["triage"] })}
          className={`${INPUT} w-auto self-start py-1 text-sm`}
        >
          <option value="all">All</option>
          {TRIAGES.map((t) => (
            <option key={t} value={t}>
              {TRIAGE_TEXT[t]}
            </option>
          ))}
        </select>
      </div>
    </div>
  );
}

export function BugRow({ bug, triage = true }: { bug: Bug; triage?: boolean }) {
  return (
    <li className="flex flex-col gap-2 py-3 sm:flex-row sm:items-start sm:justify-between">
      <div className="flex min-w-0 flex-col gap-1">
        <Link href={`/bugs/${bug.id}`} className="break-words font-medium text-blue-700 underline">
          {bug.title}
        </Link>
        <span className="flex flex-wrap items-center gap-2 text-sm text-zinc-600">
          <Badge tone={SEVERITY_TONE[bug.severity]}>{SEVERITY_TEXT[bug.severity]}</Badge>
          {CATEGORY_TEXT[bug.category]}
          {bug.occurrences > 1 && <span>· seen {bug.occurrences} times</span>}
        </span>
        <span className="break-all text-xs text-zinc-500">{bug.url}</span>
      </div>
      {triage && <TriageSelect bug={bug} label={`Review of “${bug.title}”`} />}
    </li>
  );
}

/** US-24 and US-25: counts per severity, filters, the bugs most severe first, and triage. */
export function RunResults({ runId }: { runId: string }) {
  const bugs = useBugs(runId);
  const [filter, setFilter] = useState<BugFilter>(NO_FILTER);

  let body;
  if (bugs.isPending) {
    body = <p className="text-zinc-600">Loading bugs…</p>;
  } else if (bugs.isError) {
    body = (
      <div className="flex flex-col items-start gap-3">
        <FormError message={resultErrorMessage(bugs.error)} />
        <Button variant="secondary" onClick={() => bugs.refetch()}>
          Try again
        </Button>
      </div>
    );
  } else if (bugs.data.items.length === 0) {
    body = <p className="text-zinc-700">No bugs were found in this run.</p>;
  } else {
    const all = bugs.data.items;
    const shown = filterBugs(all, filter);
    body = (
      <>
        <Counts counts={bugs.data.counts} />
        <Precision bugs={all} />
        <Filters filter={filter} onChange={setFilter} />
        <div className="flex flex-wrap items-center gap-3">
          <p role="status" className="text-sm text-zinc-700">
            {isFiltered(filter) ? `Showing ${shown.length} of ${all.length} bugs` : `${all.length} ${all.length === 1 ? "bug" : "bugs"}, most severe first`}
          </p>
          {isFiltered(filter) && (
            <Button variant="secondary" onClick={() => setFilter(NO_FILTER)}>
              Clear filters
            </Button>
          )}
        </div>
        {shown.length === 0 ? (
          <p className="text-zinc-700">No bugs match these filters.</p>
        ) : (
          <ul aria-label="Bugs" className="flex flex-col divide-y divide-zinc-100">
            {shown.map((bug) => (
              <BugRow key={bug.id} bug={bug} />
            ))}
          </ul>
        )}
      </>
    );
  }

  return (
    <section aria-labelledby="results-heading" className="flex flex-col gap-4 rounded-lg border border-zinc-200 p-5">
      <h2 id="results-heading" className="text-lg font-semibold">
        Results
      </h2>
      {body}
    </section>
  );
}
