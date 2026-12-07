import { expect, test } from "@playwright/test";

import { expectAccessible, main, newAccount } from "./support";

test.describe("accounts (US-1, US-2)", () => {
  test("register, sign out, and sign in again", async ({ page }) => {
    const account = newAccount();
    await page.goto("/register");
    await expectAccessible(page, "the registration page");
    const form = page.getByRole("form", { name: "Create an account" });
    await form.getByLabel("Email").fill(account.email);
    await form.getByLabel("Password").fill(account.password);
    await form.getByRole("button", { name: "Create account" }).click();

    await expect(page).toHaveURL("/projects");
    await expect(page.getByRole("banner")).toContainText(account.email);
    await expect(main(page).getByRole("link", { name: "Create your first project" })).toBeVisible();
    await expectAccessible(page, "the empty project list");

    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login/);
    // The session is over: a signed-in page sends the visitor back to sign in.
    await page.goto("/projects");
    await expect(page).toHaveURL(/\/login\?next=%2Fprojects/);
    await expectAccessible(page, "the sign-in page");

    const login = page.getByRole("form", { name: "Sign in" });
    await login.getByLabel("Email").fill(account.email);
    await login.getByLabel("Password").fill(account.password);
    await login.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL("/projects");
  });

  test("a wrong password and a taken address are refused with a clear message", async ({ page }) => {
    const account = newAccount();
    await page.goto("/register");
    let form = page.getByRole("form", { name: "Create an account" });
    await form.getByLabel("Email").fill(account.email);
    await form.getByLabel("Password").fill(account.password);
    await form.getByRole("button", { name: "Create account" }).click();
    await expect(page).toHaveURL("/projects");
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login/);

    const login = page.getByRole("form", { name: "Sign in" });
    await login.getByLabel("Email").fill(account.email);
    await login.getByLabel("Password").fill("not-the-password");
    await login.getByRole("button", { name: "Sign in" }).click();
    await expect(login.getByRole("alert")).toBeVisible();
    await expect(page).toHaveURL(/\/login/);
    await expectAccessible(page, "the sign-in page with an error");

    await page.goto("/register");
    form = page.getByRole("form", { name: "Create an account" });
    await form.getByLabel("Email").fill(account.email);
    await form.getByLabel("Password").fill(account.password);
    await form.getByRole("button", { name: "Create account" }).click();
    await expect(form.getByRole("alert")).toContainText("This email is already registered. Sign in instead.");
  });
});
