"use client";

/**
 * A finished run's results (US-24..27, NFR-20): its bugs, triage, comparison with an earlier
 * run, report export and screenshot deletion.
 *
 * The bug list is fetched whole (a run has tens of bugs, not thousands) and filtered here, so
 * the severity counts, the precision and the list always come from the same data.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { unwrap, type ApiError, type Schemas } from "./api/client";
import { useApi } from "./api/provider";
import { runKeys, type Run } from "./runs";

export type Bug = Schemas["Bug"];
export type BugList = Schemas["BugList"];
export type Severity = Schemas["Severity"];
export type Category = Schemas["BugCategory"];
export type Triage = Schemas["TriageStatus"];
export type Comparison = Schemas["RunComparison"];
export type ReportFormat = "html" | "pdf";

export const SEVERITIES: readonly Severity[] = ["critical", "high", "medium", "low"];
export const CATEGORIES: readonly Category[] = ["console", "network", "performance", "visual", "validation"];
export const TRIAGES: readonly Triage[] = ["untriaged", "confirmed", "false_positive"];

export const SEVERITY_TEXT: Record<Severity, string> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
  low: "Low",
};
export const SEVERITY_TONE = { critical: "bad", high: "bad", medium: "warning", low: "neutral" } as const;
export const CATEGORY_TEXT: Record<Category, string> = {
  console: "JavaScript",
  network: "HTTP",
  performance: "Speed",
  visual: "Layout",
  validation: "Validation",
};
export const TRIAGE_TEXT: Record<Triage, string> = {
  untriaged: "Not reviewed",
  confirmed: "Confirmed",
  false_positive: "False positive",
};
export const TRIAGE_TONE = { untriaged: "neutral", confirmed: "good", false_positive: "info" } as const;

export const resultKeys = {
  bugs: (runId: string) => ["results", "bugs", runId] as const,
  bug: (id: string) => ["results", "bug", id] as const,
  compare: (head: string, base: string) => ["results", "compare", head, base] as const,
  allCompare: ["results", "compare"] as const,
};

export function useBugs(runId: string, enabled = true) {
  const { client } = useApi();
  return useQuery<BugList, ApiError>({
    queryKey: resultKeys.bugs(runId),
    queryFn: () => unwrap(client.GET("/api/runs/{runId}/bugs", { params: { path: { runId } } })),
    enabled,
  });
}

export function useBug(id: string) {
  const { client } = useApi();
  return useQuery<Bug, ApiError>({
    queryKey: resultKeys.bug(id),
    queryFn: () => unwrap(client.GET("/api/bugs/{bugId}", { params: { path: { bugId: id } } })),
  });
}

/** FR-29: saves the mark and updates the bug wherever it is shown. */
export function useTriage(bug: Pick<Bug, "id" | "run_id">) {
  const { client } = useApi();
  const queryClient = useQueryClient();
  return useMutation<Bug, ApiError, Triage>({
    mutationFn: (triage) =>
      unwrap(client.PATCH("/api/bugs/{bugId}", { params: { path: { bugId: bug.id } }, body: { triage } })),
    onSuccess: (updated) => {
      queryClient.setQueryData(resultKeys.bug(updated.id), updated);
      queryClient.setQueryData<BugList>(resultKeys.bugs(updated.run_id), (list) =>
        list && { ...list, items: list.items.map((b) => (b.id === updated.id ? updated : b)) },
      );
      return queryClient.invalidateQueries({ queryKey: resultKeys.allCompare });
    },
  });
}

/** US-26: bugs of `head` matched with those of the earlier run `base` by fingerprint. */
export function useComparison(head: string, base: string | null) {
  const { client } = useApi();
  return useQuery<Comparison, ApiError>({
    queryKey: resultKeys.compare(head, base ?? ""),
    queryFn: () =>
      unwrap(
        client.GET("/api/runs/{runId}/compare", {
          params: { path: { runId: head }, query: { with: base ?? "" } },
        }),
      ),
    enabled: base !== null,
  });
}

/** The runs `run` can be compared with: earlier, finished runs of its project, newest first. */
export const COMPARE_LIMIT = 50;
export function useEarlierRuns(run: Pick<Run, "id" | "project_id" | "created_at">) {
  const { client } = useApi();
  return useQuery<Run[], ApiError>({
    queryKey: [...runKeys.allHistory(run.project_id), "earlier", run.id],
    queryFn: async () => {
      const page = await unwrap(
        client.GET("/api/projects/{projectId}/runs", {
          params: { path: { projectId: run.project_id }, query: { limit: COMPARE_LIMIT, offset: 0 } },
        }),
      );
      return page.items.filter(
        (r) => r.id !== run.id && r.finished_at !== null && Date.parse(r.created_at) < Date.parse(run.created_at),
      );
    },
  });
}

