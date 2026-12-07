import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { mockApiServer, problem, server, url } from "@/test/msw";
import { navigation } from "@/test/navigation";
import { fakeProjectsApi } from "@/test/projects-api";
import { renderWithApi } from "@/test/render";

import { RunDetail } from "../runs/RunDetail";

vi.mock("next/navigation", () => import("@/test/navigation"));
mockApiServer();

let api: ReturnType<typeof fakeProjectsApi>;

beforeEach(() => {
  navigation.reset();
  api = fakeProjectsApi();
  server.use(...api.handlers);
});

function finishedRun(status: "completed" | "running" = "completed") {
  const project = api.add({ name: "Demo shop", base_url: "http://demo-site:8080", has_consent: true });
  const run = api.addRun(project.id, { status, finished_at: status === "completed" ? "2026-12-07T10:30:00Z" : null });
  if (status === "completed") api.emit(run.id, "run.finished", { status, steps: 0, bugs: 0 });
  return { project, run };
}

function open(runId: string) {
  navigation.params = { runId };
  return renderWithApi(<RunDetail />);
}

const results = () => screen.getByRole("region", { name: "Results" });
const listed = () => within(within(results()).getByRole("list", { name: "Bugs" })).getAllByRole("link").map((a) => a.textContent);
const count = (severity: string) => within(results()).getByText(severity, { selector: "dt" }).nextElementSibling?.textContent;

describe("a finished run's results (US-24)", () => {
  it("shows counts per severity and the bugs from critical to low, before the live view", async () => {
    const { run } = finishedRun();
    api.addBug(run.id, { title: "Image missing", severity: "low", category: "network" });
    api.addBug(run.id, { title: "Checkout crashes", severity: "critical", category: "console" });
    api.addBug(run.id, { title: "Slow page", severity: "medium", category: "performance", occurrences: 3 });
    open(run.id);

    expect(await within(await screen.findByRole("region", { name: "Results" })).findByText("3 bugs, most severe first")).toBeInTheDocument();
    expect(listed()).toEqual(["Checkout crashes", "Slow page", "Image missing"]);
    expect([count("Critical"), count("High"), count("Medium"), count("Low")]).toEqual(["1", "0", "1", "1"]);
    expect(within(results()).getByText("· seen 3 times")).toBeInTheDocument();
    expect(within(results()).getByRole("link", { name: "Checkout crashes" })).toHaveAttribute("href", expect.stringMatching(/^\/bugs\//));

    await screen.findByRole("heading", { name: "What the agent did" });
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings.indexOf("Results")).toBeLessThan(headings.indexOf("What the agent did"));
    expect(headings).toEqual(expect.arrayContaining(["Compare with an earlier run", "Report", "Screenshots"]));
  });

  it("filters by type, severity and review, and clears the filters", async () => {
    const user = userEvent.setup();
    const { run } = finishedRun();
    api.addBug(run.id, { title: "Broken link", severity: "high", category: "network" });
    api.addBug(run.id, { title: "Console error", severity: "high", category: "console" });
    api.addBug(run.id, { title: "Missing image", severity: "low", category: "network", triage: "confirmed" });
    open(run.id);
    await screen.findByText("3 bugs, most severe first");

    await user.click(within(results()).getByRole("checkbox", { name: "HTTP" }));
    expect(listed()).toEqual(["Broken link", "Missing image"]);
    expect(within(results()).getByText("Showing 2 of 3 bugs")).toHaveAttribute("role", "status");
    expect(count("High")).toBe("2"); // counts are for the whole run

    await user.click(within(results()).getByRole("checkbox", { name: "Low" }));
    expect(listed()).toEqual(["Missing image"]);

    await user.selectOptions(within(results()).getByLabelText("Review"), "untriaged");
    expect(within(results()).getByText("No bugs match these filters.")).toBeInTheDocument();

    await user.click(within(results()).getByRole("button", { name: "Clear filters" }));
    expect(listed()).toHaveLength(3);
    expect(within(results()).getByRole("checkbox", { name: "HTTP" })).not.toBeChecked();
    expect(within(results()).queryByRole("button", { name: "Clear filters" })).not.toBeInTheDocument();
  });

  it("says so when the run found nothing", async () => {
    const { run } = finishedRun();
    open(run.id);
    expect(await screen.findByText("No bugs were found in this run.")).toBeInTheDocument();
  });

  it("shows no results while the run is still going", async () => {
    const { run } = finishedRun("running");
    open(run.id);
    await screen.findByRole("heading", { name: "Live view" });
    expect(screen.queryByRole("region", { name: "Results" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Report" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Screenshots" })).not.toBeInTheDocument();
  });

  it("offers to try again when the bugs cannot be loaded", async () => {
    const user = userEvent.setup();
    const { run } = finishedRun();
    api.addBug(run.id, { title: "Broken link" });
    let fail = true;
    server.use(
      http.get(url(`/api/runs/${run.id}/bugs`), () =>
        fail ? HttpResponse.json(problem(500, "Internal Server Error"), { status: 500 }) : undefined,
      ),
    );
    open(run.id);
    expect(await within(await screen.findByRole("region", { name: "Results" })).findByRole("alert")).toHaveTextContent(
      "Something went wrong. Please try again.",
    );
    fail = false;
    await user.click(within(results()).getByRole("button", { name: "Try again" }));
    expect(await within(results()).findByRole("link", { name: "Broken link" })).toBeInTheDocument();
  });
});

describe("triage (US-25)", () => {
  it("saves a mark and updates the run's precision", async () => {
    const user = userEvent.setup();
    const { run } = finishedRun();
    const real = api.addBug(run.id, { title: "Broken link", severity: "high" });
    api.addBug(run.id, { title: "Flaky warning", severity: "low" });
    open(run.id);
    await screen.findByText("2 bugs, most severe first");
    expect(within(results()).getByText(/Mark bugs as confirmed or false positive/)).toBeInTheDocument();

    await user.selectOptions(within(results()).getByLabelText("Review of “Broken link”"), "confirmed");
    expect(await within(results()).findByText("Precision 100%")).toBeInTheDocument();
    expect(api.calls).toContainEqual({ method: "PATCH", path: `/api/bugs/${real.id}`, body: { triage: "confirmed" } });

    await user.selectOptions(within(results()).getByLabelText("Review of “Flaky warning”"), "false_positive");
    expect(await within(results()).findByText("Precision 50%")).toBeInTheDocument();
    expect(within(results()).getByText("Precision 50%").parentElement).toHaveTextContent(
      "(1 confirmed, 1 false positive; 0 not reviewed)",
    );
    expect(api.bugs.get(real.id)?.triage).toBe("confirmed");
  });

  it("says when a mark was not saved and keeps the old one", async () => {
    const user = userEvent.setup();
    const { run } = finishedRun();
    const b = api.addBug(run.id, { title: "Broken link" });
    server.use(http.patch(url(`/api/bugs/${b.id}`), () => HttpResponse.json(problem(404, "Not Found"), { status: 404 })));
    open(run.id);
    const select = await within(await screen.findByRole("region", { name: "Results" })).findByLabelText("Review of “Broken link”");
    await user.selectOptions(select, "confirmed");
    expect(await within(results()).findByRole("alert")).toHaveTextContent("Not saved: This run or bug no longer exists.");
    await waitFor(() => expect(select).toHaveValue("untriaged"));
    expect(select).toHaveAccessibleDescription("Not saved: This run or bug no longer exists.");
  });
});
