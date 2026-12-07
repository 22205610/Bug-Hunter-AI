import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "./api/client";
import {
  DEFAULT_FORM,
  formFieldErrors,
  formatDuration,
  isActive,
  runDuration,
  runErrorMessage,
  runFormErrors,
  toRunConfig,
} from "./runs";

describe("the form's defaults (US-7)", () => {
  it("are 30 steps, 5 minutes and every detector", () => {
    expect(DEFAULT_FORM).toMatchObject({ maxSteps: "30", minutes: "5", focus: "" });
    expect(DEFAULT_FORM.detectors).toEqual(["console", "network", "performance", "visual", "validation"]);
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.resetModules();
  });

  it.each([
    ["ollama", "ollama"],
    ["gemini", "gemini"],
    ["", "gemini"],
    ["something-else", "gemini"],
  ])("take the configured provider: %j -> %s", async (configured, provider) => {
    vi.stubEnv("NEXT_PUBLIC_DEFAULT_LLM_PROVIDER", configured);
    vi.resetModules();
    const runs = await import("./runs");
    expect(runs.DEFAULT_PROVIDER).toBe(provider);
    expect(runs.DEFAULT_FORM.provider).toBe(provider);
  });
});

describe("runFormErrors", () => {
  it.each(["500", "0", "-1", "2.5", "", "abc", "101"])("refuses %j steps with the US-7 message", (steps) => {
    expect(runFormErrors({ ...DEFAULT_FORM, maxSteps: steps }).maxSteps).toBe(
      "Max steps must be between 1 and 100.",
    );
  });

  it.each(["1", "100", " 42 "])("accepts %j steps", (steps) => {
    expect(runFormErrors({ ...DEFAULT_FORM, maxSteps: steps })).toEqual({});
  });

  it("checks minutes, detectors and focus", () => {
    expect(
      runFormErrors({ ...DEFAULT_FORM, minutes: "16", detectors: [], focus: "f".repeat(501) }),
    ).toEqual({
      minutes: "The time limit must be between 1 and 15 minutes.",
      detectors: "Choose at least one kind of bug to look for.",
      focus: "Use at most 500 characters.",
    });
    expect(runFormErrors({ ...DEFAULT_FORM, minutes: "0" }).minutes).toBeDefined();
  });
});

describe("toRunConfig", () => {
  it("converts minutes to seconds, keeps detector order and drops an empty focus", () => {
    expect(
      toRunConfig({ maxSteps: " 12 ", minutes: "2", provider: "ollama", detectors: ["visual", "console"], focus: "  " }),
    ).toEqual({ max_steps: 12, max_duration_s: 120, llm_provider: "ollama", detectors: ["console", "visual"] });
    expect(toRunConfig({ ...DEFAULT_FORM, focus: " test the checkout " }).focus).toBe("test the checkout");
  });
});

describe("formFieldErrors", () => {
  it("maps the API's field names (and nested ones) to the form's", () => {
    const error = new ApiError(422, "Invalid", {
      fieldErrors: { max_steps: "too big", "detectors.0": "not a detector", max_duration_s: "x", focus: "y" },
    });
    expect(formFieldErrors(error)).toEqual({
      maxSteps: "too big",
      minutes: "x",
      detectors: "not a detector",
      focus: "y",
    });
    expect(formFieldErrors(null)).toEqual({
      maxSteps: undefined,
      minutes: undefined,
      detectors: undefined,
      focus: undefined,
    });
  });
});

describe("durations", () => {
  it.each([
    [0, "0 s"],
    [-5000, "0 s"],
    [45_400, "45 s"],
    [125_000, "2 min 05 s"],
    [3_720_000, "1 h 02 min"],
  ])("%d ms -> %s", (ms, text) => {
    expect(formatDuration(ms)).toBe(text);
  });

  it("run from start to finish, or to now, and not before the start", () => {
    const start = "2026-12-07T10:00:00Z";
    expect(runDuration({ started_at: null, finished_at: null })).toBeNull();
    expect(runDuration({ started_at: start, finished_at: "2026-12-07T10:01:30Z" })).toBe("1 min 30 s");
    expect(runDuration({ started_at: start, finished_at: null }, Date.parse("2026-12-07T10:00:20Z"))).toBe("20 s");
  });
});

describe("isActive", () => {
  it("is queued or running", () => {
    expect(["queued", "running", "completed", "failed", "cancelled", "timed_out"].filter((s) => isActive(s as never))).toEqual([
      "queued",
      "running",
    ]);
  });
});

describe("runErrorMessage", () => {
  it.each([
    [new ApiError(404, "Not Found"), "This run or its project no longer exists."],
    [new ApiError(409, "Conflict", { detail: "The run has already finished." }), "The run has already finished."],
    [new ApiError(409, "Conflict"), "This cannot be done right now."],
    [new ApiError(422, "Invalid"), "Please check the highlighted fields."],
    [new ApiError(0, "Network error"), "The Bug Hunter API cannot be reached."],
    [
      new ApiError(503, "Unavailable", { detail: "Runs cannot be started right now.", retryAfter: 30 }),
      "The service is temporarily unavailable. Try again in 30 seconds.",
    ],
    [new ApiError(503, "Unavailable"), "The service is temporarily unavailable. Try again in a few seconds."],
    [new ApiError(500, "Internal"), "Something went wrong. Please try again."],
  ])("%o", (error, message) => {
    expect(runErrorMessage(error)).toBe(message);
  });
});
