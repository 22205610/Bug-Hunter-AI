"use client";

import { Badge } from "@/components/ui/Badge";
import { Icon, type IconName } from "@/components/ui/Icon";
import { CardHeading } from "@/components/ui/PageHeader";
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
import { CATEGORY_TEXT, SEVERITY_TEXT, SEVERITY_TONE } from "@/lib/results";

import { ScreenshotImage } from "./ScreenshotImage";

const CONNECTION_TEXT: Record<Connection, string | null> = {
  connecting: "Connecting to the live view…",
  live: "Live",
  reconnecting: "Connection lost. Reconnecting; nothing will be missed.",
  ended: null,
  unavailable: "The live view is unavailable. The run summary below still updates.",
};

const ACTION_ICON: Record<StepData["action"]["type"], IconName> = {
  click: "pointer",
  type: "keyboard",
  fill: "form",
  select: "list",
  navigate: "globe",
  back: "undo",
  scroll: "scroll",
  finish: "flag",
  none: "clock",
};

/** The page as the agent saw it, in a browser window frame with its address. */
export function BrowserFrame({ url, children }: { url?: string; children: React.ReactNode }) {
  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-lifted">
      <div className="flex items-center gap-3 border-b border-slate-200 bg-slate-100 px-3 py-2">
        <span aria-hidden="true" className="flex gap-1.5">
          <span className="size-2.5 rounded-full bg-red-400" />
          <span className="size-2.5 rounded-full bg-amber-400" />
          <span className="size-2.5 rounded-full bg-emerald-400" />
        </span>
        <span className="flex min-w-0 flex-1 items-center gap-1.5 rounded-md bg-white px-2.5 py-1 text-xs text-slate-600 ring-1 ring-slate-200">
          <Icon name="globe" className="size-3 text-slate-400" />
          <span className="truncate">{url ?? "about:blank"}</span>
        </span>
      </div>
      <div className="bg-slate-50">{children}</div>
    </div>
  );
}

function Screenshot({ id, step, baseUrl }: { id: string; step: StepData; baseUrl: string }) {
  return (
    <figure className="flex flex-col gap-2">
      <BrowserFrame url={step.url}>
        <ScreenshotImage id={id} alt={`The page ${step.url} after step ${step.index}`} baseUrl={baseUrl} />
      </BrowserFrame>
      <figcaption className="text-sm text-slate-600">{`After step ${step.index}: ${describeAction(step.action, step.target)}`}</figcaption>
    </figure>
  );
}

function BugCounter({ bugs }: { bugs: LiveBug[] }) {
  const counts = (["critical", "high", "medium", "low"] as const)
    .map((severity) => [severity, bugs.filter((b) => b.severity === severity).length] as const)
    .filter(([, n]) => n > 0);
  return (
    <div className="flex flex-col gap-3 rounded-xl bg-gradient-to-br from-slate-900 to-slate-800 p-4 text-white shadow-lifted">
      <p role="status" className="flex items-baseline gap-2">
        <span key={bugs.length} className="animate-slide-up text-4xl font-bold tabular-nums">{bugs.length}</span>
        <span className="text-slate-300">{bugs.length === 1 ? "bug found" : "bugs found"}</span>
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
  if (bugs.length === 0) return <p className="text-sm text-slate-600">None yet.</p>;
  return (
    <ul className="flex flex-col gap-2">
      {bugs.map((bug) => (
        <li key={bug.bug_id} className="flex animate-slide-up flex-col gap-1.5 rounded-lg border border-slate-200 bg-white p-3 text-sm shadow-sm">
          <span className="line-clamp-3 font-medium break-words text-slate-800">{bug.title}</span>
          <span className="flex flex-wrap items-center gap-2 text-slate-600">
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
  if (steps.length === 0) return <p className="text-sm text-slate-600">No steps yet.</p>;
  return (
    <ol className="relative flex max-h-[32rem] flex-col overflow-y-auto pr-1">
      {[...steps].reverse().map((step, i, all) => {
        const outcome = OUTCOME_TEXT[step.outcome];
        return (
          <li key={step.index} className={`relative flex gap-3 pb-4 text-sm ${i === 0 ? "animate-slide-up" : ""}`}>
            {/* the line that joins the steps */}
            {i < all.length - 1 && <span aria-hidden="true" className="absolute top-8 bottom-0 left-[15px] w-px bg-slate-200" />}
            <span
              aria-hidden="true"
              className={`relative grid size-8 shrink-0 place-items-center rounded-full ring-4 ring-white ${
                outcome ? "bg-amber-50 text-amber-600" : i === 0 ? "bg-brand-600 text-white" : "bg-brand-50 text-brand-600"
              }`}
            >
              <Icon name={ACTION_ICON[step.action.type] ?? "clock"} className="size-4" />
            </span>
            <div className="flex min-w-0 flex-1 flex-col gap-1 pt-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-semibold text-slate-600 tabular-nums">Step {step.index}</span>
                <span className="font-medium break-words text-slate-900">{describeAction(step.action, step.target)}</span>
                {outcome && <Badge tone={step.outcome === "skipped" ? "neutral" : "warning"}>{outcome}</Badge>}
              </div>
              {step.action.reasoning && <p className="break-words text-slate-600">{step.action.reasoning}</p>}
              <p className="break-all text-xs text-slate-500">
                {step.url} · {(step.duration_ms / 1000).toFixed(1)} s
              </p>
            </div>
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
    <section aria-labelledby="live-heading" className="card flex flex-col gap-6">
      <CardHeading id="live-heading" icon={view.finished ? "camera" : "sparkles"} title={view.finished ? "What the agent did" : "Live view"}>
        {status && (
          <p
            role="status"
            className={`flex items-center gap-2 rounded-full px-3 py-1 text-xs font-semibold ${
              connection === "live" ? "bg-emerald-50 text-emerald-800" : "bg-slate-100 text-slate-700"
            }`}
          >
            {connection === "live" && (
              <span aria-hidden="true" className="relative flex size-2">
                <span className="absolute inline-flex size-full animate-ping rounded-full bg-emerald-500 opacity-75" />
                <span className="relative inline-flex size-2 rounded-full bg-emerald-600" />
              </span>
            )}
            {status}
          </p>
        )}
      </CardHeading>
      <div className="grid gap-6 lg:grid-cols-5">
        <div className="lg:col-span-3">
          {view.screenshotId && view.screenshotStep ? (
            <Screenshot id={view.screenshotId} step={view.screenshotStep} baseUrl={baseUrl} />
          ) : (
            <BrowserFrame>
              <div className="flex aspect-video flex-col items-center justify-center gap-2 text-sm text-slate-600">
                <Icon name="camera" className="size-6 text-slate-400" />
                The first screenshot appears after the first step.
              </div>
            </BrowserFrame>
          )}
        </div>
        <div className="flex flex-col gap-3 lg:col-span-2">
          <BugCounter bugs={bugs} />
          <BugItems bugs={bugs} />
        </div>
      </div>
      <div className="flex flex-col gap-4 border-t border-slate-100 pt-5">
        <h3 className="font-semibold text-slate-900">
          Actions <span className="font-normal text-slate-500">({view.steps.length}, newest first)</span>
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
