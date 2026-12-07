import { expect, test } from "@playwright/test";

import { DEMO, expectVisibleFocus, main, newAccount, tabTo } from "./support";

/** NFR-16: everything on the main path works with the keyboard alone, and focus can be seen. */
test("register, create a project, confirm permission, start and cancel a run: keyboard only", async ({ page }) => {
  const account = newAccount();
  const keys = page.keyboard;
  await page.goto("/register");

  const form = page.getByRole("form", { name: "Create an account" });
  await tabTo(page, form.getByLabel("Email"));
  await expectVisibleFocus(form.getByLabel("Email"));
  await keys.type(account.email);
  await tabTo(page, form.getByLabel("Password"));
  await keys.type(account.password);
  await keys.press("Enter");
  await expect(page).toHaveURL("/projects");

  // The skip link is among the first Tab stops (after a client-side page change the browser's
  // starting point can still be in the previous page, which Next keeps hidden), and it moves
  // focus to the content.
  const skip = page.getByRole("link", { name: "Skip to content" });
  await tabTo(page, skip, 3);
  await expect(skip).toBeVisible();
  await keys.press("Enter");
  await expect(page.locator("main#main:visible")).toBeFocused();

  const create = main(page).getByRole("link", { name: "Create your first project" });
  await tabTo(page, create);
  await expectVisibleFocus(create);
  await keys.press("Enter");
  await expect(page).toHaveURL("/projects/new");

  const project = page.getByRole("form", { name: "New project" });
  await tabTo(page, project.getByLabel("Name"));
  await keys.type("Keyboard shop");
  await tabTo(page, project.getByLabel("Site URL"));
  await keys.type(DEMO);
  await keys.press("Enter");
  await expect(page).toHaveURL(/\/projects\/[0-9a-f-]{36}$/);

  const consent = main(page).getByRole("region", { name: "Testing permission" });
  await tabTo(page, consent.getByRole("checkbox"));
  await expectVisibleFocus(consent.getByRole("checkbox"));
  await keys.press("Space");
  await expect(consent.getByRole("checkbox")).toBeChecked();
  const confirm = consent.getByRole("button", { name: "Confirm permission" });
  await tabTo(page, confirm);
  await expectVisibleFocus(confirm);
  await keys.press("Enter");
  await expect(consent).toContainText("You confirmed");

  await tabTo(page, main(page).getByRole("link", { name: "New run" }));
  await keys.press("Enter");
  const settings = page.getByRole("form", { name: "Run settings" });
  await expect(settings).toBeVisible();
  // Radio buttons: Tab reaches the chosen one, the arrow keys change it.
  const radios = settings.getByRole("radio");
  await tabTo(page, settings.getByRole("radio", { checked: true }));
  const ollama = settings.getByRole("radio", { name: /^Ollama/ });
  for (let i = 0; i < 3 && !(await ollama.isChecked()); i++) await keys.press("ArrowDown");
  await expect(ollama).toBeChecked();
  expect(await radios.count()).toBeGreaterThan(1);
  await tabTo(page, settings.getByLabel("Max steps"));
  await keys.press("ControlOrMeta+a");
  await keys.type("30");
  await tabTo(page, settings.getByRole("button", { name: "Start run" }));
  await keys.press("Enter");
  await expect(page).toHaveURL(/\/runs\/[0-9a-f-]{36}$/);

  const cancel = main(page).getByRole("button", { name: "Cancel run" });
  await tabTo(page, cancel);
  await expectVisibleFocus(cancel);
  await keys.press("Enter");
  await expect(main(page).getByRole("status").filter({ hasText: "The run was cancelled." })).toBeVisible({ timeout: 60_000 });
});
