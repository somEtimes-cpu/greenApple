import type { BrowserContext, Locator, Page } from "@playwright/test";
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
  const usdNet = instrumentNet(usd, "USD");
  const eurNet = instrumentNet(eur, "EUR");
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
  await expect(instrumentNet(view, "USD")).toHaveText("$0.00");
  await expect(
    view.getByText("No category allocations in this currency.", { exact: true }),
  ).toBeVisible();
  reports.queue.push({ status: 409, code: "report_state_conflict" });
  await form.getByRole("button", { name: "Refresh" }).click();
  const failure = view.getByRole("alert");
  await expect(failure).toContainText("Stored transaction state requires correction.");
  await expect(view.locator(".instrument")).toHaveCount(0);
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
  await expect(
    view
      .locator(".instrument")
      .getByRole("term")
      .filter({ hasText: /^Net$/ })
      .locator("..")
      .getByRole("definition")
      .filter({ hasText: "$0.00" }),
  ).toHaveCount(0);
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

function instrumentNet(view: Locator, currency: string, month = "September 2026") {
  return view
    .getByRole("region", { name: `${month} ${currency} summary`, exact: true })
    .getByRole("term")
    .filter({ hasText: /^Net$/ })
    .locator("..")
    .getByRole("definition");
}

test("keyboard month arrows cross years, respect both bounds and issue one read per activation", async ({
  page,
  context,
}) => {
  const { reports, view, form } = await startReport(page, context);
  const month = form.getByLabel("Month", { exact: true });
  const previous = form.getByRole("button", { name: "Previous month", exact: true });
  const next = form.getByRole("button", { name: "Next month", exact: true });
  await month.fill("2026-01");
  await expect(view.getByRole("status")).toContainText("Report ready");
  let count = reports.calls;
  await previous.focus();
  await previous.press("Enter");
  await expect(month).toHaveValue("2025-12");
  await expect(view.getByRole("status")).toContainText("Report ready");
  expect(reports.calls).toBe(++count);
  await expect(previous).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(month).toBeFocused();
  await next.focus();
  await next.press("Space");
  await expect(month).toHaveValue("2026-01");
  await expect(view.getByRole("status")).toContainText("Report ready");
  expect(reports.calls).toBe(++count);
  for (const [value, arrow] of [
    ["0001-01", previous],
    ["9999-12", next],
  ] as const) {
    await month.fill(value);
    await expect(view.getByRole("status")).toContainText("Report ready");
    count = reports.calls;
    await expect(arrow).toHaveAttribute("aria-disabled", "true");
    await arrow.focus();
    await arrow.press("Enter");
    await expect(arrow).toBeFocused();
    await expect(month).toHaveValue(value);
    expect(reports.calls).toBe(count);
  }
});

test("month arrows retain focus throughout cooldown without replay", async ({ page, context }) => {
  const { reports, view, form } = await startReport(page, context);
  await page.clock.pauseAt(await page.evaluate(() => new Date(Date.now() + 1000).toISOString()));
  reports.queue.push({ status: 503, code: "report_unavailable", retryAfter: "2" });
  await form.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(view.getByRole("alert")).toContainText("Monthly report unavailable.");
  const count = reports.calls;
  for (const name of ["Previous month", "Next month"]) {
    const arrow = form.getByRole("button", { name, exact: true });
    await expect(arrow).toHaveAttribute("aria-disabled", "true");
    await arrow.focus();
    await arrow.press("Space");
    await expect(arrow).toBeFocused();
  }
  await page.clock.fastForward(2000);
  expect(reports.calls).toBe(count);
  await form.getByRole("button", { name: "Next month", exact: true }).press("Enter");
  await expect(view.getByRole("status")).toContainText("Applied month: 2026-10. Report ready.");
  expect(reports.calls).toBe(count + 1);
});

