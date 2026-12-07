import { readFile } from "node:fs/promises";

import { expect, test, type Page } from "@playwright/test";

import { API, RUN_TIMEOUT, STEPS, createProject, expectAccessible, main, signUp, startRun, waitForRunEnd } from "./support";

type Bug = { id: string; title: string; fingerprint: string; screenshot_id: string | null };
const bugsOf = async (page: Page, runId: string): Promise<Bug[]> =>
  (await (await page.request.get(`${API}/api/runs/${runId}/bugs`)).json()).items;

test.describe("runs and their results (US-7..9, US-23..27)", () => {
  test("start a run, watch it, review its bugs, export reports, compare, delete screenshots", async ({ page }) => {
    test.setTimeout(2 * RUN_TIMEOUT + 120_000); // two runs; a local model takes minutes
    await signUp(page);
    const project = await createProject(page, { consent: false });

    // US-7: the form's defaults; US-6: no run without permission.
    await page.goto(`/projects/${project.id}/runs/new`);
    const form = page.getByRole("form", { name: "Run settings" });
    await expect(form.getByLabel("Max steps")).toHaveValue("30");
    await expect(form.getByLabel("Time limit (minutes)")).toHaveValue("5");
    for (const box of await form.getByRole("group", { name: "Look for" }).getByRole("checkbox").all()) await expect(box).toBeChecked();
    await expectAccessible(page, "the run form");
    await form.getByRole("radio", { name: /^Ollama/ }).check();
    await form.getByLabel("Max steps").fill(String(STEPS));
    await form.getByRole("button", { name: "Start run" }).click();
    await expect(form.getByRole("alert")).toContainText("Confirm that you may test this site first");
    const consent = main(page).getByRole("region", { name: "Testing permission" });
    await consent.getByRole("checkbox").check();
    await consent.getByRole("button", { name: "Confirm permission" }).click();
    await expect(consent).toHaveCount(0);

    // US-8 and US-23: the run page follows the run live.
    await form.getByRole("button", { name: "Start run" }).click();
    await expect(page).toHaveURL(/\/runs\/[0-9a-f-]{36}$/);
    const first = page.url().split("/").pop()!;
    const m = main(page);
    await expect(m.getByRole("heading", { name: "Live view" })).toBeVisible();
    await expect(m.getByText("Step 1", { exact: true })).toBeVisible({ timeout: RUN_TIMEOUT });
    await expect(m.getByRole("region", { name: "Live view" }).getByRole("img")).toBeVisible();
    await expectAccessible(page, "a run page during the run");
    await expect(m.getByRole("heading", { name: "What the agent did" })).toBeVisible({ timeout: RUN_TIMEOUT });

    // US-24: results match what the API stored.
    const results = m.getByRole("region", { name: "Results" });
    await expect(results).toBeVisible();
    const bugs = await bugsOf(page, first);
    expect(bugs.length, "the demo shop's start page has bugs every run finds").toBeGreaterThan(0);
    const links = results.getByRole("list", { name: "Bugs" }).getByRole("link");
    await expect(links).toHaveCount(bugs.length);
    await expect(links).toHaveText(bugs.map((b) => b.title));
    await expectAccessible(page, "a finished run's page");

    // US-25: a review is saved and counts in the precision.
    await results.getByRole("combobox", { name: `Review of “${bugs[0].title}”` }).selectOption("confirmed");
    await expect(results.getByText("Precision 100%")).toBeVisible();
    await expect.poll(async () => (await bugsOf(page, first))[0]).toMatchObject({ id: bugs[0].id });
    const saved = await (await page.request.get(`${API}/api/bugs/${bugs[0].id}`)).json();
    expect(saved.triage).toBe("confirmed");

    // The bug page.
    await links.first().click();
    await expect(page).toHaveURL(`/bugs/${bugs[0].id}`);
    await expect(main(page).getByRole("heading", { level: 1, name: bugs[0].title })).toBeVisible();
    await expect(main(page).getByRole("region", { name: "Steps to reproduce" }).getByRole("listitem").first()).toContainText("Open ");
    await expectAccessible(page, "a bug page");
    await main(page).getByRole("link", { name: "← Run" }).click();
    await expect(page).toHaveURL(`/runs/${first}`);

    // US-27: both reports download, with every bug in them.
    const report = main(page).getByRole("region", { name: "Report" });
    const [html] = await Promise.all([page.waitForEvent("download"), report.getByRole("button", { name: "Download HTML" }).click()]);
    expect(html.suggestedFilename()).toBe(`bughunter-report-${first}.html`);
    const text = await readFile((await html.path())!, "utf8");
    for (const b of bugs) expect(text).toContain(b.title.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#x27;"));
    const [pdf] = await Promise.all([page.waitForEvent("download"), report.getByRole("button", { name: "Download PDF" }).click()]);
    expect(pdf.suggestedFilename()).toBe(`bughunter-report-${first}.pdf`);
    expect((await readFile((await pdf.path())!)).subarray(0, 5).toString()).toBe("%PDF-");

    // US-26: a second run is compared with the first.
    const second = (await startRun(page, project.id)).id;
    await waitForRunEnd(page, second);
    await page.goto(`/runs/${second}`);
    const later = await bugsOf(page, second);
    const before = new Set(bugs.map((b) => b.fingerprint));
    const after = new Set(later.map((b) => b.fingerprint));
    const compare = main(page).getByRole("region", { name: "Compare with an earlier run" });
    await expect(compare.getByRole("heading", { name: `New (${later.filter((b) => !before.has(b.fingerprint)).length})` })).toBeVisible();
    await expect(compare.getByRole("heading", { name: `Fixed (${bugs.filter((b) => !after.has(b.fingerprint)).length})` })).toBeVisible();
    await expect(compare.getByRole("heading", { name: `Still there (${later.filter((b) => before.has(b.fingerprint)).length})` })).toBeVisible();

    // NFR-20: screenshots go; bugs stay.
    const shots = main(page).getByRole("region", { name: "Screenshots" });
    await shots.getByRole("button", { name: "Delete screenshots…" }).click();
    await shots.getByRole("button", { name: "Yes, delete them" }).click();
    await expect(shots.getByRole("status")).toContainText("were deleted");
    const kept = await bugsOf(page, second);
    expect(kept).toHaveLength(later.length);
    expect(kept.every((b) => b.screenshot_id === null)).toBe(true);
  });

  test("cancel a run (US-9)", async ({ page }) => {
    await signUp(page);
    const project = await createProject(page);
    const run = await startRun(page, project.id, 30);
    await page.goto(`/runs/${run.id}`);
    const m = main(page);
    await m.getByRole("button", { name: "Cancel run" }).click();
    await expect(m.getByRole("status").filter({ hasText: "The run was cancelled." })).toBeVisible({ timeout: 60_000 });
    await expect(m.getByRole("button", { name: "Cancel run" })).toHaveCount(0);
    await waitForRunEnd(page, run.id);
    expect((await (await page.request.get(`${API}/api/runs/${run.id}`)).json()).status).toBe("cancelled");
  });
});
