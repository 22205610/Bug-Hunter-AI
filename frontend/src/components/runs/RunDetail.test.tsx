import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { mockApiServer, problem, server, url } from "@/test/msw";
import { navigation } from "@/test/navigation";
import { fakeProjectsApi } from "@/test/projects-api";
import { renderWithApi } from "@/test/render";

import { RunDetail } from "./RunDetail";

vi.mock("next/navigation", () => import("@/test/navigation"));
mockApiServer();

let api: ReturnType<typeof fakeProjectsApi>;

beforeEach(() => {
  navigation.reset();
  api = fakeProjectsApi();
  server.use(...api.handlers);
});

function openRun(fields: Parameters<typeof api.addRun>[1] = {}) {
  const project = api.add({ name: "Demo shop", base_url: "http://demo-site:8080", has_consent: true });
  const run = api.addRun(project.id, fields);
  navigation.params = { runId: run.id };
  renderWithApi(<RunDetail />);
  return { project, run };
}

const summary = () => screen.getByRole("region", { name: "Summary" });
const fact = (term: string) =>
  within(summary()).getByText(term, { selector: "dt" }).nextElementSibling?.textContent;

describe("the run page", () => {
  it("shows a queued run, its settings and a way back to its project", async () => {
    const { project } = openRun({
      config: { max_steps: 12, max_duration_s: 120, llm_provider: "ollama", detectors: ["console", "visual"], focus: "checkout" },
    });
    expect(await screen.findByText("Queued")).toBeInTheDocument();
    expect(screen.getByText("Waiting for a free worker.")).toHaveAttribute("role", "status");
    expect(await screen.findByRole("link", { name: "← Demo shop" })).toHaveAttribute("href", `/projects/${project.id}`);
    expect(fact("Steps")).toBe("0 of at most 12");
    expect(screen.getByText("Waiting to start")).toBeInTheDocument();
    expect(fact("AI model")).toBe("Ollama (on this computer)");
    expect(fact("Time limit")).toBe("2 min");
    expect(fact("Look for")).toBe("JavaScript errors, Layout problems");
    expect(fact("Focus")).toBe("checkout");
    expect(within(summary()).queryByText("Started")).not.toBeInTheDocument();
  });

  it("follows the run by itself until it ends (US-8)", async () => {
    const { run } = openRun();
    await screen.findByText("Queued");

    Object.assign(api.runs.get(run.id)!, {
      status: "running",
      started_at: new Date(Date.now() - 5000).toISOString(),
      stats: { ...run.stats, steps: 3, llm_calls: 3 },
    });
    expect(await screen.findByText("Running", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByText(/This page updates by itself\./)).toHaveAttribute("role", "status");
    expect(fact("Steps")).toBe("3 of at most 30");
    expect(fact("Duration")).toMatch(/^\d+ s$/);
    const progress = screen.getByRole("progressbar", { name: "Steps taken" });
    expect(progress).toHaveAttribute("aria-valuenow", "3");
    expect(progress).toHaveAttribute("aria-valuemax", "30");
    expect(screen.getByText("Exploring the site")).toBeInTheDocument();

    Object.assign(api.runs.get(run.id)!, {
      status: "completed",
      finished_at: new Date().toISOString(),
      stats: { ...run.stats, steps: 30, bugs: 4, llm_calls: 30 },
    });
    expect(await screen.findByText("Completed", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(fact("Bugs found")).toBe("4");
    expect(screen.queryByRole("button", { name: "Cancel run" })).not.toBeInTheDocument();
  }, 15_000);

  it("shows why a run failed", async () => {
    openRun({ status: "failed", started_at: "2026-12-07T10:00:00Z", finished_at: "2026-12-07T10:00:42Z", error: "no LLM available" });
    expect(await screen.findByText("Failed")).toBeInTheDocument();
    expect(screen.getByText("no LLM available")).toBeInTheDocument();
    expect(fact("Duration")).toBe("42 s");
  });

  it.each([
    ["timed_out", "Timed out", "The run reached its time limit."],
    ["cancelled", "Cancelled", "What it recorded before is kept."],
  ] as const)("explains a %s run", async (status, label, text) => {
    openRun({ status });
    expect(await screen.findByText(label)).toBeInTheDocument();
    expect(screen.getByText(new RegExp(text.replace(".", "\\.")))).toHaveAttribute("role", "status");
  });

  it("says when the run does not exist", async () => {
    navigation.params = { runId: crypto.randomUUID() };
    renderWithApi(<RunDetail />);
    expect(await screen.findByRole("heading", { name: "Run not found" })).toBeInTheDocument();
  });

  it("offers a retry when the run cannot be loaded", async () => {
    let calls = 0;
    const project = api.add({ name: "Shop", base_url: "https://s.example" });
    const run = api.addRun(project.id);
    server.use(
      http.get(url("/api/runs/:id"), () => {
        calls += 1;
        return calls === 1 ? HttpResponse.json(problem(503, "Unavailable"), { status: 503 }) : HttpResponse.json(run);
      }),
    );
    navigation.params = { runId: run.id };
    renderWithApi(<RunDetail />);
    expect(await screen.findByRole("heading", { name: "Run unavailable" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Queued")).toBeInTheDocument();
  });
});

describe("cancelling (US-9)", () => {
  it("cancels a running run", async () => {
    const { run } = openRun({ status: "running", started_at: new Date().toISOString() });
    await userEvent.click(await screen.findByRole("button", { name: "Cancel run" }));
    expect(await screen.findByText("Cancelled")).toBeInTheDocument();
    expect(api.runs.get(run.id)?.status).toBe("cancelled");
    expect(screen.queryByRole("button", { name: "Cancel run" })).not.toBeInTheDocument();
  });

  it("shows how the run ended when it finished first (409)", async () => {
    const { run } = openRun({ status: "running", started_at: new Date().toISOString() });
    await screen.findByRole("button", { name: "Cancel run" });
    Object.assign(api.runs.get(run.id)!, { status: "completed", finished_at: new Date().toISOString() });
    await userEvent.click(screen.getByRole("button", { name: "Cancel run" }));
    await waitFor(() => expect(screen.getByText("Completed")).toBeInTheDocument());
  });
});