/** Saves a file the browser has in memory under the given name (a download). */
export function saveFile(blob: Blob, name: string) {
  const href = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = href;
  link.download = name;
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  link.remove();
  // Give the browser a moment to start the download before the memory is released.
  setTimeout(() => URL.revokeObjectURL(href), 10_000);
}

export const reportFileName = (runId: string, format: ReportFormat) => `bughunter-report-${runId}.${format}`;

/**
 * US-27: the report, fetched through the API client (so an expired session is renewed and an
 * error is shown here rather than as a page of JSON), then saved as a file.
 */
export function useReport(runId: string, save: typeof saveFile = saveFile) {
  const { client } = useApi();
  return useMutation<void, ApiError, ReportFormat>({
    mutationFn: async (format) => {
      const blob = await unwrap(
        client.GET("/api/runs/{runId}/report", {
          params: { path: { runId }, query: { format } },
          parseAs: "blob",
        }),
      );
      save(blob as Blob, reportFileName(runId, format));
    },
  });
}

/** NFR-20: deletes every screenshot of a finished run; bugs and steps stay. */
export function useDeleteScreenshots(runId: string) {
  const { client } = useApi();
  const queryClient = useQueryClient();
  return useMutation<void, ApiError, void>({
    mutationFn: async () => {
      await unwrap(client.DELETE("/api/runs/{runId}/screenshots", { params: { path: { runId } } }));
    },
    // The bugs no longer point at an image.
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["results"] }),
  });
}

// --- filtering and statistics -------------------------------------------------------------

export type BugFilter = { severities: Severity[]; categories: Category[]; triage: Triage | "all" };
export const NO_FILTER: BugFilter = { severities: [], categories: [], triage: "all" };

export const isFiltered = (f: BugFilter) => f.severities.length > 0 || f.categories.length > 0 || f.triage !== "all";

/** An empty list of severities or categories means all of them. Keeps the API's order. */
export function filterBugs(bugs: Bug[], f: BugFilter): Bug[] {
  return bugs.filter(
    (b) =>
      (f.severities.length === 0 || f.severities.includes(b.severity)) &&
      (f.categories.length === 0 || f.categories.includes(b.category)) &&
      (f.triage === "all" || b.triage === f.triage),
  );
}

/**
 * Precision (SRS glossary: real bugs reported ÷ all bugs reported) over the bugs reviewed so
 * far; null until at least one is marked.
 */
export function precision(bugs: Pick<Bug, "triage">[]): { confirmed: number; falsePositives: number; value: number | null } {
  const confirmed = bugs.filter((b) => b.triage === "confirmed").length;
  const falsePositives = bugs.filter((b) => b.triage === "false_positive").length;
  const reviewed = confirmed + falsePositives;
  return { confirmed, falsePositives, value: reviewed === 0 ? null : confirmed / reviewed };
}

// --- evidence --------------------------------------------------------------------------------

const KEY_TEXT: Record<string, string> = {
  request_url: "Request URL",
  status: "HTTP status",
  method: "Method",
  failure: "Failure",
  linked_from: "Linked from",
  message: "Message",
  source: "Source",
  load_ms: "Load time (ms)",
  threshold_ms: "Limit (ms)",
  timeout: "Timed out",
  selector: "Element",
  check: "Check",
  judge: "Found by",
  explanation: "Explanation",
};

const label = (key: string) => {
  const text = key.replace(/_/g, " ").trim();
  return KEY_TEXT[key] ?? text.charAt(0).toUpperCase() + text.slice(1);
};

function show(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

/** The evidence as label/value rows, in the order the detector wrote them. */
export function evidenceRows(evidence: Record<string, unknown>): [string, string][] {
  return Object.entries(evidence).map(([key, value]) => [label(key), show(value)]);
}

/** Error text for results actions. */
export function resultErrorMessage(error: ApiError): string {
  switch (error.status) {
    case 404:
      return "This run or bug no longer exists.";
    case 409:
      return "This is possible once the run has finished.";
    case 422:
      return error.detail ?? "This request was not accepted.";
    case 0:
      return error.detail ?? "The Bug Hunter API cannot be reached.";
    case 503:
      return `The service is temporarily unavailable. Try again in ${error.retryAfter ?? "a few"} seconds.`;
    default:
      return "Something went wrong. Please try again.";
  }
}
