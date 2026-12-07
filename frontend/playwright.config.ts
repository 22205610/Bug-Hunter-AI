/**
 * End-to-end tests of the dashboard against the running Docker Compose stack (NFR-16, the US-1..27
 * acceptance criteria). Start the stack first (`docker compose up -d --wait`), then
 * `npm run e2e`. Runs always use the Ollama provider: in CI a stand-in answers
 * (scripts/fake_ollama.py); locally your own Ollama does. Nothing is sent to a hosted model.
 */
import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  // Tests share one stack and its single worker: one at a time keeps runs from queueing.
  workers: 1,
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: 0,
  timeout: 300_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
