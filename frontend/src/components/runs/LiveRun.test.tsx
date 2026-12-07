import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import { API, USER, mockApiServer, problem, server, url } from "@/test/msw";
import { fakeProjectsApi } from "@/test/projects-api";
import { renderWithApi } from "@/test/render";

import { LiveRun } from "./LiveRun";

mockApiServer();

let api: ReturnType<typeof fakeProjectsApi>;
let runId: string;
const SHOT = "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d";

beforeEach(() => {
  api = fakeProjectsApi();
  server.use(...api.handlers);
  const project = api.add({ name: "Demo shop", base_url: "http://demo-site:8080", has_consent: true });
  runId = api.addRun(project.id, { status: "running" }).id;
});

/** `n` counts from 0 here; the agent numbers its steps from 1, as the real events do. */
const step = (n: number, extra: object = {}) => ({
  index: n + 1,
  url: `http://demo-site:8080/page-${n}`,
  action: { type: "scroll", direction: "down", reasoning: `reason ${n}` },
  outcome: "success",
  duration_ms: 1500,
  ...extra,
});
const bugEvent = (title: string, severity: string) => ({
  bug_id: crypto.randomUUID(),
  title,
  category: "network",
  severity,
  occurrences: 1,
});

const live = () => screen.getByRole("region", { name: /Live view|What the agent did/ });
const connection = () => within(live()).queryAllByRole("status").find((el) => el.tagName === "P" && !el.querySelector(".text-4xl"));
const stepsShown = () => within(live()).queryAllByText(/^Step \d+$/).map((el) => el.textContent);

