import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { API, mockApiServer, problem, server, url } from "@/test/msw";
import { navigation } from "@/test/navigation";
import { fakeProjectsApi } from "@/test/projects-api";
import { renderWithApi } from "@/test/render";

import { BugDetail } from "./BugDetail";

vi.mock("next/navigation", () => import("@/test/navigation"));
mockApiServer();

let api: ReturnType<typeof fakeProjectsApi>;
let runId: string;
const SHOT = "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d";

beforeEach(() => {
  navigation.reset();
  api = fakeProjectsApi();
  server.use(...api.handlers);
  const project = api.add({ name: "Demo shop", base_url: "http://demo-site:8080", has_consent: true });
  runId = api.addRun(project.id, { status: "completed" }).id;
});

function open(bugId: string) {
  navigation.params = { bugId };
  return renderWithApi(<BugDetail />);
}

const fact = (term: string) =>
  within(screen.getByRole("region", { name: "Details" })).getByText(term, { selector: "dt" }).nextElementSibling?.textContent;

describe("the bug page", () => {
  it("shows the bug, how to reproduce it, its evidence and screenshot", async () => {
    const bug = api.addBug(runId, {
      title: "Image request failed with 404",
      description: "The product image is missing.",
      severity: "high",
      category: "network",
      url: "http://demo-site:8080/products",
      detector: "network",
      confidence: 0.85,
      occurrences: 2,
      screenshot_id: SHOT,
      repro_steps: ["1. Open http://demo-site:8080/", "2. Click 'Products'", "3. …", "4. Scroll down"],
      evidence: { request_url: "http://demo-site:8080/img/x.png", status: 404, method: "GET" },
    });
    open(bug.id);

    expect(await screen.findByRole("heading", { level: 1, name: "Image request failed with 404" })).toBeInTheDocument();
    expect(screen.getByText("The product image is missing.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "← Run" })).toHaveAttribute("href", `/runs/${runId}`);
    expect(screen.getByText("Not reviewed", { selector: "span" })).toBeInTheDocument();
    expect([fact("Type"), fact("Severity"), fact("Page"), fact("Seen"), fact("Found by"), fact("Confidence")]).toEqual([
      "HTTP",
      "High",
      "http://demo-site:8080/products",
      "2 times",
      "network",
      "85%",
    ]);
    const steps = within(screen.getByRole("region", { name: "Steps to reproduce" })).getAllByRole("listitem");
    expect(steps.map((li) => li.textContent)).toEqual(["Open http://demo-site:8080/", "Click 'Products'", "…", "Scroll down"]);
    const evidence = screen.getByRole("region", { name: "Evidence" });
    expect(within(evidence).getByText("Request URL").nextElementSibling).toHaveTextContent("http://demo-site:8080/img/x.png");
    expect(within(evidence).getByText("HTTP status").nextElementSibling).toHaveTextContent("404");
    const img = screen.getByRole("img", { name: "The page http://demo-site:8080/products when the bug was found" });
    expect(img).toHaveAttribute("src", `${API}/api/screenshots/${SHOT}`);
    fireEvent.error(img);
    expect(screen.getByText("Screenshot unavailable")).toBeInTheDocument();
  });

  it("saves a review and shows it", async () => {
    const user = userEvent.setup();
    const bug = api.addBug(runId, { title: "Broken link" });
    open(bug.id);
    await user.selectOptions(await screen.findByLabelText("Review of this bug"), "false_positive");
    expect(await screen.findByText("False positive", { selector: "span" })).toBeInTheDocument();
    expect(api.bugs.get(bug.id)?.triage).toBe("false_positive");
  });

  it("says what is missing for a bug without steps, evidence or screenshot", async () => {
    const bug = api.addBug(runId, { repro_steps: [], evidence: {}, screenshot_id: null, occurrences: 1 });
    open(bug.id);
    expect(await screen.findByText("No steps were recorded.")).toBeInTheDocument();
    expect(screen.getByText("None recorded.")).toBeInTheDocument();
    expect(screen.getByText("No screenshot (none was taken, or they were deleted).")).toBeInTheDocument();
    expect(fact("Seen")).toBe("Once");
  });

  it("says when the bug does not exist", async () => {
    open(crypto.randomUUID());
    expect(await screen.findByRole("heading", { name: "Bug not found" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "← All projects" })).toHaveAttribute("href", "/projects");
  });

  it("offers to try again when the bug cannot be loaded", async () => {
    const user = userEvent.setup();
    const bug = api.addBug(runId, { title: "Broken link" });
    let fail = true;
    server.use(
      http.get(url(`/api/bugs/${bug.id}`), () =>
        fail ? HttpResponse.json(problem(503, "Service Unavailable"), { status: 503, headers: { "Retry-After": "5" } }) : undefined,
      ),
    );
    open(bug.id);
    expect(await screen.findByRole("heading", { name: "Bug unavailable" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Try again in 5 seconds.");
    fail = false;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Broken link" })).toBeInTheDocument();
  });
});
