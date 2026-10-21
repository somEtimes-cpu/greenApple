import type { BrowserContext, Page } from "@playwright/test";
import { actor, expect, gate, observeErrors, test } from "./auth-support";
import {
  enterPurchase,
  financialValuesAbsentFromPersistence,
  startCapture,
} from "./transaction-support";
import { reportGold, reportResources, reportZero } from "./report-support";

async function startReport(page: Page, context: BrowserContext) {
  await page.clock.install({ time: new Date("2026-09-15T12:00:00Z") });
  const financial = await startCapture(page, context);
  const reports = await reportResources(context, financial.auth.issuedTokens);
  const errors = observeErrors(page, () => ["0.8001", "report-private-server-sentinel"]);
  await page
    .locator(".transaction-breadcrumb")
    .getByRole("link", { name: "History", exact: true })
    .click();
  await expect(page.locator(".instrument")).toBeVisible();
  await page.getByRole("link", { name: "Reports", exact: true }).click();
  const view = page.getByRole("region", { name: "Cash flow report", exact: true });
  await expect(view.getByRole("status")).toContainText("Report ready");
  return {
    ...financial,
    reports,
    errors,
    view,
    form: view.getByRole("form", { name: "Report controls" }),
  };
}

test("two currencies retain exact split/Unclassified totals and accessible responsive category presentation", async ({
  page,
  context,
}) => {
  const { reports, errors, view } = await startReport(page, context);
  const response = await page.request.get("/reports");
  const policy = response.headers()["content-security-policy"] ?? "";
  expect(
    response.status() === 200 &&
      policy.includes("'nonce-") &&
      !policy.includes("unsafe-eval") &&
      !policy.includes("unsafe-inline"),
  ).toBe(true);
  expect(!(await response.text()).includes("0.8001")).toBe(true);
  const usd = view.getByRole("region", { name: "USD cash flow", exact: true });
  const eur = view.getByRole("region", { name: "EUR cash flow", exact: true });
  const usdNet = usd.locator(".report-summary dd.report-net");
  const eurNet = eur.locator(".report-summary dd.report-net");
  await expect(usdNet).toHaveText("+$0.8001");
  await expect(usdNet).toBeVisible();
  await expect(eurNet).toHaveText("-€2.00");
  await expect(eurNet).toBeVisible();
  await expect(view.getByText("Currencies are shown separately.", { exact: true })).toBeVisible();
  const categories = usd.getByRole("list", { name: "USD category cash flow" });
  await expect(categories).toBeVisible();
  const fallback = categories.getByRole("listitem").filter({ hasText: "Unclassified" });
  await expect(fallback.getByText("$0.1501", { exact: true })).toBeVisible();
  await expect(categories.getByText("Inactive", { exact: true })).toBeVisible();
  await expect(categories.getByText("$0.05", { exact: true })).toBeVisible();
  expect(reports.fixedRequest && reports.bearerCorrect && reports.cookies === 0).toBe(true);
  expect(errors.page + errors.csp).toBe(0);
  expect(errors.sensitive).toBe(false);
  await financialValuesAbsentFromPersistence(page, [
    "2026-09",
    "0.8001",
    "Renamed shared category",
    actor.ledgerId,
  ]);
});

test("month auto-applies, invalid month retains totals and refresh keeps the latest selection", async ({
  page,
  context,
}) => {
  const { reports, form, view } = await startReport(page, context);
  const month = form.getByLabel("Month", { exact: true });
  const count = reports.calls;
  await month.fill("");
  await expect(month).toBeFocused();
  await expect(month).toHaveAttribute("aria-invalid", "true");
  await expect(view.getByText("+$0.8001", { exact: true })).toBeVisible();
  expect(reports.calls).toBe(count);
  await month.fill("2026-10");
  await expect(view.getByRole("status")).toContainText("Applied month: 2026-10");
  await expect(view.getByRole("status")).toContainText("Report ready");
  await expect(month).toBeFocused();
  expect(reports.calls).toBe(count + 1);
  await expect(form.getByRole("button", { name: "Apply month", exact: true })).toHaveCount(0);
  await month.fill("2026-11");
  await expect(view.getByRole("status")).toContainText("Applied month: 2026-11");
  await expect(view.getByRole("status")).toContainText("Report ready");
  const refresh = form.getByRole("button", { name: "Refresh", exact: true });
  await refresh.click();
  await expect(view.getByRole("status")).toContainText("Report ready");
  await expect(refresh).toBeFocused();
  await expect(month).toHaveValue("2026-11");
  expect(reports.months.at(-1) === "2026-11").toBe(true);
});

