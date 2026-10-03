import { defineConfig, devices } from "@playwright/test";

// Pinned Playwright 1.63: disable page snapshots; the shared test hook sanitizes
// public TestInfo errors before context teardown can write error-context.md.
process.env.PLAYWRIGHT_NO_COPY_PROMPT = "1";

export default defineConfig({
  testDir: "./tests/e2e",
  forbidOnly: !!process.env.CI,
  retries: 0,
  workers: 1,
  reporter: [["./tests/safe-reporter.ts"]],
  use: {
    baseURL: "http://127.0.0.1:3103",
    trace: "off", video: "off", screenshot: "off",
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
    stdout: "ignore", stderr: "ignore",
  },
});