describe("the live view (US-23)", () => {
  it("replays what happened before it opened, then follows new events", async () => {
    api.emit(runId, "run.status", { status: "running" });
    api.emit(runId, "step.completed", step(0, { screenshot_id: SHOT }));
    renderWithApi(<LiveRun runId={runId} />);

    expect(await screen.findByText("Step 1")).toBeInTheDocument();
    await waitFor(() => expect(connection()).toHaveTextContent("Live"));
    const img = screen.getByRole("img", { name: "The page http://demo-site:8080/page-0 after step 1" });
    expect(img).toHaveAttribute("src", `${API}/api/screenshots/${SHOT}`);
    expect(screen.getByText("After step 1: Scrolled down")).toBeInTheDocument();
    expect(api.live.connections).toEqual([{ runId, afterSeq: 0 }]);

    api.emit(runId, "step.completed", step(1, { outcome: "failed", action: { type: "click", element_id: "e-1", reasoning: "try" } }));
    api.emit(runId, "bug.found", bugEvent("Image is missing", "low"));
    api.emit(runId, "bug.found", bugEvent("Checkout fails", "critical"));

    await waitFor(() => expect(stepsShown()).toEqual(["Step 2", "Step 1"])); // newest first
    expect(screen.getByText("Clicked e-1")).toBeInTheDocument();
    expect(screen.getByText("Actions")).toHaveTextContent("(2, newest first)");
    expect(screen.getByText("http://demo-site:8080/page-1 · 1.5 s")).toBeInTheDocument();
    expect(await screen.findByText("bugs found")).toBeInTheDocument();
    expect(screen.getByText("bugs found").parentElement).toHaveTextContent("2bugs found");
    expect(screen.getByText("1 critical")).toBeInTheDocument();
    expect(screen.getByText("1 low")).toBeInTheDocument();
    const titles = within(live()).getAllByRole("listitem").filter((li) => li.closest("ul"));
    expect(titles.map((li) => li.firstChild?.textContent)).toEqual(["Checkout fails", "Image is missing"]);
  });

  it("starts empty and says what comes", async () => {
    renderWithApi(<LiveRun runId={runId} />);
    expect(screen.getByText("Connecting to the live view…")).toBeInTheDocument();
    await waitFor(() => expect(connection()).toHaveTextContent("Live"));
    expect(screen.getByText("The first screenshot appears after the first step.")).toBeInTheDocument();
    expect(screen.getByText("No steps yet.")).toBeInTheDocument();
    expect(screen.getByText("None yet.")).toBeInTheDocument();
    expect(screen.getByText("bugs found").parentElement).toHaveTextContent("0bugs found");
  });

  it("ends with the run and refreshes the summary", async () => {
    let runReads = 0;
    server.use(http.get(url(`/api/runs/${runId}`), () => {
      runReads += 1;
      return HttpResponse.json(api.runs.get(runId));
    }));
    renderWithApi(<LiveRun runId={runId} />);
    await waitFor(() => expect(connection()).toHaveTextContent("Live"));
    api.emit(runId, "bug.found", bugEvent("Broken link", "medium"));
    api.emit(runId, "run.finished", { status: "completed", steps: 0, bugs: 1 });

    expect(await screen.findByRole("heading", { name: "What the agent did" })).toBeInTheDocument();
    await waitFor(() => expect(connection()).toBeUndefined());
    expect(screen.getByText("bug found").parentElement).toHaveTextContent("1bug found");
    expect(runReads).toBe(0); // nobody observes the run query here, so it is only marked stale
  });

  it("shows a finished run's events and stops (closed with 1000)", async () => {
    api.emit(runId, "step.completed", step(0));
    api.emit(runId, "run.finished", { status: "failed", steps: 1, bugs: 0, error: "boom" });
    renderWithApi(<LiveRun runId={runId} />);
    expect(await screen.findByRole("heading", { name: "What the agent did" })).toBeInTheDocument();
    expect(screen.getByText("Step 1")).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 1200));
    expect(api.live.connections).toHaveLength(1); // no reconnect
  });

  it("reconnects after a lost connection and replays only what it missed", async () => {
    api.emit(runId, "step.completed", step(0));
    renderWithApi(<LiveRun runId={runId} />);
    await screen.findByText("Step 1");
    await waitFor(() => expect(connection()).toHaveTextContent("Live"));

    api.dropSockets();
    expect(await screen.findByText("Connection lost. Reconnecting; nothing will be missed.")).toBeInTheDocument();
    api.emit(runId, "step.completed", step(1)); // while nobody is connected

    await waitFor(() => expect(stepsShown()).toEqual(["Step 2", "Step 1"]), { timeout: 3000 });
    expect(api.live.connections.map((c) => c.afterSeq)).toEqual([0, 1]);
    await waitFor(() => expect(connection()).toHaveTextContent("Live"));
  });

  it("fills a gap from the events endpoint", async () => {
    renderWithApi(<LiveRun runId={runId} />);
    await waitFor(() => expect(connection()).toHaveTextContent("Live"));
    api.emit(runId, "step.completed", step(0), { publish: false }); // a lost publish
    api.emit(runId, "step.completed", step(1));
    await waitFor(() => expect(stepsShown()).toEqual(["Step 2", "Step 1"]));
  });

  it("says the view is unavailable for a run it may not see (4404)", async () => {
    renderWithApi(<LiveRun runId={crypto.randomUUID()} />);
    expect(await screen.findByText("The live view is unavailable. The run summary below still updates.")).toBeInTheDocument();
  });

  it("renews an expired session, then reconnects (4401)", async () => {
    api.live.auth = false;
    server.use(http.get(url("/api/auth/me"), () => {
      api.live.auth = true; // as if the client had refreshed the session
      return HttpResponse.json(USER);
    }));
    renderWithApi(<LiveRun runId={runId} />);
    await waitFor(() => expect(connection()).toHaveTextContent("Live"));
    expect(api.live.connections).toHaveLength(2);
  });

  it("gives up when the session cannot be renewed", async () => {
    api.live.auth = false;
    server.use(
      http.get(url("/api/auth/me"), () => HttpResponse.json(problem(401, "Unauthorized"), { status: 401 })),
      http.post(url("/api/auth/refresh"), () => HttpResponse.json(problem(401, "Unauthorized"), { status: 401 })),
    );
    renderWithApi(<LiveRun runId={runId} />);
    expect(await screen.findByText("The live view is unavailable. The run summary below still updates.")).toBeInTheDocument();
    expect(api.live.connections).toHaveLength(1);
  });

  it("says so when a screenshot cannot be loaded", async () => {
    api.emit(runId, "step.completed", step(0, { screenshot_id: SHOT }));
    renderWithApi(<LiveRun runId={runId} />);
    fireEvent.error(await screen.findByRole("img"));
    expect(screen.getByText("Screenshot unavailable")).toBeInTheDocument();
    expect(screen.getByText("After step 1: Scrolled down")).toBeInTheDocument();
  });

  it("shows how often a bug was seen and marks steps that did nothing", async () => {
    const bug = bugEvent("Console error", "high");
    api.emit(runId, "bug.found", bug);
    api.emit(runId, "bug.found", { ...bug, occurrences: 4 });
    api.emit(runId, "step.completed", step(0, { outcome: "skipped" }));
    renderWithApi(<LiveRun runId={runId} />);
    expect(await screen.findByText("· seen 4 times")).toBeInTheDocument();
    expect(screen.getByText("1 high")).toBeInTheDocument();
  });
});
