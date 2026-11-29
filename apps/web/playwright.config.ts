import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests against the REAL local stack (no Docker, no mocks):
 *   API  : cd apps/api && uv run fastapi dev app/main.py --port 8000
 *   Worker: cd apps/api && uv run python -m app.worker
 *   Web  : started automatically below (or reused if already running on :3100)
 * The resume journey calls the real local model, so it is slow (1-4 min).
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 6 * 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1, // one local model → run journeys sequentially
  reporter: [["list"]],
  use: {
    baseURL: "http://localhost:3100",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: "npm run dev",
    url: "http://localhost:3100/login",
    reuseExistingServer: true,
    timeout: 120_000,
  },
});
