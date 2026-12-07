/**
 * Live run events (docs/architecture/schemas/run-event.schema.json, ADR 0006): their types, a
 * check of what arrives over the socket, and the view state they build up. Pure functions; the
 * connection is in live.ts.
 */

import type { RunStatus } from "./runs";

export type Action = {
  type: "click" | "type" | "fill" | "select" | "navigate" | "back" | "scroll" | "finish" | "none";
  reasoning?: string;
  element_id?: string;
  text?: string;
  submit?: boolean;
  option?: string;
  url?: string;
  direction?: "up" | "down";
  fields?: readonly { element_id: string; value: string }[];
};

export type StepData = {
  index: number;
  url: string;
  action: Action;
  outcome: "success" | "failed" | "blocked" | "skipped";
  duration_ms: number;
  screenshot_id?: string;
  /** The element's name (or the form's, for a fill); older events do not have it. */
  target?: string;
};

export type BugData = {
  bug_id: string;
  title: string;
  category: "console" | "network" | "performance" | "visual" | "validation";
  severity: "critical" | "high" | "medium" | "low";
  occurrences: number;
};

export type FinalStatus = "completed" | "failed" | "cancelled" | "timed_out";

type Base = { run_id: string; seq: number; ts: string };
export type RunEvent = Base &
  (
    | { type: "run.status"; data: { status: RunStatus; message?: string } }
    | { type: "step.completed"; data: StepData }
    | { type: "bug.found"; data: BugData }
    | { type: "run.finished"; data: { status: FinalStatus; steps: number; bugs: number; error?: string } }
  );

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const STATUSES = ["queued", "running", "completed", "failed", "cancelled", "timed_out"];
const FINAL = ["completed", "failed", "cancelled", "timed_out"];
const OUTCOMES = ["success", "failed", "blocked", "skipped"];
const CATEGORIES = ["console", "network", "performance", "visual", "validation"];
const SEVERITIES = ["critical", "high", "medium", "low"];

const isObject = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const isCount = (v: unknown, min = 0) => Number.isInteger(v) && (v as number) >= min;
const isString = (v: unknown) => typeof v === "string";

function validData(type: unknown, d: Record<string, unknown>): boolean {
  switch (type) {
    case "run.status":
      return STATUSES.includes(d.status as string) && (d.message === undefined || isString(d.message));
    case "step.completed":
      return (
        isCount(d.index) &&
        isString(d.url) &&
        isObject(d.action) &&
        isString(d.action.type) &&
        OUTCOMES.includes(d.outcome as string) &&
        isCount(d.duration_ms) &&
        (d.screenshot_id === undefined || UUID.test(String(d.screenshot_id))) &&
        (d.target === undefined || (isString(d.target) && d.target.length <= 200))
      );
    case "bug.found":
      return (
        UUID.test(String(d.bug_id)) &&
        isString(d.title) &&
        CATEGORIES.includes(d.category as string) &&
        SEVERITIES.includes(d.severity as string) &&
        isCount(d.occurrences, 1)
      );
    case "run.finished":
      return FINAL.includes(d.status as string) && isCount(d.steps) && isCount(d.bugs);
    default:
      return false;
  }
}

/** The event, if the value is one the view understands; otherwise null (it is then ignored). */
export function parseEvent(value: unknown): RunEvent | null {
  if (!isObject(value) || !isObject(value.data)) return null;
  if (!UUID.test(String(value.run_id)) || !isCount(value.seq, 1)) return null;
  if (!isString(value.ts) || Number.isNaN(Date.parse(value.ts as string))) return null;
  return validData(value.type, value.data) ? (value as RunEvent) : null;
}

/** An event the view cannot show (a newer type, or data it does not understand): only its seq. */
export type Skipped = { seq: number; type: "skipped" };
export type Incoming = RunEvent | Skipped;

/**
 * For the stream: an event, or a Skipped for an envelope whose content the view does not
 * understand. Its seq still counts, so the sequence stays gap-free and the view does not wait
 * forever for an event it could never apply. Anything else is null.
 */
