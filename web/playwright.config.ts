import { defineConfig, devices } from "@playwright/test";

const port = process.env.PLAYWRIGHT_PORT ?? "4175";
// The browser is pinned to a non-UTC zone on purpose: this app derives "today"
// on the client, and a UTC-only suite would never catch a day-boundary bug.
// The seeded server has to agree. It computes its seed dates from its own
// clock, so a UTC runner between 16:00 and 24:00 seeds yesterday as far as the
// browser is concerned, and every analysis-backed page renders empty. That is
// eight hours out of every day, which reads as flakiness rather than a clock
// mismatch.
const timezoneId = "Asia/Taipei";
const runReleaseBrowserMatrix = process.env.PLAYWRIGHT_ALL_BROWSERS === "1";

const browserProjects = [
  {
    name: "chromium",
    use: { ...devices["Desktop Chrome"], deviceScaleFactor: 1 },
  },
  {
    name: "firefox",
    use: { ...devices["Desktop Firefox"], deviceScaleFactor: 1 },
  },
  {
    name: "webkit",
    use: { ...devices["Desktop Safari"], deviceScaleFactor: 1 },
  },
];

export default defineConfig({
  testDir: "./e2e",
  // The disposable API is intentionally stateful. Every test resets the
  // canonical seed, so keep one worker to prevent cross-test DB races.
  fullyParallel: false,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 2 : 0,
  reporter: process.env.CI ? "line" : "list",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    locale: "zh-TW",
    timezoneId,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  // Pull requests and local runs intentionally stay fast. Nightly/release jobs
  // opt into the complete engine matrix with PLAYWRIGHT_ALL_BROWSERS=1.
  projects: runReleaseBrowserMatrix ? browserProjects : [browserProjects[0]],
  webServer: {
    command: `npm run build && ../.venv/bin/python ../scripts/e2e_server.py --host 127.0.0.1 --port ${port} --web-root ./dist`,
    url: `http://127.0.0.1:${port}`,
    env: { TZ: timezoneId },
    reuseExistingServer: process.env.PLAYWRIGHT_REUSE_SERVER === "1",
    timeout: 120_000,
  },
});
