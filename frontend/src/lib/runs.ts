"use client";

/** Test runs: configure, start, follow, cancel, and the history of a project (US-7..9). */

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, unwrap, type Schemas } from "./api/client";
import { useApi } from "./api/provider";
import { projectKeys } from "./projects";

export type Run = Schemas["Run"];
export type RunConfig = Schemas["RunConfig"];
export type RunStatus = Schemas["RunStatus"];
export type Detector = Schemas["BugCategory"];
export type Provider = NonNullable<RunConfig["llm_provider"]>;

/** While a run is in one of these states it changes on its own, so it is polled. */
export const ACTIVE: readonly RunStatus[] = ["queued", "running"];
export const isActive = (status: RunStatus) => ACTIVE.includes(status);

export const POLL_MS = 2000;
export const HISTORY_PAGE = 10;

export const STEPS = { min: 1, max: 100, default: 30 };
export const MINUTES = { min: 1, max: 15, default: 5 }; // the API takes 60..900 seconds
export const FOCUS_MAX = 500;

/** The provider the worker is configured with (LLM_PROVIDER, passed in at build time). */
export const DEFAULT_PROVIDER: Provider =
  process.env.NEXT_PUBLIC_DEFAULT_LLM_PROVIDER === "ollama" ? "ollama" : "gemini";

export const DETECTORS: { id: Detector; label: string; hint: string }[] = [
  { id: "console", label: "JavaScript errors", hint: "Errors and uncaught exceptions in the console" },
  { id: "network", label: "HTTP errors and broken links", hint: "Failed requests, 4xx and 5xx answers" },
  { id: "performance", label: "Slow pages", hint: "Pages and requests that take too long" },
  { id: "visual", label: "Layout problems", hint: "Overlapping, cut-off or off-screen elements" },
  { id: "validation", label: "Input validation and logic", hint: "Forms that accept bad input or reject good input" },
];

export const STATUS_TEXT: Record<RunStatus, string> = {
  queued: "Queued",
  running: "Running",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
  timed_out: "Timed out",
};

export const runKeys = {
  history: (projectId: string, offset: number) => ["runs", "history", projectId, offset] as const,
  allHistory: (projectId: string) => ["runs", "history", projectId] as const,
  one: (id: string) => ["runs", "one", id] as const,
};

/** A project's runs, newest first. Polled while any run on the page is still going. */
export function useRunHistory(projectId: string, offset: number) {
  const { client } = useApi();
  return useQuery<Schemas["RunPage"], ApiError>({
    queryKey: runKeys.history(projectId, offset),
    queryFn: () =>
      unwrap(
        client.GET("/api/projects/{projectId}/runs", {
          params: { path: { projectId }, query: { limit: HISTORY_PAGE, offset } },
        }),
      ),
    placeholderData: keepPreviousData,
    refetchInterval: (query) =>
      query.state.data?.items.some((run) => isActive(run.status)) ? POLL_MS : false,
  });
}

/** One run, polled until it has finished. */
export function useRun(id: string) {
  const { client } = useApi();
  return useQuery<Run, ApiError>({
    queryKey: runKeys.one(id),
    queryFn: () => unwrap(client.GET("/api/runs/{runId}", { params: { path: { runId: id } } })),
    refetchInterval: (query) => {
      const run = query.state.data;
      return run && isActive(run.status) ? POLL_MS : false;
    },
  });
}

export function useStartRun(projectId: string) {
  const { client } = useApi();
  const queryClient = useQueryClient();
  return useMutation<Run, ApiError, RunConfig>({
    mutationFn: (body) =>
      unwrap(client.POST("/api/projects/{projectId}/runs", { params: { path: { projectId } }, body })),
    onSuccess: (run) => {
      queryClient.setQueryData(runKeys.one(run.id), run);
      return queryClient.invalidateQueries({ queryKey: runKeys.allHistory(projectId) });
    },
    onError: (error) => {
      // 409: no consent recorded (maybe withdrawn by a URL change elsewhere): reload the project.
      if (error.status === 409) {
        return queryClient.invalidateQueries({ queryKey: projectKeys.one(projectId) });
      }
    },
  });
}

