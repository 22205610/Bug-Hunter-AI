"use client";

import Link from "next/link";
import { useId, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { Icon } from "@/components/ui/Icon";
import { CardHeading } from "@/components/ui/PageHeader";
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

const SEVERITY_LOOK = {
  critical: { icon: "alert", tile: "border-red-200 bg-gradient-to-br from-red-50 to-white", chip: "bg-red-600 text-white" },
  high: { icon: "alert", tile: "border-orange-200 bg-gradient-to-br from-orange-50 to-white", chip: "bg-orange-500 text-white" },
  medium: { icon: "info", tile: "border-amber-200 bg-gradient-to-br from-amber-50 to-white", chip: "bg-amber-400 text-amber-950" },
  low: { icon: "check", tile: "border-sky-200 bg-gradient-to-br from-sky-50 to-white", chip: "bg-sky-500 text-white" },
} as const;

function Counts({ counts }: { counts: BugList["counts"] }) {
  return (
    <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {SEVERITIES.map((s) => (
        <div key={s} className={`flex flex-col gap-2 rounded-xl border p-4 ${SEVERITY_LOOK[s].tile}`}>
          <dt className="flex items-center gap-2 text-sm font-medium text-slate-700">
            <span aria-hidden="true" className={`grid size-7 place-items-center rounded-lg shadow-sm ${SEVERITY_LOOK[s].chip}`}>
              <Icon name={SEVERITY_LOOK[s].icon} className="size-4" />
            </span>
            {SEVERITY_TEXT[s]}
          </dt>
          <dd className="text-3xl font-bold text-slate-900 tabular-nums">{counts[s]}</dd>
        </div>
      ))}
    </dl>
  );
}

function Precision({ bugs }: { bugs: Bug[] }) {
  const p = precision(bugs);
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-slate-200 bg-slate-50 p-4">
      <p aria-live="polite" className="text-sm text-slate-700">
        {p.value === null ? (
          "Mark bugs as confirmed or false positive to see how precise this run was."
        ) : (
          <>
            <span className="font-semibold text-slate-900">Precision {Math.round(p.value * 100)}%</span>
            {` (${p.confirmed} confirmed, ${p.falsePositives} false ${p.falsePositives === 1 ? "positive" : "positives"}; ${bugs.length - p.confirmed - p.falsePositives} not reviewed)`}
          </>
        )}
      </p>
      {p.value !== null && (
        <div aria-hidden="true" className="h-2 overflow-hidden rounded-full bg-slate-200">
          <div className="h-full rounded-full bg-emerald-500 transition-[width] duration-500" style={{ width: `${Math.round(p.value * 100)}%` }} />
        </div>
      )}
    </div>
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
      <legend className="eyebrow mb-1">{legend}</legend>
      <div className="flex flex-wrap gap-2">
        {options.map((o) => (
          <label
            key={o}
            className="flex cursor-pointer items-center gap-2 rounded-full border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 shadow-sm transition-colors select-none hover:border-brand-300 has-checked:border-brand-600 has-checked:bg-brand-50 has-checked:text-brand-800 has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-brand-600"
          >
            <input
              type="checkbox"
              checked={chosen.includes(o)}
              onChange={(e) => onChange(e.target.checked ? [...chosen, o] : chosen.filter((c) => c !== o))}
              className="size-3.5 accent-brand-600 focus-visible:outline-none"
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
    <div className="flex flex-col gap-4 rounded-xl border border-slate-200 p-4 lg:flex-row lg:flex-wrap lg:items-start lg:gap-8">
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
        <label htmlFor={reviewId} className="eyebrow mb-1">
          Review
        </label>
        <select
          id={reviewId}
          value={filter.triage}
          onChange={(e) => onChange({ ...filter, triage: e.target.value as BugFilter["triage"] })}
          className={`${INPUT} self-start py-1.5 text-sm`}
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

const STRIPE = {
  critical: "border-l-red-600",
  high: "border-l-orange-500",
  medium: "border-l-amber-400",
  low: "border-l-sky-500",
} as const;

export function BugRow({ bug, triage = true }: { bug: Bug; triage?: boolean }) {
  return (
    <li className={`group flex flex-col gap-3 rounded-xl border border-l-4 border-slate-200 bg-white p-4 transition-shadow hover:shadow-lifted sm:flex-row sm:items-start sm:justify-between ${STRIPE[bug.severity]}`}>
      <div className="flex min-w-0 flex-col gap-1.5">
        <Link href={`/bugs/${bug.id}`} className="font-semibold break-words text-slate-900 hover:text-brand-700 hover:underline">
          {bug.title}
        </Link>
        <span className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
          <Badge tone={SEVERITY_TONE[bug.severity]}>{SEVERITY_TEXT[bug.severity]}</Badge>
          {CATEGORY_TEXT[bug.category]}
          {bug.occurrences > 1 && <span>· seen {bug.occurrences} times</span>}
        </span>
        <span className="break-all text-xs text-slate-500">{bug.url}</span>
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
    body = <p className="text-slate-600">Loading bugs…</p>;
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
    body = (
      <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-emerald-300 bg-emerald-50/50 px-6 py-10 text-center">
        <span aria-hidden="true" className="grid size-12 place-items-center rounded-full bg-emerald-100 text-emerald-700">
          <Icon name="check" className="size-6" />
        </span>
        <p className="font-medium text-emerald-900">No bugs were found in this run.</p>
      </div>
    );
  } else {
    const all = bugs.data.items;
    const shown = filterBugs(all, filter);
    body = (
      <>
        <Counts counts={bugs.data.counts} />
        <Precision bugs={all} />
        <Filters filter={filter} onChange={setFilter} />
        <div className="flex flex-wrap items-center gap-3">
          <p role="status" className="text-sm text-slate-700">
            {isFiltered(filter) ? `Showing ${shown.length} of ${all.length} bugs` : `${all.length} ${all.length === 1 ? "bug" : "bugs"}, most severe first`}
          </p>
          {isFiltered(filter) && (
            <Button variant="secondary" onClick={() => setFilter(NO_FILTER)}>
              Clear filters
            </Button>
          )}
        </div>
        {shown.length === 0 ? (
          <p className="text-slate-700">No bugs match these filters.</p>
        ) : (
          <ul aria-label="Bugs" className="flex flex-col gap-3">
            {shown.map((bug) => (
              <BugRow key={bug.id} bug={bug} />
            ))}
          </ul>
        )}
      </>
    );
  }

  return (
    <section aria-labelledby="results-heading" className="card flex flex-col gap-5">
      <CardHeading id="results-heading" icon="bug" title="Results" />
      {body}
    </section>
  );
}
