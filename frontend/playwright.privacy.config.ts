import { defineConfig } from "@playwright/test";
import base from "./playwright.config";

// Deliberately failing controls, invoked only by the explicit pytest entry.
// No Next server or provider is required; use the same runner privacy policy.
export default defineConfig({
  ...base,
  testDir: "./tests/privacy",
  testMatch: "failures.spec.ts",
  webServer: undefined,
  timeout: 3_000,
});