test("empty, genuine zero and 409 are distinct, sanitized and explicitly recoverable", async ({
  page,
  context,
}) => {
  const { reports, form, view } = await startReport(page, context);
  reports.queue.push({ body: { month: "2026-09", transaction_count: "0", currencies: [] } });
  await form.getByRole("button", { name: "Refresh" }).click();
  await expect(
    view.getByText("No contributing transactions in this month.", { exact: true }),
  ).toBeVisible();
  reports.queue.push({ body: reportZero("2026-09") });
  await form.getByRole("button", { name: "Refresh" }).click();
  await expect(view.locator("dd.report-net")).toHaveText("$0.00");
  await expect(
    view.getByText("No category allocations in this currency.", { exact: true }),
  ).toBeVisible();
  reports.queue.push({ status: 409, code: "report_state_conflict" });
  await form.getByRole("button", { name: "Refresh" }).click();
  const failure = view.getByRole("alert");
  await expect(failure).toContainText("Stored transaction state requires correction.");
  await expect(view.locator("dd.report-net")).toHaveCount(0);
  expect(
    await view.evaluate((node) => !node.textContent?.includes("report-private-server-sentinel")),
  ).toBe(true);
  await failure.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(view.getByText("+$0.8001", { exact: true })).toBeVisible();
});

test("cooldown guards all actions, retains focus and waits for one explicit retry", async ({
  page,
  context,
}) => {
  const { reports, form, view } = await startReport(page, context);
  await page.clock.pauseAt(await page.evaluate(() => new Date(Date.now() + 1000).toISOString()));
  reports.queue.push({ status: 503, code: "report_unavailable", retryAfter: "2" });
  await form.getByRole("button", { name: "Refresh" }).click();
  await expect(view.getByRole("alert")).toContainText("Monthly report unavailable.");
  const count = reports.calls;
  await form.getByLabel("Month", { exact: true }).fill("2026-10");
  for (const name of ["Refresh", "Retry"]) {
    const action = view.getByRole("button", { name, exact: true });
    await expect(action).toHaveAttribute("aria-disabled", "true");
    await action.focus();
    await action.press("Enter");
    await expect(action).toBeFocused();
  }
  expect(reports.calls).toBe(count);
  const summaryReads = () =>
    reports.months.slice(count).filter((month) => month === "2026-09").length;
  await page.getByRole("link", { name: "History", exact: true }).click();
  await page.getByRole("link", { name: "Reports", exact: true }).click();
  await expect(view.getByRole("button", { name: "Retry", exact: true })).toHaveAttribute(
    "aria-disabled",
    "true",
  );
  // Exclude only current-month History summary reads; Reports remains on cooldown.
  expect(reports.calls - summaryReads()).toBe(count);
  await page.clock.fastForward(2000);
  // Exclude only current-month History summary reads; Reports remains on cooldown.
  expect(reports.calls - summaryReads()).toBe(count);
  // No navigation happens between here and the retry, so the delta is exactly the explicit retry.
  const beforeRetry = reports.calls;
  await view.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(view.getByRole("status")).toContainText("Report ready");
  expect(reports.calls).toBe(beforeRetry + 1);
  await expect(form.getByLabel("Month", { exact: true })).toHaveValue("2026-10");
});

