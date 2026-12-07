import { expect, test } from "@playwright/test";

import { API, createProject, expectAccessible, main, signUp, startRun } from "./support";

test.describe("accessibility (NFR-16)", () => {
  test("the gate itself fails on a real problem", async ({ page }) => {
    await page.goto("/login");
    await expectAccessible(page, "the sign-in page");
    // Plant two serious problems: a field without a name and an image without a text alternative.
    await page.evaluate(() => {
      const form = document.querySelector("form")!;
      form.insertAdjacentHTML("beforeend", '<input type="text"><img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=">');
    });
    const error = await expectAccessible(page, "a broken page").then(
      () => null,
      (e: Error) => e.message,
    );
    expect(error).toContain("label");
    expect(error).toContain("image-alt");
  });

  test("lists and pages with content", async ({ page }) => {
    await signUp(page);
    const project = await createProject(page);
    await createProject(page, { name: "Second shop", consent: false });
    const run = await startRun(page, project.id, 30);
    const token = (await page.context().cookies(API)).find((c) => c.name === "csrf_token")!.value;
    await page.request.post(`${API}/api/runs/${run.id}/cancel`, { headers: { "X-CSRF-Token": token } });

    await page.goto("/projects");
    await expect(main(page).getByRole("link", { name: "Second shop" })).toBeVisible();
    await expectAccessible(page, "the project list");

    await page.goto(`/projects/${project.id}`);
    await expect(main(page).getByRole("table")).toBeVisible();
    await expectAccessible(page, "a project with run history");

    await page.goto(`/runs/${run.id}`);
    await expect(main(page).getByRole("status").filter({ hasText: "The run was cancelled." })).toBeVisible({ timeout: 60_000 });
    await expectAccessible(page, "a cancelled run");
  });
});