export function readEvent(value: unknown): Incoming | null {
  const event = parseEvent(value);
  if (event) return event;
  if (isObject(value) && UUID.test(String(value.run_id)) && isCount(value.seq, 1)) {
    return { seq: value.seq as number, type: "skipped" };
  }
  return null;
}

// --- the view's state ------------------------------------------------------------------------

export type LiveBug = BugData & { seq: number };

export type LiveState = {
  /** The last event applied; every event up to it has been applied, in order. */
  lastSeq: number;
  status: RunStatus | null;
  message: string | null;
  steps: StepData[];
  /** By bug id: a bug found again updates its occurrences. */
  bugs: Record<string, LiveBug>;
  screenshotId: string | null;
  screenshotStep: StepData | null;
  finished: { status: FinalStatus; steps: number; bugs: number; error?: string } | null;
};

export const EMPTY: LiveState = {
  lastSeq: 0,
  status: null,
  message: null,
  steps: [],
  bugs: {},
  screenshotId: null,
  screenshotStep: null,
  finished: null,
};

/**
 * Applies events in seq order. An event already applied is skipped; one after a gap is not
 * applied, and `missing` says so, so the caller fetches the gap first (seq is gap-free, ADR 0006).
 */
export function applyEvents(state: LiveState, events: Incoming[]): { state: LiveState; missing: boolean } {
  let next = state;
  for (const event of [...events].sort((a, b) => a.seq - b.seq)) {
    if (event.seq <= next.lastSeq) continue;
    if (event.seq > next.lastSeq + 1) return { state: next, missing: true };
    next = apply(next, event);
  }
  return { state: next, missing: false };
}

function apply(state: LiveState, event: Incoming): LiveState {
  const s = { ...state, lastSeq: event.seq };
  switch (event.type) {
    case "skipped":
      return s;
    case "run.status":
      return { ...s, status: event.data.status, message: event.data.message ?? null };
    case "step.completed": {
      const step = event.data;
      return {
        ...s,
        steps: [...s.steps, step],
        ...(step.screenshot_id ? { screenshotId: step.screenshot_id, screenshotStep: step } : {}),
      };
    }
    case "bug.found":
      return { ...s, bugs: { ...s.bugs, [event.data.bug_id]: { ...event.data, seq: event.seq } } };
    case "run.finished":
      return { ...s, status: event.data.status, finished: event.data };
  }
}

export function bugList(state: LiveState): LiveBug[] {
  const rank = { critical: 0, high: 1, medium: 2, low: 3 };
  return Object.values(state.bugs).sort((a, b) => rank[a.severity] - rank[b.severity] || a.seq - b.seq);
}

// --- words for the log ---------------------------------------------------------------------------

const clip = (text: string, max = 80) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);

/**
 * One line for a step, e.g. `Typed "abc" into "Email" and submitted`. The element is named by
 * `target` when the event has it, else by its ID.
 */
export function describeAction(action: Action, target?: string): string {
  const named = (fallback: string) => (target ? `"${clip(target, 60)}"` : (action.element_id ?? fallback));
  switch (action.type) {
    case "click":
      return `Clicked ${named("an element")}`;
    case "type":
      return `Typed "${clip(action.text ?? "")}" into ${named("a field")}${action.submit ? " and submitted" : ""}`;
    case "fill": {
      const fields = action.fields ?? [];
      const what = fields.length === 1 ? "1 field" : `${fields.length} fields`;
      const form = target ? ` of "${clip(target, 60)}"` : "";
      return `Filled in ${what}${form}${action.submit === false ? "" : " and submitted the form"}`;
    }
    case "select":
      return `Chose "${clip(action.option ?? "")}" in ${named("a list")}`;
    case "navigate":
      return `Went to ${clip(action.url ?? "a page", 120)}`;
    case "back":
      return "Went back";
    case "scroll":
      return `Scrolled ${action.direction ?? "down"}`;
    case "finish":
      return "Finished exploring";
    default:
      return "No action";
  }
}

export const OUTCOME_TEXT: Record<StepData["outcome"], string | null> = {
  success: null,
  failed: "Failed",
  blocked: "Blocked by a guardrail",
  skipped: "Skipped",
};
