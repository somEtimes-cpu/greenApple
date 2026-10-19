import { defineConfig } from "@playwright/test";
import base from "./playwright.config";

export default defineConfig({
  ...base,
  testDir: "./tests/privacy",
  testMatch: "transaction-failures.spec.ts",
  webServer: undefined,
  timeout: 3_000,
});
