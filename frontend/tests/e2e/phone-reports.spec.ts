import type { BrowserContext, Page } from "@playwright/test";
import { actor, expect, login, mockMe, observeErrors, provider, test } from "./auth-support";
import { glanceGold, reportResources } from "./report-support";
import { categoryId, financialResources } from "./transaction-support";

const phone = (page: Page) => page.viewportSize()!.width < 1024;

async function signIn(page: Page, context: BrowserContext) {
  await page.clock.install({ time: new Date("2026-09-15T12:00:00Z") });
  const auth = await provider(context);
  await mockMe(context, auth);
  const resources = await financialResources(context, auth);
  const reports = await reportResources(context, auth.issuedTokens);
  const glanceReads: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/reports/glance")) glanceReads.push(request.url());
  });
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("heading", { name: "Today", level: 1 })).toBeVisible();
  return { resources, reports, glanceReads };
}

test("phone Reports shows today, this week and this month from the backend", async ({
  page,
  context,
}) => {
  test.skip(!phone(page), "Phone Reports");
  const errors = observeErrors(page);
  const { glanceReads } = await signIn(page, context);
  const tabs = page.locator(".tab-bar > a");
  await expect(tabs).toHaveText(["Add receipt", "History", "Reports", "Account"]);
  await tabs.filter({ hasText: "Reports" }).click();
  await expect(page.getByRole("heading", { name: "Reports", level: 1 })).toBeVisible();
  const spent = page.getByRole("region", { name: "Money spent", exact: true });
  await expect(spent.locator("dt")).toHaveText(["Today", "This week"]);
  await expect(spent.locator("dd")).toHaveText(["$0.0001", "$12.5001"]);
  const month = page.locator(".phone-report-month");
  await expect(month.getByText("September", { exact: true })).toBeVisible();
  await expect(month.locator(".ui-list-row")).toHaveText([
    /Money out\s*\$40\.1235/,
    /Money in\s*\+\$5\.00/,
    /Net\s*-\$35\.1235/,
  ]);
  await expect(month.getByText("$86.00 less than August", { exact: true })).toBeVisible();
  const top = page.getByRole("list", { name: "Top spending categories in September" });
  await expect(top.getByRole("listitem")).toHaveCount(2);
  await expect(top.getByRole("listitem").first()).toContainText("$30.0001");
  await expect(page.getByText("1 more currency in the full report", { exact: true })).toBeVisible();
  // Every total comes from one backend summary, asked for without any dates.
  expect(glanceReads.length).toBeGreaterThan(0);
  expect(glanceReads.every((url) => new URL(url).search === "")).toBe(true);
  // No sideways scroll at the smallest phone width either.
  await page.setViewportSize({ width: 320, height: 800 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

  // A category opens History filtered to it for this month.
  await top.getByRole("link", { name: "Groceries, see September in History" }).click();
  await expect(page).toHaveURL(/\/transactions\?/);
  const filter = new URL(page.url()).searchParams;
  expect([filter.get("category_id"), filter.get("date_from"), filter.get("date_to")]).toEqual([
    categoryId,
    "2026-09-01",
    "2026-09-30",
  ]);
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
  await expect(page.locator(".instrument")).toHaveCount(0);

  // The full report is still there at phone width.
  await page.locator(".tab-bar").getByRole("link", { name: "Reports", exact: true }).click();
  await page.getByRole("link", { name: "See full report", exact: true }).click();
  await expect(page).toHaveURL("/reports?view=cash-flow");
  await expect(
    page.getByRole("region", { name: "Cash flow report", exact: true }).getByRole("status"),
  ).toContainText("Report ready");
  expect(errors.page + errors.csp).toBe(0);
});

test("phone Reports shows a retry when totals fail, and still links the full report", async ({
  page,
  context,
}) => {
  test.skip(!phone(page), "Phone Reports");
  await signIn(page, context);
  let fail = true;
  await context.route(/\/reports\/glance$/, (route) =>
    fail
      ? route.fulfill({
          status: 409,
          json: { error: { code: "report_state_conflict", message: "x", details: {} } },
        })
      : route.fulfill({ json: glanceGold() }),
  );
  await page.locator(".tab-bar").getByRole("link", { name: "Reports", exact: true }).click();
  await expect(page.locator(".phone-reports").getByRole("alert")).toContainText(
    "Some saved transactions need fixing before this report can load.",
  );
  await expect(page.getByRole("link", { name: "See full report", exact: true })).toBeVisible();
  fail = false;
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.getByRole("region", { name: "Money spent", exact: true })).toBeVisible();
});

test("desktop keeps the full Reports page and the History month summary", async ({
  page,
  context,
}) => {
  test.skip(phone(page), "Desktop Reports");
  const { glanceReads } = await signIn(page, context);
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  await expect(page.locator(".instrument")).toBeVisible();
  await page.getByRole("link", { name: "Reports", exact: true }).filter({ visible: true }).click();
  await expect(
    page.getByRole("region", { name: "Cash flow report", exact: true }).getByRole("status"),
  ).toContainText("Report ready");
  await expect(page.getByRole("region", { name: "Money spent", exact: true })).toHaveCount(0);
  expect(glanceReads).toEqual([]);
});

test("phone navigation folds Add payment into Add receipt and opens Account", async ({
  page,
  context,
}) => {
  test.skip(!phone(page), "Phone navigation");
  await signIn(page, context);
  const top = page.locator(".top-bar");
  await expect(top.getByRole("link", { name: "Add payment", exact: true })).toBeHidden();
  await expect(page.getByRole("button", { name: /^Account(, |$)/ })).toBeHidden();
  await page.getByRole("link", { name: "Add receipt", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Receipts", level: 1 })).toBeVisible();
  await page.getByRole("link", { name: "Type it in instead", exact: true }).click();
  await expect(page.getByRole("form", { name: "Manual transaction" })).toBeVisible();
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  const tab = page.locator(".tab-bar").getByRole("link", { name: "Account", exact: true });
  await tab.click();
  await expect(page.getByRole("heading", { name: "Account", level: 1 })).toBeVisible();
  await expect(page.locator(".account-view").getByText(actor.email, { exact: true })).toBeVisible();
  await expect(tab).toHaveAttribute("aria-current", "page");
  for (const name of ["Choose ledger", "Targets", "Claims", "Learned"])
    await expect(page.getByRole("link", { name, exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
});