test("report lists preserve exact values and metadata, with zero rows only in Money out", async ({
  page,
  context,
}) => {
  const { view } = await startReport(page, context);
  const out = view.getByRole("list", { name: "USD category cash flow", exact: true });
  const incoming = view.getByRole("list", { name: "USD money in", exact: true });
  await expect(out.getByRole("listitem")).toHaveCount(4);
  await expect(incoming.getByRole("listitem")).toHaveCount(2);
  for (const list of [out, incoming]) {
    await expect(list.getByText("Inactive", { exact: true })).toHaveCount(1);
    await expect(list.getByText("Private inflow category", { exact: true })).toHaveCount(1);
  }
  await expect(out.getByText("Unclassified", { exact: true })).toHaveCount(1);
  await expect(incoming.getByText("Unclassified", { exact: true })).toHaveCount(0);
  await expect(out.getByRole("listitem").first()).toContainText("Net+$0.9752");
  await expect(incoming.getByRole("listitem").first()).toContainText("In+$1.0252");
  await expect(incoming.getByText("$0.00", { exact: true })).toHaveCount(0);
  expect(
    await out
      .locator("meter")
      .evaluateAll((meters) => meters.map((meter) => (meter as HTMLMeterElement).value)),
  ).toEqual([3331, 10000, 6662, 0]);
  await expect(
    view.getByRole("list", { name: "EUR category cash flow" }).locator("meter"),
  ).toHaveJSProperty("value", 10000);
});

for (const reducedMotion of ["no-preference", "reduce"] as const) {
  test(`month entry is directional with exact final readouts (${reducedMotion})`, async ({
    page,
    context,
  }) => {
    await page.emulateMedia({ reducedMotion });
    const { view, form } = await startReport(page, context);
    await expect(view.locator(".report-currency-content").first()).toHaveAttribute(
      "data-entry",
      "neutral",
    );
    for (const [name, direction, month] of [
      ["Previous month", "left", "August 2026"],
      ["Next month", "right", "September 2026"],
    ]) {
      await form.getByRole("button", { name, exact: true }).click();
      await expect(view.getByRole("status")).toContainText("Report ready");
      const content = view.locator(".report-currency-content").first();
      await expect(content).toHaveAttribute("data-entry", direction);
      const out = view.getByRole("list", { name: "USD category cash flow", exact: true });
      await expect(out.getByText("$0.1501", { exact: true })).toBeVisible();
      if (reducedMotion === "reduce") {
        await expect(content).toHaveCSS("transform", "none");
        expect(await content.evaluate((node) => node.getAnimations().length)).toBe(0);
        expect(await instrumentNet(view, "USD", month).textContent()).toBe("+$0.8001");
      } else {
        expect(
          await content.evaluate((node) => {
            const animation = node
              .getAnimations()
              .find(
                (animation) => (animation as CSSAnimation).animationName === "report-month-enter",
              );
            return (animation?.effect as KeyframeEffect)?.getKeyframes()[0].transform;
          }),
        ).toBe(`translateX(${direction === "left" ? "-12px" : "12px"})`);
        await expect(instrumentNet(view, "USD", month)).toHaveText("+$0.8001");
      }
    }
  });
}

test("sticky report controls and currency titles leave the first row visible with wrapped errors", async ({
  page,
  context,
}) => {
  const { reports, form, view } = await startReport(page, context);
  const wire = reportGold("2026-09");
  wire.currencies = [wire.currencies[1]];
  wire.currencies[0].categories = Array.from({ length: 18 }, (_, i) => ({
    ...wire.currencies[0].categories[0],
    category_id: `00000000-0000-4000-8000-${String(100 + i).padStart(12, "0")}`,
    name: `Category ${i}`,
  }));
  reports.queue.push({ body: wire });
  await form.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(view.getByRole("status")).toContainText("Report ready");
  for (const width of [320, 1440]) {
    await page.setViewportSize({ width, height: 640 });
    const first = view
      .getByRole("list", { name: "USD category cash flow" })
      .getByRole("listitem")
      .first();
    const heading = view.getByRole("heading", { name: "USD cash flow", exact: true });
    for (const error of [false, true]) {
      if (error) await form.getByLabel("Month", { exact: true }).fill("");
      await expect
        .poll(async () => {
          // Re-scroll each attempt: sticky offsets follow the controls' height a frame later.
          await first.evaluate((node) => node.scrollIntoView({ block: "start" }));
          const controls = (await form.boundingBox())!;
          const title = (await heading.boundingBox())!;
          const row = (await first.boundingBox())!;
          const bar = (await page.locator(".top-bar").boundingBox())!;
          return (
            controls.y >= (width < 1024 ? bar.y + bar.height : 0) - 1 &&
            title.y >= controls.y + controls.height - 1 &&
            row.y >= title.y + title.height - 1 &&
            row.y < 640
          );
        })
        .toBe(true);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      );
    }
  }
});

