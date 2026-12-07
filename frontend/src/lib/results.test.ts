import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "./api/client";
import {
  NO_FILTER,
  evidenceRows,
  filterBugs,
  isFiltered,
  precision,
  reportFileName,
  resultErrorMessage,
  saveFile,
  type Bug,
} from "./results";

const bug = (id: string, fields: Partial<Bug>): Bug => ({
  id,
  run_id: "r",
  fingerprint: id,
  title: id,
  category: "network",
  severity: "low",
  url: "/",
  detector: "network",
  confidence: 1,
  occurrences: 1,
  repro_steps: [],
  evidence: {},
  triage: "untriaged",
  ...fields,
});

const BUGS = [
  bug("a", { severity: "critical", category: "console", triage: "confirmed" }),
  bug("b", { severity: "high", category: "network" }),
  bug("c", { severity: "low", category: "network", triage: "false_positive" }),
  bug("d", { severity: "low", category: "visual", triage: "confirmed" }),
];
const ids = (bugs: Bug[]) => bugs.map((b) => b.id);

describe("filterBugs", () => {
  it("shows everything without a filter, in the given order", () => {
    expect(ids(filterBugs(BUGS, NO_FILTER))).toEqual(["a", "b", "c", "d"]);
    expect(isFiltered(NO_FILTER)).toBe(false);
  });

  it.each([
    [{ categories: ["network" as const] }, ["b", "c"]],
    [{ severities: ["low" as const, "critical" as const] }, ["a", "c", "d"]],
    [{ triage: "confirmed" as const }, ["a", "d"]],
    [{ categories: ["network" as const], triage: "untriaged" as const }, ["b"]],
    [{ categories: ["performance" as const] }, []],
  ])("%j", (filter, expected) => {
    const f = { ...NO_FILTER, ...filter };
    expect(isFiltered(f)).toBe(true);
    expect(ids(filterBugs(BUGS, f))).toEqual(expected);
  });
});

describe("precision", () => {
  it("is confirmed ÷ reviewed, ignoring bugs not reviewed", () => {
    expect(precision(BUGS)).toEqual({ confirmed: 2, falsePositives: 1, value: 2 / 3 });
  });

  it("is unknown until a bug is reviewed", () => {
    expect(precision([bug("x", {})]).value).toBeNull();
    expect(precision([]).value).toBeNull();
  });
});

describe("evidenceRows", () => {
  it("names known keys, words others, and shows any value as text", () => {
    expect(
      evidenceRows({
        request_url: "http://x/a.png",
        status: 404,
        timeout: true,
        cached: false,
        extra_info: { a: 1 },
        nothing: null,
      }),
    ).toEqual([
      ["Request URL", "http://x/a.png"],
      ["HTTP status", "404"],
      ["Timed out", "Yes"],
      ["Cached", "No"],
      ["Extra info", '{"a":1}'],
      ["Nothing", "—"],
    ]);
  });
});

describe("resultErrorMessage", () => {
  it.each([
    [new ApiError(404, "Not Found"), "This run or bug no longer exists."],
    [new ApiError(409, "Conflict"), "This is possible once the run has finished."],
    [new ApiError(422, "x", { detail: "Only runs of the same project can be compared." }), "Only runs of the same project can be compared."],
    [new ApiError(422, "x"), "This request was not accepted."],
    [new ApiError(0, "Network error", { detail: "Offline." }), "Offline."],
    [new ApiError(0, "Network error"), "The Bug Hunter API cannot be reached."],
    [new ApiError(503, "x", { retryAfter: 7 }), "The service is temporarily unavailable. Try again in 7 seconds."],
    [new ApiError(503, "x"), "The service is temporarily unavailable. Try again in a few seconds."],
    [new ApiError(500, "x"), "Something went wrong. Please try again."],
  ])("%s", (error, text) => {
    expect(resultErrorMessage(error)).toBe(text);
  });
});

describe("saveFile", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("downloads the data under its name, then releases it", () => {
    vi.useFakeTimers();
    const create = vi.fn(() => "blob:report");
    const revoke = vi.fn();
    Object.assign(URL, { createObjectURL: create, revokeObjectURL: revoke });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const blob = new Blob(["x"]);
    saveFile(blob, reportFileName("r1", "pdf"));
    expect(create).toHaveBeenCalledWith(blob);
    const clicked = click.mock.contexts[0] as HTMLAnchorElement;
    expect(clicked.download).toBe("bughunter-report-r1.pdf");
    expect(clicked.href).toBe("blob:report");
    expect(document.querySelector("a[download]")).toBeNull(); // removed again
    expect(revoke).not.toHaveBeenCalled();
    vi.advanceTimersByTime(10_000);
    expect(revoke).toHaveBeenCalledWith("blob:report");
  });
});
