import { PASSWORD, expect, test } from "../e2e/auth-support";

test("synchronous failure stays private", async ({ page }) => {
  await page.setContent(`<input type="password" value="${PASSWORD}">`);
  throw new Error(PASSWORD);
});

test("route callback failure stays private", async ({ page }) => {
  await page.setContent(`<input type="password" value="${PASSWORD}">`);
  await page.route("https://privacy.example.invalid/**", () => {
    throw new Error(PASSWORD);
  });
  await page.goto("https://privacy.example.invalid/").catch(() => undefined);
  expect(false).toBe(true);
});

test.afterEach(async ({}, info) => {
  if (info.title === "teardown failure stays private") throw new Error(PASSWORD);
});

test("teardown failure stays private", async ({ page }) => {
  await page.setContent(`<input type="password" value="${PASSWORD}">`);
});
