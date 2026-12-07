import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { http, HttpResponse } from "msw";

import { mockApiServer, problem, server, url } from "@/test/msw";
import { navigation } from "@/test/navigation";
import { fakeProjectsApi } from "@/test/projects-api";
import { renderWithApi } from "@/test/render";

import { RunHistory } from "./RunHistory";

vi.mock("next/navigation", () => import("@/test/navigation"));
mockApiServer();

let api: ReturnType<typeof fakeProjectsApi>;

beforeEach(() => {
  navigation.reset();
  api = fakeProjectsApi();
  server.use(...api.handlers);
});

describe("RunHistory (US-26)", () => {
  it("asks for permission first when there is none and no runs", async () => {
    const project = api.add({ name: "Shop", base_url: "https://s.example" });
    renderWithApi(<RunHistory project={project} />);
    expect(await screen.findByText(/Confirm the testing permission below/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "New run" })).toHaveAttribute("href", `/projects/${project.id}/runs/new`);
  });

  it("invites a first run when permission is given", async () => {
    const project = api.add({ name: "Shop", base_url: "https://s.example", has_consent: true });
    renderWithApi(<RunHistory project={project} />);
    expect(await screen.findByText(/Start one to let the agent explore/)).toBeInTheDocument();
  });

  it("lists runs newest first with state, duration, steps and bugs", async () => {
    const project = api.add({ name: "Shop", base_url: "https://s.example", has_consent: true });
    const older = api.addRun(project.id, {
      status: "completed",
      started_at: "2026-12-07T10:00:00Z",
      finished_at: "2026-12-07T10:02:05Z",
      stats: { steps: 30, bugs: 4, llm_calls: 30, llm_fallbacks: 0, invalid_llm_outputs: 0 },
    });
    const newer = api.addRun(project.id);
    renderWithApi(<RunHistory project={project} />);

    const table = await screen.findByRole("table", { name: "Runs of Shop, newest first" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getByText("Queued")).toBeInTheDocument();
    expect(within(rows[0]).getByRole("link")).toHaveAttribute("href", `/runs/${newer.id}`);
    expect(rows[1].textContent).toContain("Completed");
    expect(rows[1].textContent).toContain("2 min 05 s");
    expect(within(rows[1]).getAllByRole("cell").map((c) => c.textContent).slice(3)).toEqual(["30", "4"]);
    expect(within(rows[1]).getByRole("link")).toHaveAttribute("href", `/runs/${older.id}`);
  });

  it("pages through older runs", async () => {
    const project = api.add({ name: "Shop", base_url: "https://s.example", has_consent: true });
    for (let i = 0; i < 12; i++) api.addRun(project.id, { status: "completed" });
    renderWithApi(<RunHistory project={project} />);

    expect(await screen.findByText("1–10 of 12")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Newer" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Older" }));
    expect(await screen.findByText("11–12 of 12")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Older" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Newer" }));
    expect(await screen.findByText("1–10 of 12")).toBeInTheDocument();
  });

  it("offers a retry when the runs cannot be loaded", async () => {
    const project = api.add({ name: "Shop", base_url: "https://s.example", has_consent: true });
    let calls = 0;
    server.use(
      http.get(url("/api/projects/:id/runs"), () => {
        calls += 1;
        return calls === 1
          ? HttpResponse.json(problem(503, "Unavailable"), { status: 503 })
          : HttpResponse.json({ total: 0, limit: 10, offset: 0, items: [] });
      }),
    );
    renderWithApi(<RunHistory project={project} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("temporarily unavailable");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/Start one to let the agent explore/)).toBeInTheDocument();
  });
});