export function useCancelRun(run: Pick<Run, "id" | "project_id">) {
  const { client } = useApi();
  const queryClient = useQueryClient();
  return useMutation<Run, ApiError, void>({
    mutationFn: () =>
      unwrap(client.POST("/api/runs/{runId}/cancel", { params: { path: { runId: run.id } } })),
    onSuccess: (updated) => {
      queryClient.setQueryData(runKeys.one(run.id), updated);
      return queryClient.invalidateQueries({ queryKey: runKeys.allHistory(run.project_id) });
    },
    // 409: it finished meanwhile; show how it ended.
    onError: () => queryClient.invalidateQueries({ queryKey: runKeys.one(run.id) }),
  });
}

// --- the run form -------------------------------------------------------------------------------

export type RunForm = {
  maxSteps: string;
  minutes: string;
  provider: Provider;
  detectors: Detector[];
  focus: string;
};

export type RunFormErrors = Partial<Record<"maxSteps" | "minutes" | "detectors" | "focus", string>>;

export const DEFAULT_FORM: RunForm = {
  maxSteps: String(STEPS.default),
  minutes: String(MINUTES.default),
  provider: DEFAULT_PROVIDER,
  detectors: DETECTORS.map((d) => d.id),
  focus: "",
};

function wholeNumberIn(value: string, range: { min: number; max: number }): boolean {
  const n = Number(value.trim());
  return value.trim() !== "" && Number.isInteger(n) && n >= range.min && n <= range.max;
}

export function runFormErrors(form: RunForm): RunFormErrors {
  const errors: RunFormErrors = {};
  if (!wholeNumberIn(form.maxSteps, STEPS)) {
    errors.maxSteps = `Max steps must be between ${STEPS.min} and ${STEPS.max}.`; // US-7
  }
  if (!wholeNumberIn(form.minutes, MINUTES)) {
    errors.minutes = `The time limit must be between ${MINUTES.min} and ${MINUTES.max} minutes.`;
  }
  if (form.detectors.length === 0) errors.detectors = "Choose at least one kind of bug to look for.";
  if (form.focus.trim().length > FOCUS_MAX) errors.focus = `Use at most ${FOCUS_MAX} characters.`;
  return errors;
}

/** The API body for a checked form. */
export function toRunConfig(form: RunForm): RunConfig {
  const focus = form.focus.trim();
  return {
    max_steps: Number(form.maxSteps.trim()),
    max_duration_s: Number(form.minutes.trim()) * 60,
    llm_provider: form.provider,
    detectors: DETECTORS.map((d) => d.id).filter((id) => form.detectors.includes(id)),
    ...(focus ? { focus } : {}),
  };
}

/** API field names -> form field names, for a 422 from the API. */
export function formFieldErrors(error: ApiError | null): RunFormErrors {
  const f = error?.fieldErrors ?? {};
  const pick = (key: string) => f[key] ?? Object.entries(f).find(([k]) => k.startsWith(`${key}.`))?.[1];
  return {
    maxSteps: pick("max_steps"),
    minutes: pick("max_duration_s"),
    detectors: pick("detectors"),
    focus: pick("focus"),
  };
}

// --- display --------------------------------------------------------------------------------------

/** "45 s", "2 min 05 s", "1 h 02 min". */
export function formatDuration(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min ${String(s % 60).padStart(2, "0")} s`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

/** How long a run took, or has taken so far; nothing before it started. */
export function runDuration(run: Pick<Run, "started_at" | "finished_at">, now = Date.now()): string | null {
  if (!run.started_at) return null;
  const end = run.finished_at ? Date.parse(run.finished_at) : now;
  return formatDuration(end - Date.parse(run.started_at));
}

export function runErrorMessage(error: ApiError): string {
  switch (error.status) {
    case 404:
      return "This run or its project no longer exists.";
    case 409:
      return error.detail ?? "This cannot be done right now.";
    case 422:
      return "Please check the highlighted fields.";
    case 0:
      return error.detail ?? "The Bug Hunter API cannot be reached.";
    case 503:
      return `The service is temporarily unavailable. Try again in ${error.retryAfter ?? "a few"} seconds.`;
    default:
      return "Something went wrong. Please try again.";
  }
}