test("superseded and navigation-aborted gated report responses cannot publish stale totals or denial", async ({
  page,
  context,
}) => {
  const { reports, form, view } = await startReport(page, context);
  const initialCalls = reports.calls;
  const initialFinished = reports.finished;
  const stale = gate();
  reports.queue.push({ status: 401, code: "invalid_token", wait: stale.waiting });
  await form.getByLabel("Month", { exact: true }).fill("2026-10");
  await expect(view.getByRole("status")).toContainText("Loading report");
  await expect(view.getByText("+$0.8001", { exact: true })).toHaveCount(0);
  // Baseline starts on Reports, after the initial History summary read.
  await expect.poll(() => reports.calls).toBe(initialCalls + 1);
  await form.getByLabel("Month", { exact: true }).fill("2026-11");
  await expect(view.getByRole("status")).toContainText("Report ready");
  stale.open();
  // Both Reports reads must finish beyond the initial History summary baseline.
  await expect.poll(() => reports.finished).toBe(initialFinished + 2);
  await expect(view.getByRole("status")).toContainText("Applied month: 2026-11");
  const navigation = gate();
  const obsolete = reportZero("2026-11");
  reports.queue.push({ body: obsolete, wait: navigation.waiting });
  await form.getByRole("button", { name: "Refresh" }).click();
  await expect(view.getByRole("status")).toContainText("Loading report");
  // This is the third Reports read beyond the initial History summary baseline.
  await expect.poll(() => reports.calls).toBe(initialCalls + 3);
  await page.getByRole("link", { name: "History", exact: true }).click();
  navigation.open();
  await page.getByRole("link", { name: "Reports", exact: true }).click();
  await expect(view.getByRole("status")).toContainText("Report ready");
  await expect(view.locator("dd.report-net").filter({ hasText: "$0.00" })).toHaveCount(0);
  await expect(view.getByText("+$0.8001", { exact: true })).toBeVisible();
});

test("Reports navigation preserves a financial draft and scope loss removes private controls and totals", async ({
  page,
  context,
}) => {
  await page.clock.install({ time: new Date("2026-09-15T12:00:00Z") });
  const financial = await startCapture(page, context);
  await enterPurchase(page, "1.0000");
  const reports = await reportResources(context, financial.auth.issuedTokens);
  await page
    .locator(".transaction-breadcrumb")
    .getByRole("link", { name: "History", exact: true })
    .click();
  await page.getByRole("link", { name: "Reports", exact: true }).click();
  const view = page.getByRole("region", { name: "Cash flow report", exact: true });
  await expect(view.getByText("+$0.8001", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Resume draft", exact: true }).click();
  const draft = page.getByRole("form", { name: "Manual transaction", exact: true });
  await expect(draft.getByLabel("Amount", { exact: true })).toHaveValue("1.00");
  expect(financial.resources.writes.length).toBe(0);
  await page
    .locator(".transaction-breadcrumb")
    .getByRole("link", { name: "History", exact: true })
    .click();
  await page.getByRole("link", { name: "Reports", exact: true }).click();
  await expect(view.getByRole("status")).toContainText("Report ready");
  reports.queue.push({ status: 404, code: "not_found" });
  await view.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(
    page.getByRole("main").getByRole("button", { name: "Sign out", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(() => {
      const text = document.body.textContent ?? "";
      return (
        !text.includes("0.8001") &&
        !text.includes("Renamed shared category") &&
        !document.querySelector("#report-month")
      );
    }),
  ).toBe(true);
  await financialValuesAbsentFromPersistence(page, [
    "2026-09",
    "0.8001",
    "Renamed shared category",
    actor.ledgerId,
  ]);
});

test("long exact report values fit narrow and desktop widths without page overflow", async ({
  page,
  context,
}) => {
  const { reports, form, view } = await startReport(page, context);
  const large = reportGold("2026-09");
  large.currencies[1].net = "-9999999999999999999999999999999999.9999";
  large.currencies[1].categories[0].name = "Long current category ".repeat(4);
  for (const width of [320, 360, 768, 1000, 1440]) {
    const finished = reports.finished;
    await page.setViewportSize({ width, height: 900 });
    reports.queue.push({ body: large });
    await form.getByRole("button", { name: "Refresh" }).click();
    await expect.poll(() => reports.finished).toBe(finished + 1);
    await expect(view.getByRole("status")).toContainText("Report ready");
    await expect(
      view.getByText("-$9,999,999,999,999,999,999,999,999,999,999,999.9999", { exact: true }),
    ).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
  }
});
