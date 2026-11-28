import { defineConfig, devices } from "@playwright/test";

// This flag disables page snapshots, not error-context creation. The public
// preserveOutput policy removes all per-test artifacts after worker teardown,
// including asynchronous failures that arrive after the shared diagnostic hook.
process.env.PLAYWRIGHT_NO_COPY_PROMPT = "1";

export default defineConfig({
  testDir: "./tests/e2e",
  forbidOnly: !!process.env.CI,
  retries: 0,
  // CI runners have spare cores; one worker alone overruns the job timeout there.
  workers: process.env.CI ? 2 : 1,
  preserveOutput: "never",
  reporter: [["./tests/safe-reporter.ts"]],
  use: {
    baseURL: "http://127.0.0.1:3103",
    trace: "off",
    video: "off",
    screenshot: "off",
  },
  projects: [
    { name: "desktop-chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile-chromium", use: { ...devices["Pixel 7"] } },
  ],
  webServer: {
    command: "node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 3103",
    gracefulShutdown: { signal: "SIGTERM", timeout: 5_000 },
    url: "http://127.0.0.1:3103",
    reuseExistingServer: false,
    timeout: 60_000,
    stdout: "ignore",
    stderr: "ignore",
  },
});
