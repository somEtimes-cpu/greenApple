import {
  actor,
  expect,
  login,
  mockMe,
  observeErrors,
  provider,
  signOutFromAccount,
  test,
} from "./auth-support";
import { financialResources } from "./transaction-support";

test("production shell loads with responsive Tailwind styles", async ({ page }) => {
  const errors = observeErrors(page);
  const response = await page.goto("/login");
  expect(response?.status()).toBe(200);
  await expect(page).toHaveTitle("Personal Expense Intelligence");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  const main = page.getByRole("main");
  await expect(main).toBeVisible();
  await expect(
    page.getByRole("heading", {
      name: "Personal Expense Intelligence",
      level: 1,
    }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeVisible();
  // Computed styles prove that the production stylesheet is loaded.
  await expect(main).toHaveCSS("padding-top", "24px");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  await page.getByLabel("Email").focus();
  expect(
    await page
      .getByLabel("Email")
      .evaluate((element) => getComputedStyle(element).outlineStyle === "solid"),
  ).toBe(true);
  expect(
    await page
      .getByRole("button", { name: "Sign in", exact: true })
      .evaluate((element) => element.getBoundingClientRect().height >= 44),
  ).toBe(true);
  const policy = response!.headers()["content-security-policy"];
  expect(
    policy.includes("'nonce-") &&
      !policy.includes("unsafe-inline") &&
      !policy.includes("unsafe-eval"),
  ).toBe(true);
  const html = await response!.text();
  expect(html.includes("Connecting securely") && !html.includes("synthetic@example.invalid")).toBe(
    true,
  );
  const second = await page.request.get("/login");
  expect(second.headers()["content-security-policy"] !== policy).toBe(true);
  expect(errors.page + errors.csp).toBe(0);
  expect(errors.sensitive).toBe(false);
});

test("responsive shell exposes navigation and account actions in both themes", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  await page.goto("/login");
  await login(page);
  await page.getByRole("button", { name: `Open ledger: ${actor.ledgerName}`, exact: true }).click();
  const navigation = page.getByRole("navigation", { name: "Transactions", exact: true });
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
  await expect(page.getByText(actor.displayName, { exact: true })).toHaveCount(0);
  await expect(
    page.getByRole("heading", { name: "Personal Expense Intelligence", exact: true }),
  ).toHaveCount(0);
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    await expect(page.locator("body")).toHaveCSS(
      "background-color",
      colorScheme === "light" ? "rgb(247, 245, 240)" : "rgb(20, 20, 19)",
    );
    for (const width of [320, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await expect(navigation.getByRole("link", { name: "History", exact: true })).toBeVisible();
      await expect(
        navigation.getByRole("link", { name: "New transaction", exact: true }),
      ).toBeVisible();
      await expect(page.locator(width < 1024 ? ".tab-bar" : ".side-nav")).toBeVisible();
      const skip = page.getByRole("link", { name: "Skip to content", exact: true });
      await expect(skip).toHaveCSS("clip-path", "inset(50%)");
      await skip.focus();
      await expect(skip).toHaveCSS("clip-path", "none");
      await expect(skip).toHaveCSS("top", "8px");
      await navigation.getByRole("link", { name: "History", exact: true }).focus();
      await expect(skip).toHaveCSS("clip-path", "inset(50%)");
      if (width < 1024) {
        const plus = page.locator(".tab-add svg");
        await expect(plus).toBeVisible();
        expect(
          await plus.evaluate(
            (element) =>
              getComputedStyle(element).color !==
              getComputedStyle(element.parentElement!).backgroundColor,
          ),
        ).toBe(true);
        const title = page.locator(".top-bar-title > span:first-child");
        await expect(title).toHaveCSS("white-space", "nowrap");
        await expect(title).toHaveCSS("text-overflow", "ellipsis");
        await expect(page.getByRole("button", { name: "Refresh", exact: true })).toHaveText("");
        const slots = await page
          .locator(".tab-bar > a")
          .evaluateAll((elements) =>
            elements.map(
              (element) =>
                element.getBoundingClientRect().x + element.getBoundingClientRect().width / 2,
            ),
          );
        const gaps = slots.slice(1).map((center, index) => center - slots[index]);
        expect(Math.max(...gaps) - Math.min(...gaps)).toBeLessThan(1);
      } else {
        await expect(page.locator(".side-nav")).toHaveCSS("position", "sticky");
        expect(
          await page
            .locator(".side-nav")
            .evaluate((element) => element.getBoundingClientRect().height),
        ).toBe(900);
      }
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true);
    }
  }
  await page.locator("html").evaluate((element) => element.setAttribute("data-theme", "light"));
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(247, 245, 240)");
  await page.locator("html").evaluate((element) => element.setAttribute("data-theme", "dark"));
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(20, 20, 19)");
  await page.getByRole("button", { name: "Account", exact: true }).click();
  await expect(
    page.locator(".account-menu").getByRole("link", { name: "Choose ledger", exact: true }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Account", exact: true })).toBeFocused();
  await signOutFromAccount(page);
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
});
