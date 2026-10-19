import { expect, test } from "../e2e/auth-support";

const privateValues = [
  "financial-private-note-sentinel",
  "financial-private-profile-sentinel",
  "financial-private-card-sentinel",
  "financial-private-token-sentinel",
  "financial-private-cursor-sentinel",
  "https://financial-private.example.invalid/path",
  "postgresql://financial-private-database.invalid/pei_test",
  "8374625190.1234",
];
const suppressed = process.env.PEI_FINANCIAL_PRIVACY_MODE === "suppressed";
test.beforeEach(async ({ page }) => {
  await page.setContent(
    `<main><label>Private entry<input value='${privateValues.join(" ")}'></label><a href='${privateValues[5]}'>Private link</a></main>`,
  );
});
test("financial validation failure", async ({ page }) => {
  if (!suppressed)
    await expect(page.getByLabel("Private entry")).toHaveValue("invalid", { timeout: 100 });
});
test("financial route callback failure", async ({ page }) => {
  if (suppressed) return;
  await page.route("https://financial-private.example.invalid/**", () => {
    throw new Error(privateValues.join(" "));
  });
  await page.goto(privateValues[5]).catch(() => undefined);
  expect(false).toBe(true);
});
test("financial asynchronous failure", async ({ page }) => {
  if (!suppressed)
    await page.evaluate(async (value) => {
      await Promise.resolve();
      throw new Error(value);
    }, privateValues.join(" "));
});
test.afterEach(async ({}, info) => {
  if (!suppressed && info.title === "financial late teardown failure")
    throw new Error(privateValues.join(" "));
});
test("financial late teardown failure", async () => {});
