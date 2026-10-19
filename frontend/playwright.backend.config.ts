import { defineConfig } from "@playwright/test";
import base from "./playwright.config";

// Same production server, viewports and credential-safe runner policy. Only
// pytest owns the backend, PostgreSQL rows and private signed-token fixture.
export default defineConfig({
  ...base,
  testDir: "./tests/backend",
  testMatch: "auth-backend.spec.ts",
});
