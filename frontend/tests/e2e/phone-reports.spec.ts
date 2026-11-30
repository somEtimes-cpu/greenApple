import type { BrowserContext, Page } from "@playwright/test";
import { actor, expect, login, mockMe, observeErrors, provider, test } from "./auth-support";
import { glanceGold, reportResources } from "./report-support";
import { categoryId, fallbackId, financialResources } from "./transaction-support";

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

test("phone Reports switches one summary between today, this week and this month", async ({
  page,
  context,
}) => {
  test.skip(!phone(page), "Phone Reports");
  const errors = observeErrors(page);
  const { glanceReads } = await signIn(page, context);
  const tabs = page.locator(".tab-bar > a");
  await expect(tabs).toHaveText(["Add receipt", "History", "Reports", "Account"]);
  const reportsTab = page.locator(".tab-bar").getByRole("link", { name: "Reports", exact: true });
  await reportsTab.click();
  await expect(page.getByRole("heading", { name: "Reports", level: 1 })).toBeVisible();
  const period = page.getByRole("group", { name: "Period", exact: true });
  await expect(period.getByRole("radio")).toHaveCount(3);
  // Month is the default, with money in, net and the comparison with last month.
  await expect(period.getByRole("radio", { name: "Month", exact: true })).toBeChecked();
  const month = page.getByRole("region", { name: "September", exact: true });
  await expect(month.locator(".phone-report-figure")).toHaveText("$40.1235");
  await expect(month.locator(".ui-list-row")).toHaveText([
    /Money in\s*\+\$5\.00/,
    /Net\s*-\$35\.1235/,
  ]);
  await expect(month.getByText("$86.00 less than August", { exact: true })).toBeVisible();
  const top = page.getByRole("list", { name: "Top spending categories in September" });
  await expect(top.getByRole("listitem")).toHaveCount(2);
  await expect(top.getByRole("listitem").first()).toContainText("$30.0001");
  await expect(page.getByText("1 more currency in the full report", { exact: true })).toBeVisible();

  const reads = glanceReads.length;
  // Week and Today swap the one card and the category list; only the month compares.
  await period.getByRole("radio", { name: "Week", exact: true }).check();
  const week = page.getByRole("region", { name: "This week", exact: true });
  await expect(week.locator(".phone-report-figure")).toHaveText("$12.5001");
  await expect(week.locator(".ui-list-row")).toHaveCount(0);
  await expect(page.getByText(/than August/)).toHaveCount(0);
  const weekTop = page.getByRole("list", { name: "Top spending categories this week" });
  await expect(weekTop.getByRole("listitem")).toHaveCount(1);
  await period.getByRole("radio", { name: "Today", exact: true }).check();
  const today = page.getByRole("region", { name: "Today", exact: true });
  await expect(today.locator(".phone-report-figure")).toHaveText("$0.00");
  await expect(page.getByText("No spending today yet.", { exact: true })).toBeVisible();
  // Every total and date comes from one backend summary, asked for without any dates;
  // switching periods asks for nothing more.
  expect(glanceReads.length).toBe(reads);
  expect(glanceReads.every((url) => new URL(url).search === "")).toBe(true);
  // No sideways scroll at the smallest phone width either.
  await page.setViewportSize({ width: 320, height: 800 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

  // A category opens History filtered to it for the chosen period.
  const filter = () => {
    const query = new URL(page.url()).searchParams;
    return [query.get("category_id"), query.get("date_from"), query.get("date_to")];
  };
  await period.getByRole("radio", { name: "Month", exact: true }).check();
  await top.getByRole("link", { name: "Groceries, see September in History" }).click();
  await expect(page).toHaveURL(/\/transactions\?/);
  expect(filter()).toEqual([categoryId, "2026-09-01", "2026-09-30"]);
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
  await expect(page.locator(".instrument")).toHaveCount(0);
  await reportsTab.click();
  await period.getByRole("radio", { name: "Week", exact: true }).check();
  await weekTop.getByRole("link", { name: "Unclassified, see this week in History" }).click();
  await expect(page).toHaveURL(/\/transactions\?/);
  expect(filter()).toEqual([fallbackId, "2026-09-14", "2026-09-20"]);

  // The full report is still there at phone width.
  await reportsTab.click();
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
  await expect(page.getByRole("region", { name: "September", exact: true })).toBeVisible();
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
  await expect(page.getByRole("group", { name: "Period", exact: true })).toHaveCount(0);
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
