import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { mockApiServer, problem, server, url } from "@/test/msw";
import { fakeProjectsApi } from "@/test/projects-api";
import { renderWithApi } from "@/test/render";

import { CompareRuns } from "./CompareRuns";
import { DeleteScreenshots } from "./DeleteScreenshots";
import { ReportActions } from "./ReportActions";

mockApiServer();

let api: ReturnType<typeof fakeProjectsApi>;
let projectId: string;

beforeEach(() => {
  api = fakeProjectsApi();
  server.use(...api.handlers);
  projectId = api.add({ name: "Demo shop", base_url: "http://demo-site:8080", has_consent: true }).id;
});

const finished = (fields = {}) =>
  api.addRun(projectId, { status: "completed", finished_at: "2026-12-07T11:00:00Z", ...fields });

describe("comparing runs (US-26)", () => {
  it("compares with the latest earlier finished run, labelling bugs new, fixed and still there", async () => {
    const user = userEvent.setup();
    const oldest = finished();
    api.addRun(projectId, { status: "cancelled", finished_at: "2026-12-07T11:00:00Z" });
    const previous = finished({ stats: { steps: 9, bugs: 2, llm_calls: 9 } });
    api.addRun(projectId, { status: "running" }); // not finished: not offered
    const head = finished();
    api.addRun(projectId, { status: "completed", finished_at: "2026-12-07T12:00:00Z" }); // later: not offered

    api.addBug(oldest.id, { title: "Old crash", fingerprint: "crash" });
    api.addBug(previous.id, { title: "Broken link", fingerprint: "link" });
    api.addBug(previous.id, { title: "Slow page", fingerprint: "slow" });
    api.addBug(head.id, { title: "Broken link", fingerprint: "link" });
    api.addBug(head.id, { title: "Console error", fingerprint: "console" });

    renderWithApi(<CompareRuns run={head} />);
    const group = async (name: RegExp) => within(await screen.findByRole("region", { name }));
    expect((await group(/^New \(1\)/)).getByRole("link", { name: "Console error" })).toBeInTheDocument();
    expect((await group(/^Fixed \(1\)/)).getByRole("link", { name: "Slow page" })).toBeInTheDocument();
    expect((await group(/^Still there \(1\)/)).getByRole("link", { name: "Broken link" })).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: /Review/ })).not.toBeInTheDocument();

    const select = screen.getByLabelText("Compare with");
    expect(within(select).getAllByRole("option")).toHaveLength(3); // previous, cancelled, oldest
    expect(within(select).getAllByRole("option")[0]).toHaveTextContent("Completed · 2 bugs");
    expect(within(select).getAllByRole("option")[1]).toHaveTextContent("Cancelled · 0 bugs");

    await user.selectOptions(select, oldest.id);
    expect(await screen.findByRole("region", { name: /^Fixed \(1\)/ })).toHaveTextContent("Old crash");
    expect(screen.getByRole("region", { name: /^New \(2\)/ })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: /^Still there \(0\)/ })).toBeInTheDocument();
  });

  it("says when there is nothing to compare with", async () => {
    renderWithApi(<CompareRuns run={finished()} />);
    expect(await screen.findByText("There is no earlier finished run of this project to compare with.")).toBeInTheDocument();
  });

  it("shows why a comparison failed and can retry", async () => {
    const user = userEvent.setup();
    finished();
    const head = finished();
    let fail = true;
    server.use(
      http.get(url(`/api/runs/${head.id}/compare`), () =>
        fail
          ? HttpResponse.json(problem(422, "x", { detail: "Only runs of the same project can be compared." }), { status: 422 })
          : undefined,
      ),
    );
    renderWithApi(<CompareRuns run={head} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Only runs of the same project can be compared.");
    fail = false;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("region", { name: /^New \(0\)/ })).toBeInTheDocument();
  });

  it("shows why the earlier runs could not be loaded", async () => {
    server.use(http.get(url(`/api/projects/${projectId}/runs`), () => HttpResponse.error()));
    renderWithApi(<CompareRuns run={finished()} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("The Bug Hunter API cannot be reached.");
  });
});

describe("the report (US-27)", () => {
  it.each([
    ["Download HTML", "html", "Preparing HTML…", "text/html"],
    ["Download PDF", "pdf", "Preparing PDF…", "application/pdf"],
  ])("%s saves the file the API made", async (button, format, busyText, type) => {
    const user = userEvent.setup();
    const run = finished();
    server.use(
      http.get(url(`/api/runs/${run.id}/report`), async () => {
        await delay(50);
        return undefined;
      }),
    );
    const save = vi.fn();
    renderWithApi(<ReportActions runId={run.id} save={save} />);
    await user.click(screen.getByRole("button", { name: button }));
    expect(screen.getByRole("button", { name: busyText })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("button", { name: format === "html" ? "Download PDF" : "Download HTML" })).toBeDisabled();
    expect(await screen.findByText("The report was downloaded.")).toHaveAttribute("role", "status");
    const [blob, name] = save.mock.calls[0];
    expect(name).toBe(`bughunter-report-${run.id}.${format}`);
    expect((blob as Blob).type).toContain(type);
    expect(api.calls).toContainEqual({ method: "GET", path: `/api/runs/${run.id}/report?format=${format}` });
  });

  it("explains a refusal instead of saving an error page", async () => {
    const user = userEvent.setup();
    const run = api.addRun(projectId, { status: "running" });
    const save = vi.fn();
    renderWithApi(<ReportActions runId={run.id} save={save} />);
    await user.click(screen.getByRole("button", { name: "Download PDF" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The report could not be made. This is possible once the run has finished.",
    );
    expect(save).not.toHaveBeenCalled();
  });
});

describe("deleting screenshots (NFR-20)", () => {
  it("asks first, then deletes and says what is kept", async () => {
    const user = userEvent.setup();
    const run = finished();
    const bug = api.addBug(run.id, { screenshot_id: crypto.randomUUID() });
    renderWithApi(<DeleteScreenshots runId={run.id} />);

    await user.click(screen.getByRole("button", { name: "Delete screenshots…" }));
    const question = screen.getByRole("group", { name: /Delete every screenshot of this run\?/ });
    expect(question).toHaveFocus();
    await user.click(within(question).getByRole("button", { name: "Cancel" }));
    expect(api.calls.filter((c) => c.method === "DELETE")).toHaveLength(0);

    await user.click(screen.getByRole("button", { name: "Delete screenshots…" }));
    await user.click(screen.getByRole("button", { name: "Yes, delete them" }));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "The screenshots of this run were deleted. Its bugs and steps are kept.",
    );
    expect(api.calls).toContainEqual({ method: "DELETE", path: `/api/runs/${run.id}/screenshots`, body: undefined });
    expect(api.bugs.get(bug.id)?.screenshot_id).toBeNull();
  });

  it("shows why it could not delete them", async () => {
    const user = userEvent.setup();
    const run = api.addRun(projectId, { status: "running" });
    renderWithApi(<DeleteScreenshots runId={run.id} />);
    await user.click(screen.getByRole("button", { name: "Delete screenshots…" }));
    await user.click(screen.getByRole("button", { name: "Yes, delete them" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This is possible once the run has finished.");
    await waitFor(() => expect(screen.getByRole("button", { name: "Yes, delete them" })).toBeEnabled());
  });
});
