import { expect, test } from "@playwright/test";

import { API, DEMO, createProject, expectAccessible, main, signUp, startRun } from "./support";

test.describe("projects (US-3..6)", () => {
  test("create, edit, confirm permission, save and remove a site login, delete", async ({ page }) => {
    await signUp(page);
    await page.goto("/projects/new");
    await expectAccessible(page, "the new-project form");
    const form = page.getByRole("form", { name: "New project" });
    await form.getByLabel("Name").fill("Pebble & Pine");
    await form.getByLabel("Site URL").fill("not a url");
    await form.getByRole("button", { name: "Create project" }).click();
    await expect(form.getByLabel("Site URL")).toHaveAttribute("aria-invalid", "true");
    await expectAccessible(page, "the new-project form with an error");

    await form.getByLabel("Site URL").fill(DEMO);
    await form.getByRole("button", { name: "Create project" }).click();
    await expect(page).toHaveURL(/\/projects\/[0-9a-f-]{36}$/);
    const projectId = page.url().split("/").pop()!;
    const m = main(page);
    await expect(m.getByRole("heading", { level: 1, name: "Pebble & Pine" })).toBeVisible();
    await expect(m.getByRole("region", { name: "Testing permission" })).toContainText("Needed before a run");
    await expectAccessible(page, "a new project's page");

    // US-6: permission first.
    const consent = m.getByRole("region", { name: "Testing permission" });
    await consent.getByRole("checkbox").check();
    await consent.getByRole("button", { name: "Confirm permission" }).click();
    await expect(m.getByRole("region", { name: "Testing permission" })).toContainText(/You confirmed that you may test http:\/\/demo-site:8080 on /);

    // US-5: a saved login shows the username, never the password, in the page or the API.
    const login = m.getByRole("form", { name: "Site login" });
    await login.getByLabel("Username or email on the site").fill("shopper@example.com");
    await login.getByLabel("Password on the site").fill("site-secret-1");
    await login.getByRole("button", { name: "Save login" }).click();
    await expect(m.getByText("shopper@example.com")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("site-secret-1");
    expect(await (await page.request.get(`${API}/api/projects/${projectId}`)).text()).not.toContain("site-secret-1");
    await expectAccessible(page, "a project with a saved login");
    await m.getByRole("button", { name: "Remove login" }).click();
    await expect(m.getByRole("form", { name: "Site login" })).toBeVisible();

    // US-4: edit and delete.
    const details = m.getByRole("form", { name: "Project details" });
    await details.getByLabel("Name").fill("Pebble and Pine");
    await details.getByRole("button", { name: "Save changes" }).click();
    await expect(m.getByRole("heading", { level: 1, name: "Pebble and Pine" })).toBeVisible();

    await m.getByRole("button", { name: "Delete project…" }).click();
    await m.getByRole("button", { name: "Yes, delete it" }).click();
    await expect(page).toHaveURL(/\/projects\?deleted=1$/);
    await expect(main(page).getByText("The project was deleted.")).toBeVisible();
    expect((await page.request.get(`${API}/api/projects/${projectId}`)).status()).toBe(404);
  });

  test("another user's project and run cannot be opened (US-3)", async ({ browser }) => {
    const owner = await (await browser.newContext()).newPage();
    await signUp(owner);
    const project = await createProject(owner);
    const run = await startRun(owner, project.id, 1);
    // Cancel at once: only its id is needed.
    const token = (await owner.context().cookies(API)).find((c) => c.name === "csrf_token")!.value;
    await owner.request.post(`${API}/api/runs/${run.id}/cancel`, { headers: { "X-CSRF-Token": token } });

    const other = await (await browser.newContext()).newPage();
    await signUp(other);
    await other.goto(`/projects/${project.id}`);
    await expect(main(other).getByRole("heading", { name: "Project not found" })).toBeVisible();
    await other.goto(`/runs/${run.id}`);
    await expect(main(other).getByRole("heading", { name: "Run not found" })).toBeVisible();
    await expect(main(other).getByRole("region", { name: /Live view|What the agent did/ })).toHaveCount(0);
    await expectAccessible(other, "a page that is not found");
  });
});
