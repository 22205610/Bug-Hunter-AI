import AxeBuilder from "@axe-core/playwright";
import { expect, type APIRequestContext, type BrowserContext, type Locator, type Page } from "@playwright/test";

export const API = process.env.E2E_API_URL ?? "http://localhost:8000";
/** The demo shop as the worker reaches it inside the compose network. */
export const DEMO = process.env.E2E_TARGET_URL ?? "http://demo-site:8080";
/** Steps per run: enough to record steps and bugs, short enough for a local model. */
export const STEPS = Number(process.env.E2E_MAX_STEPS ?? 3);
/** How long a run may take to finish (a local model is slow). */
export const RUN_TIMEOUT = Number(process.env.E2E_RUN_TIMEOUT_MS ?? 240_000);

let counter = 0;
/** A fresh, throwaway account; the address marks it as test data (e2e-…@example.com). */
export function newAccount() {
  const id = `${Date.now().toString(36)}${(counter++).toString(36)}${Math.random().toString(36).slice(2, 6)}`;
  return { email: `e2e-${id}@example.com`, password: `pw-${crypto.randomUUID()}` };
}

/** The visible page content (Next keeps the previous page hidden in the DOM). */
export const main = (page: Page) => page.locator("main:visible");

async function csrf(context: BrowserContext): Promise<Record<string, string>> {
  const token = (await context.cookies(API)).find((c) => c.name === "csrf_token")?.value;
  if (!token) throw new Error("no csrf_token cookie: not signed in");
  return { "X-CSRF-Token": token };
}

async function ok(response: Awaited<ReturnType<APIRequestContext["post"]>>) {
  if (!response.ok()) throw new Error(`${response.url()} answered ${response.status()}: ${await response.text()}`);
  return response;
}

/** Set-up through the API (the UI for these is tested on its own): signs the page's browser in. */
export async function signUp(page: Page) {
  const account = newAccount();
  await ok(await page.request.post(`${API}/api/auth/register`, { data: account }));
  return account;
}

export async function createProject(page: Page, { name = "Demo shop", consent = true } = {}) {
  const headers = await csrf(page.context());
  const response = await ok(await page.request.post(`${API}/api/projects`, { data: { name, base_url: DEMO }, headers }));
  const project = (await response.json()) as { id: string; name: string };
  if (consent) await ok(await page.request.post(`${API}/api/projects/${project.id}/consent`, { data: { confirmed: true }, headers }));
  return project;
}

export async function startRun(page: Page, projectId: string, maxSteps = STEPS) {
  const headers = await csrf(page.context());
  const config = { max_steps: maxSteps, max_duration_s: 300, llm_provider: "ollama" };
  const run = await (await ok(await page.request.post(`${API}/api/projects/${projectId}/runs`, { data: config, headers }))).json();
  return run as { id: string };
}

export async function waitForRunEnd(page: Page, runId: string) {
  await expect
    .poll(async () => (await (await page.request.get(`${API}/api/runs/${runId}`)).json()).status, { timeout: RUN_TIMEOUT, intervals: [1000] })
    .toMatch(/^(completed|failed|cancelled|timed_out)$/);
}

/**
 * NFR-16: axe-core finds no serious or critical WCAG 2.1 A/AA problem on the page as it is now.
 * Lesser findings are attached to the report.
 */
export async function expectAccessible(page: Page, what: string) {
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .exclude("[hidden]")
    .analyze();
  const blocking = result.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  const describe = (v: (typeof result.violations)[number]) =>
    `${v.id} (${v.impact}): ${v.help} — ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`;
  if (process.env.E2E_A11Y_LOG) for (const v of result.violations) console.log(`[a11y] ${what}: ${describe(v)}`);
  expect(blocking.map(describe), `accessibility problems on ${what}`).toEqual([]);
  return result.violations.map(describe);
}

/** Presses Tab until `target` has focus: proves it can be reached with the keyboard. */
export async function tabTo(page: Page, target: Locator, max = 60) {
  for (let i = 0; i < max; i++) {
    await page.keyboard.press("Tab");
    if (await target.evaluate((el) => el === document.activeElement)) return;
  }
  throw new Error(`could not reach ${target} with Tab in ${max} presses`);
}

/** The focused element shows where it is (WCAG 2.4.7): an outline or a box shadow. */
export async function expectVisibleFocus(target: Locator) {
  const style = await target.evaluate((el) => {
    const s = getComputedStyle(el);
    return { outline: s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0, shadow: s.boxShadow !== "none" };
  });
  expect(style.outline || style.shadow, "a visible focus indicator").toBe(true);
}
