"use client";

import { useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { useApi } from "@/lib/api/provider";
import { useLiveRun, type Connection, type SocketLike } from "@/lib/live";
import {
  OUTCOME_TEXT,
  bugList,
  describeAction,
  type LiveBug,
  type LiveState,
  type StepData,
} from "@/lib/live-events";

const CONNECTION_TEXT: Record<Connection, string | null> = {
  connecting: "Connecting to the live view…",
  live: "Live",
  reconnecting: "Connection lost. Reconnecting; nothing will be missed.",
  ended: null,
  unavailable: "The live view is unavailable. The summary above still updates.",
};

const SEVERITY_TONE = { critical: "bad", high: "bad", medium: "warning", low: "neutral" } as const;
const SEVERITY_TEXT = { critical: "Critical", high: "High", medium: "Medium", low: "Low" };
const CATEGORY_TEXT = {
  console: "JavaScript",
  network: "HTTP",
  performance: "Speed",
  visual: "Layout",
  validation: "Validation",
};

function Screenshot({ id, step, baseUrl }: { id: string; step: StepData; baseUrl: string }) {
  const [failed, setFailed] = useState<string | null>(null);
  const caption = `After step ${step.index}: ${describeAction(step.action)}`;
  return (
    <figure className="flex flex-col gap-2">
      {failed === id ? (
        <div className="flex aspect-video items-center justify-center rounded-md border border-dashed border-zinc-300 text-sm text-zinc-600">
          Screenshot unavailable
        </div>
      ) : (
        // eslint-disable-next-line @next/next/no-img-element -- served by the API with the session cookie
        <img
          key={id}
          src={`${baseUrl}/api/screenshots/${id}`}
          alt={`The page ${step.url} after step ${step.index}`}
          className="w-full rounded-md border border-zinc-200"
          onError={() => setFailed(id)}
        />
      )}
      <figcaption className="text-sm text-zinc-600">{caption}</figcaption>
    </figure>
  );
}

function BugCounter({ bugs }: { bugs: LiveBug[] }) {
  const counts = (["critical", "high", "medium", "low"] as const)
    .map((severity) => [severity, bugs.filter((b) => b.severity === severity).length] as const)
    .filter(([, n]) => n > 0);
  return (
    <div className="flex flex-col gap-2">
      <p role="status" className="flex items-baseline gap-2">
        <span className="text-4xl font-semibold tabular-nums">{bugs.length}</span>
        <span className="text-zinc-700">{bugs.length === 1 ? "bug found" : "bugs found"}</span>
      </p>
      {counts.length > 0 && (
        <p className="flex flex-wrap gap-2">
          {counts.map(([severity, n]) => (
            <Badge key={severity} tone={SEVERITY_TONE[severity]}>{`${n} ${SEVERITY_TEXT[severity].toLowerCase()}`}</Badge>
          ))}
        </p>
      )}
    </div>
  );
}

function BugItems({ bugs }: { bugs: LiveBug[] }) {
  if (bugs.length === 0) return <p className="text-sm text-zinc-600">None yet.</p>;
  return (
    <ul className="flex flex-col gap-2">
      {bugs.map((bug) => (
        <li key={bug.bug_id} className="flex flex-col gap-1 rounded-md border border-zinc-200 p-2 text-sm">
          <span className="break-words font-medium">{bug.title}</span>
          <span className="flex flex-wrap items-center gap-2 text-zinc-600">
            <Badge tone={SEVERITY_TONE[bug.severity]}>{SEVERITY_TEXT[bug.severity]}</Badge>
            {CATEGORY_TEXT[bug.category]}
            {bug.occurrences > 1 && <span>· seen {bug.occurrences} times</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}

function ActionLog({ steps }: { steps: StepData[] }) {
  if (steps.length === 0) return <p className="text-sm text-zinc-600">No steps yet.</p>;
  return (
    <ol className="flex flex-col divide-y divide-zinc-100">
      {[...steps].reverse().map((step) => {
        const outcome = OUTCOME_TEXT[step.outcome];
        return (
          <li key={step.index} className="flex flex-col gap-1 py-2 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium tabular-nums">Step {step.index}</span>
              <span className="break-words">{describeAction(step.action)}</span>
              {outcome && <Badge tone={step.outcome === "skipped" ? "neutral" : "warning"}>{outcome}</Badge>}
            </div>
            {step.action.reasoning && <p className="break-words text-zinc-600">{step.action.reasoning}</p>}
            <p className="break-all text-xs text-zinc-500">
              {step.url} · {(step.duration_ms / 1000).toFixed(1)} s
            </p>
          </li>
        );
      })}
    </ol>
  );
}

export function LiveView({ view, connection, baseUrl }: { view: LiveState; connection: Connection; baseUrl: string }) {
  const bugs = bugList(view);
  const status = CONNECTION_TEXT[connection];
  return (
    <section aria-labelledby="live-heading" className="flex flex-col gap-4 rounded-lg border border-zinc-200 p-5">
      <div className="flex flex-wrap items-center gap-3">
        <h2 id="live-heading" className="text-lg font-semibold">
          {view.finished ? "What the agent did" : "Live view"}
        </h2>
        {status && (
          <p role="status" className="text-sm text-zinc-600">
            {connection === "live" && <span aria-hidden="true" className="mr-1 text-green-700">●</span>}
            {status}
          </p>
        )}
      </div>
      <div className="grid gap-5 md:grid-cols-5">
        <div className="md:col-span-3">
          {view.screenshotId && view.screenshotStep ? (
            <Screenshot id={view.screenshotId} step={view.screenshotStep} baseUrl={baseUrl} />
          ) : (
            <div className="flex aspect-video items-center justify-center rounded-md border border-dashed border-zinc-300 text-sm text-zinc-600">
              The first screenshot appears after the first step.
            </div>
          )}
        </div>
        <div className="flex flex-col gap-3 md:col-span-2">
          <BugCounter bugs={bugs} />
          <BugItems bugs={bugs} />
        </div>
      </div>
      <div className="flex flex-col gap-2">
        <h3 className="font-medium">
          Actions <span className="font-normal text-zinc-600">({view.steps.length}, newest first)</span>
        </h3>
        <ActionLog steps={view.steps} />
      </div>
    </section>
  );
}

/** US-23: the latest screenshot, a growing action log and a live bug counter. */
export function LiveRun({ runId, socket }: { runId: string; socket?: (url: string) => SocketLike }) {
  const { baseUrl } = useApi();
  const { view, connection } = useLiveRun(runId, { socket });
  return <LiveView view={view} connection={connection} baseUrl={baseUrl} />;
}