for (const preference of ["default", "reduced", "unsupported"] as const) {
  test(`phone Reports title and instrument grid retain the ${preference} scroll behavior`, async ({
    page,
    context,
  }) => {
    await page.setViewportSize({ width: 390, height: 640 });
    await page.emulateMedia({
      reducedMotion: preference === "reduced" ? "reduce" : "no-preference",
    });
    const { view } = await startReport(page, context);
    if (preference === "unsupported")
      await page.evaluate(() => {
        function removeTimelines(sheet: CSSStyleSheet | CSSGroupingRule) {
          for (let i = sheet.cssRules.length - 1; i >= 0; i--) {
            const rule = sheet.cssRules[i];
            if (
              rule instanceof CSSSupportsRule &&
              rule.conditionText.includes("animation-timeline")
            )
              sheet.deleteRule(i);
            else if (rule instanceof CSSGroupingRule) removeTimelines(rule);
          }
        }
        for (const sheet of document.styleSheets) removeTimelines(sheet);
      });
    const readouts = view.locator(".instrument-readouts").first();
    await expect(readouts).toHaveCSS("display", "grid");
    expect(await readouts.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
    await expect(readouts.getByText("Net", { exact: true })).toBeInViewport();
    await page.evaluate(() => window.scrollTo(0, 350));
    const supported = await page.evaluate(() => CSS.supports("animation-timeline: scroll()"));
    const collapsed = preference === "default" && supported;
    await expect(view.getByRole("heading", { level: 1 })).toHaveCSS(
      "opacity",
      collapsed ? "0" : "1",
    );
    await expect(page.locator(".top-bar-compact-title")).toHaveCSS(
      "opacity",
      collapsed ? "1" : "0",
    );
    await expect(page.locator(".top-bar-compact-title")).toHaveAttribute("aria-hidden", "true");
  });
}

test("money in hides zero rows and shows one quiet empty line for a currency without inflows", async ({
  page,
  context,
}) => {
  const { view } = await startReport(page, context);
  const incoming = view.getByRole("list", { name: "USD money in", exact: true });
  await expect(incoming.getByRole("listitem")).toHaveCount(2);
  await expect(incoming.getByText("Unclassified")).toHaveCount(0);
  await expect(incoming.getByText("Private outflow category")).toHaveCount(0);
  await expect(incoming.getByText("+$0.075", { exact: true })).toBeVisible();
  await expect(
    view.getByRole("list", { name: "USD category cash flow", exact: true }).getByRole("listitem"),
  ).toHaveCount(4);
  const eur = view.getByRole("region", { name: "EUR cash flow", exact: true });
  await expect(eur.getByText("No money in this month.", { exact: true })).toHaveCount(1);
  await expect(eur.getByRole("list", { name: "EUR money in", exact: true })).toHaveCount(0);
});

test("every currency keeps Net visible in DOM order at phone widths with exact 34-digit readouts", async ({
  page,
  context,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const { view, reports, form } = await startReport(page, context);
  const wire = reportGold("2026-09");
  for (const currency of wire.currencies) {
    currency.inflows = "9999999999999999999999999999999999.9999";
    currency.outflows = "0.0001";
    currency.net = "9999999999999999999999999999999999.9998";
  }
  reports.queue.push({ body: wire });
  await form.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(instrumentNet(view, "USD")).toHaveText(
    "+$9,999,999,999,999,999,999,999,999,999,999,999.9998",
  );
  for (const width of [320, 375, 390, 430, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    for (const currency of ["EUR", "USD"]) {
      const panel = view.getByRole("region", {
        name: `September 2026 ${currency} summary`,
        exact: true,
      });
      await panel.scrollIntoViewIfNeeded();
      await expect(panel.getByRole("term")).toHaveText(["Money out", "Money in", "Net"]);
      await expect(panel.getByText("Net", { exact: true })).toBeInViewport();
      const fits = await panel.evaluate((node) =>
        [...node.querySelectorAll("dl, dd")].every((el) => el.scrollWidth <= el.clientWidth),
      );
      expect(fits).toBe(true);
      const net = await panel.locator(".instrument-readout").last().boundingBox();
      expect(net!.x).toBeGreaterThanOrEqual(0);
      expect(net!.x + net!.width).toBeLessThanOrEqual(width);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
  }
});
