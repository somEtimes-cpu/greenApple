import { defineConfig } from "@playwright/test";
import base from "./playwright.config";

export default defineConfig({
  ...base,
  testDir: "./tests/backend",
  testMatch: "transactions-backend.spec.ts",
});
