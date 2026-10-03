import { expect, observeErrors, test } from "./auth-support";

test("production shell loads with responsive Tailwind styles", async ({ page }) => {
  const errors = observeErrors(page);
  const response = await page.goto("/login");
  expect(response?.status()).toBe(200);
  await expect(page).toHaveTitle("Personal Expense Intelligence");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  const main = page.getByRole("main");
  await expect(main).toBeVisible();
  await expect(page.getByRole("heading", {
    name: "Personal Expense Intelligence", level: 1,
  })).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeVisible();
  // Computed styles prove that PostCSS/Tailwind is wired into the production build.
  await expect(main).toHaveCSS("padding-top", page.viewportSize()!.width < 640 ? "48px" : "80px");
  expect(await page.evaluate(() =>
    document.documentElement.scrollWidth <= window.innerWidth,
  )).toBe(true);
  await page.getByLabel("Email").focus();
  expect(await page.getByLabel("Email").evaluate((element) => getComputedStyle(element).outlineStyle === "solid")).toBe(true);
  expect(await page.getByRole("button", { name: "Sign in", exact: true }).evaluate((element) => element.getBoundingClientRect().height >= 44)).toBe(true);
  const policy = response!.headers()["content-security-policy"];
  expect(policy.includes("'nonce-") && !policy.includes("unsafe-inline") && !policy.includes("unsafe-eval")).toBe(true);
  const html = await response!.text();
  expect(html.includes("Connecting securely") && !html.includes("synthetic@example.invalid")).toBe(true);
  const second = await page.request.get("/login");
  expect(second.headers()["content-security-policy"] !== policy).toBe(true);
  expect(errors.page + errors.csp).toBe(0); expect(errors.sensitive).toBe(false);
});
