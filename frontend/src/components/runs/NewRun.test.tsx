import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { mockApiServer, problem, server, url } from "@/test/msw";
import { navigation } from "@/test/navigation";
import { fakeProjectsApi } from "@/test/projects-api";
import { renderWithApi } from "@/test/render";

import { NewRun } from "./NewRun";

vi.mock("next/navigation", () => import("@/test/navigation"));
mockApiServer();

let api: ReturnType<typeof fakeProjectsApi>;

beforeEach(() => {
  navigation.reset();
  api = fakeProjectsApi();
  server.use(...api.handlers);
});

async function openForm(consent = true) {
  const project = api.add({ name: "Demo shop", base_url: "http://demo-site:8080", has_consent: consent });
  navigation.params = { projectId: project.id };
  renderWithApi(<NewRun />);
  await screen.findByRole("heading", { name: "New run" });
  return project;
}

const start = () => userEvent.click(screen.getByRole("button", { name: "Start run" }));

describe("the run form (US-7)", () => {
  it("opens with the defaults: 30 steps, 5 minutes, the configured provider, every detector", async () => {
    await openForm();
    expect(screen.getByLabelText("Max steps")).toHaveValue(30);
    expect(screen.getByLabelText("Time limit (minutes)")).toHaveValue(5);
    expect(screen.getByRole("radio", { name: /^Gemini/ })).toBeChecked();
    const lookFor = screen.getByRole("group", { name: "Look for" });
    const boxes = within(lookFor).getAllByRole("checkbox");
    expect(boxes).toHaveLength(5);
    for (const box of boxes) expect(box).toBeChecked();
    expect(screen.getByRole("link", { name: "← Demo shop" })).toBeInTheDocument();
  });

  it("starts the run with the chosen settings and opens it", async () => {
    const project = await openForm();
    const user = userEvent.setup();
    await user.clear(screen.getByLabelText("Max steps"));
    await user.type(screen.getByLabelText("Max steps"), "12");
    await user.clear(screen.getByLabelText("Time limit (minutes)"));
    await user.type(screen.getByLabelText("Time limit (minutes)"), "2");
    await user.click(screen.getByRole("radio", { name: /^Ollama/ }));
    await user.click(screen.getByRole("checkbox", { name: "Slow pages" }));
    await user.type(screen.getByLabelText("Focus (optional)"), "test the checkout");
    await start();

    await waitFor(() => expect(navigation.push).toHaveBeenCalledOnce());
    const [run] = api.runs.values();
    expect(navigation.push).toHaveBeenCalledWith(`/runs/${run.id}`);
    expect(api.calls).toEqual([
      {
        method: "POST",
        path: `/api/projects/${project.id}/runs`,
        body: {
          max_steps: 12,
          max_duration_s: 120,
          llm_provider: "ollama",
          detectors: ["console", "network", "visual", "validation"],
          focus: "test the checkout",
        },
      },
    ]);
  });

  it("says 500 steps is out of range and sends nothing", async () => {
    await openForm();
    await userEvent.clear(screen.getByLabelText("Max steps"));
    await userEvent.type(screen.getByLabelText("Max steps"), "500");
    await start();
    expect(screen.getByLabelText("Max steps")).toHaveAccessibleDescription(
      expect.stringContaining("Max steps must be between 1 and 100."),
    );
    expect(api.calls).toEqual([]);
  });

  it("needs at least one detector", async () => {
    await openForm();
    const user = userEvent.setup();
    for (const box of within(screen.getByRole("group", { name: "Look for" })).getAllByRole("checkbox")) {
      await user.click(box);
    }
    await start();
    expect(screen.getByRole("group", { name: "Look for" })).toHaveAccessibleDescription(
      "Choose at least one kind of bug to look for.",
    );
    expect(api.calls).toEqual([]);
  });

  it("explains Gemini's privacy terms only while Gemini is chosen", async () => {
    await openForm();
    const note = screen.getByRole("note");
    expect(note).toHaveTextContent("free tier, Google may use the data");
    expect(note).toHaveTextContent("Ollama runs the model on your own computer and keeps the data there");
    expect(note).toHaveTextContent("saved site password is never sent to any model");
    await userEvent.click(screen.getByRole("radio", { name: /^Ollama/ }));
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });

  it("shows the API's field errors on their fields", async () => {
    server.use(
      http.post(url("/api/projects/:id/runs"), () =>
        HttpResponse.json(
          problem(422, "Validation failed", { errors: [{ field: "max_steps", message: "too many" }] }),
          { status: 422 },
        ),
      ),
    );
    await openForm();
    await start();
    expect(await screen.findByRole("alert")).toHaveTextContent("Please check the highlighted fields.");
    expect(screen.getByLabelText("Max steps")).toHaveAccessibleDescription(expect.stringContaining("too many"));
  });

  it("says when runs cannot be started right now", async () => {
    server.use(
      http.post(url("/api/projects/:id/runs"), () =>
        HttpResponse.json(problem(503, "Unavailable"), { status: 503, headers: { "Retry-After": "30" } }),
      ),
    );
    await openForm();
    await start();
    expect(await screen.findByRole("alert")).toHaveTextContent("Try again in 30 seconds.");
    expect(navigation.push).not.toHaveBeenCalled();
  });
});

describe("without testing permission (US-6)", () => {
  it("refuses to start and asks for the permission; once given, the run starts", async () => {
    await openForm(false);
    expect(screen.getByRole("region", { name: /Testing permission/ })).toBeInTheDocument();

    await start();
    expect(screen.getByRole("alert")).toHaveTextContent("Confirm that you may test this site first");
    expect(api.calls).toEqual([]);

    const consent = screen.getByRole("region", { name: /Testing permission/ });
    await userEvent.click(within(consent).getByRole("checkbox"));
    await userEvent.click(within(consent).getByRole("button", { name: "Confirm permission" }));
    await waitFor(() =>
      expect(screen.queryByRole("region", { name: /Testing permission/ })).not.toBeInTheDocument(),
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    await start();
    await waitFor(() => expect(navigation.push).toHaveBeenCalledOnce());
  });

  it("shows the permission step when the API refuses for lack of it (409)", async () => {
    const project = await openForm(true);
    api.db.get(project.id)!.has_consent = false; // withdrawn meanwhile, e.g. URL changed in another tab
    await start();
    expect(await screen.findByRole("alert")).toHaveTextContent("Confirm that you own this site");
    expect(await screen.findByRole("region", { name: /Testing permission/ })).toBeInTheDocument();
  });
});

describe("a missing project", () => {
  it("says so", async () => {
    navigation.params = { projectId: crypto.randomUUID() };
    renderWithApi(<NewRun />);
    expect(await screen.findByRole("alert")).toHaveTextContent("This project no longer exists.");
  });
});
