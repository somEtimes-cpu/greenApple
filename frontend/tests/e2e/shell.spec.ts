import { expect, test } from "@playwright/test";

test("production shell loads with responsive Tailwind styles", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const response = await page.goto("/");
  expect(response?.status()).toBe(200);
  await expect(page).toHaveTitle("Personal Expense Intelligence");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  const main = page.getByRole("main");
  await expect(main).toBeVisible();
  await expect(page.getByRole("heading", {
    name: "Personal Expense Intelligence", level: 1,
  })).toBeVisible();
  await expect(page.getByText("The application is under development.")).toBeVisible();
  // Computed styles prove that PostCSS/Tailwind is wired into the production build.
  await expect(main).toHaveCSS("padding-top", page.viewportSize()!.width < 640 ? "48px" : "80px");
  expect(await page.evaluate(() =>
    document.documentElement.scrollWidth <= window.innerWidth,
  )).toBe(true);
  expect(errors).toEqual([]);
});
