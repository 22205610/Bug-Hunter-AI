"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { formatDateTime } from "@/components/projects/format";
import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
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
    <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
      {rows.map(([term, value]) => (
        <div key={term} className="contents">
          <dt className="text-zinc-600">{term}</dt>
          <dd className="break-words">{value}</dd>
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

  if (run.isPending) return <p role="status" className="text-zinc-600">Loading run…</p>;
  if (run.isError) {
    const missing = run.error.status === 404 || run.error.status === 422;
    return (
      <div className="flex flex-col items-start gap-4">
        <Link href="/projects" className="text-sm text-blue-700 underline">← All projects</Link>
        <h1 className="text-2xl font-semibold tracking-tight">
          {missing ? "Run not found" : "Run unavailable"}
        </h1>
        {missing ? (
          <p className="text-zinc-700">It may have been deleted with its project, or the link is wrong.</p>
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
  return (
    <div className="flex max-w-5xl flex-col gap-6">
      <Link href={`/projects/${r.project_id}`} className="text-sm text-blue-700 underline">
        ← {project.data?.name ?? "Project"}
      </Link>
      <header className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight">Run</h1>
          <RunStatusBadge status={r.status} />
        </div>
        {/* Announced when the status changes (polling), without moving focus. */}
        <p role="status" className="text-zinc-700">
          {STATE_TEXT[r.status]}
        </p>
        {r.error && (
          <p className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800">
            {r.error}
          </p>
        )}
      </header>
      {active && <CancelButton run={r} />}
      {/* Once the run has finished, its results come first (US-24..27). */}
      {!active && <RunResults runId={r.id} />}
      {!active && <CompareRuns run={r} />}
      {!active && <ReportActions runId={r.id} />}
      <LiveRun key={r.id} runId={r.id} />
      <section aria-labelledby="facts-heading" className="flex flex-col gap-3 rounded-lg border border-zinc-200 p-5">
        <h2 id="facts-heading" className="text-lg font-semibold">Summary</h2>
        <Facts run={r} now={now} />
      </section>
      {!active && <DeleteScreenshots runId={r.id} />}
    </div>
  );
}
