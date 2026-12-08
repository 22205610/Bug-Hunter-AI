"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { formatDateTime } from "@/components/projects/format";
import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { Icon } from "@/components/ui/Icon";
import { CardHeading, PageHeader } from "@/components/ui/PageHeader";
import { useProject } from "@/lib/projects";
import {
  DETECTORS,
  isActive,
  runDuration,
  runErrorMessage,
  useCancelRun,
  useRun,
  type Run,
} from "@/lib/runs";

import { CompareRuns } from "@/components/results/CompareRuns";
import { DeleteScreenshots } from "@/components/results/DeleteScreenshots";
import { ReportActions } from "@/components/results/ReportActions";
import { RunResults } from "@/components/results/RunResults";

import { LiveRun } from "./LiveRun";
import { RunStatusBadge } from "./RunStatusBadge";

/** Re-renders every second while the run is going, so its duration counts up. */
function useNow(ticking: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!ticking) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [ticking]);
  return now;
}

const STATE_TEXT: Record<Run["status"], string> = {
  queued: "Waiting for a free worker.",
  running: "The agent is testing the site. This page updates by itself.",
  completed: "The run finished.",
  failed: "The run stopped because of an error.",
  cancelled: "The run was cancelled. What it recorded before is kept.",
  timed_out: "The run reached its time limit. What it recorded is kept.",
};

function Facts({ run, now }: { run: Run; now: number }) {
  const duration = runDuration(run, now);
  const detectors = DETECTORS.filter((d) => run.config.detectors?.includes(d.id)).map((d) => d.label);
  const rows: [string, string][] = [
    ["Created", formatDateTime(run.created_at)],
    ...(run.started_at ? [["Started", formatDateTime(run.started_at)] as [string, string]] : []),
    ...(run.finished_at ? [["Finished", formatDateTime(run.finished_at)] as [string, string]] : []),
    ...(duration ? [["Duration", duration] as [string, string]] : []),
    ["Steps", `${run.stats.steps} of at most ${run.config.max_steps ?? 30}`],
    ["Bugs found", String(run.stats.bugs)],
    ["AI model calls", String(run.stats.llm_calls)],
    ["AI model", run.config.llm_provider === "ollama" ? "Ollama (on this computer)" : "Gemini (Google, online)"],
    ["Time limit", `${Math.round((run.config.max_duration_s ?? 300) / 60)} min`],
    ["Look for", detectors.join(", ")],
    ...(run.config.focus ? [["Focus", run.config.focus] as [string, string]] : []),
  ];
  return (
    <dl className="flex flex-col divide-y divide-slate-100 text-sm">
      {rows.map(([term, value]) => (
        <div key={term} className="flex justify-between gap-4 py-2 first:pt-0 last:pb-0">
          <dt className="shrink-0 text-slate-500">{term}</dt>
          <dd className="min-w-0 text-right font-medium break-words text-slate-800">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function CancelButton({ run }: { run: Run }) {
  const cancel = useCancelRun(run);
  return (
    <div className="flex flex-col items-start gap-2">
      <FormError message={cancel.error ? runErrorMessage(cancel.error) : null} />
      <Button variant="secondary" busy={cancel.isPending} onClick={() => cancel.mutate()}>
        {!cancel.isPending && <Icon name="x" />}
        {cancel.isPending ? "Cancelling…" : "Cancel run"}
      </Button>
    </div>
  );
}

export function RunDetail() {
  const { runId } = useParams<{ runId: string }>();
  const run = useRun(runId);
  const active = run.data ? isActive(run.data.status) : false;
  const now = useNow(active);
  const project = useProject(run.data?.project_id ?? "");

  if (run.isPending) return <p role="status" className="text-slate-600">Loading run…</p>;
  if (run.isError) {
    const missing = run.error.status === 404 || run.error.status === 422;
    return (
      <div className="flex flex-col items-start gap-4">
        <Link href="/projects" className="back-link">← All projects</Link>
        <h1 className="page-title">
          {missing ? "Run not found" : "Run unavailable"}
        </h1>
        {missing ? (
          <p className="text-slate-700">It may have been deleted with its project, or the link is wrong.</p>
        ) : (
          <>
            <FormError message={runErrorMessage(run.error)} />
            <Button variant="secondary" onClick={() => run.refetch()}>Try again</Button>
          </>
        )}
      </div>
    );
  }

  const r = run.data;
  const maxSteps = r.config.max_steps ?? 30;
  const summary = (
    <section aria-labelledby="facts-heading" className="card flex flex-col gap-4">
      <CardHeading id="facts-heading" icon="info" title="Summary" />
      <Facts run={r} now={now} />
    </section>
  );
  return (
    <div className="flex flex-col gap-8">
      <PageHeader
        back={{ href: `/projects/${r.project_id}`, label: project.data?.name ?? "Project" }}
        icon="play"
        eyebrow={project.data?.name ?? "Run"}
        title="Run"
        actions={active ? <CancelButton run={r} /> : undefined}
      >
        <div className="flex flex-wrap items-center gap-3">
          <RunStatusBadge status={r.status} />
          {/* Announced when the status changes (polling), without moving focus. */}
          <p role="status" className="text-slate-600">
            {STATE_TEXT[r.status]}
          </p>
        </div>
        {r.error && <p className="notice-error mt-1">{r.error}</p>}
      </PageHeader>
      {active && <Progress steps={r.stats.steps} max={maxSteps} running={r.status === "running"} />}
      {/* Once the run has finished, its results come first (US-24..27). */}
      {!active && <RunResults runId={r.id} />}
      <div className="grid items-start gap-6 xl:grid-cols-3">
        <div className="min-w-0 xl:col-span-2">
          <LiveRun key={r.id} runId={r.id} />
        </div>
        <div className="flex min-w-0 flex-col gap-6">
          {summary}
          {!active && <ReportActions runId={r.id} />}
          {!active && <DeleteScreenshots runId={r.id} />}
        </div>
      </div>
      {!active && <CompareRuns run={r} />}
    </div>
  );
}

/** How far a running run is: steps taken against the step limit. */
function Progress({ steps, max, running }: { steps: number; max: number; running: boolean }) {
  const share = Math.min(100, Math.round((steps / Math.max(1, max)) * 100));
  return (
    <div className="card flex flex-col gap-3">
      <div className="flex items-center justify-between gap-3 text-sm">
        <span className="flex items-center gap-2 font-medium text-slate-800">
          <span aria-hidden="true" className={`size-2.5 rounded-full ${running ? "animate-pulse-ring bg-brand-600" : "bg-slate-400"}`} />
          {running ? "Exploring the site" : "Waiting to start"}
        </span>
        <span className="text-slate-600 tabular-nums">
          {steps} / {max} steps
        </span>
      </div>
      <div
        role="progressbar"
        aria-label="Steps taken"
        aria-valuemin={0}
        aria-valuemax={max}
        aria-valuenow={steps}
        className="h-2.5 overflow-hidden rounded-full bg-slate-100"
      >
        <div
          className="h-full rounded-full bg-gradient-to-r from-brand-500 to-violet-500 transition-[width] duration-700 ease-out"
          style={{ width: `${share}%` }}
        />
      </div>
    </div>
  );
}
