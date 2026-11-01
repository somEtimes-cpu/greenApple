import { actor, expect, test } from "./auth-support";
import { startCapture } from "./transaction-support";
import { reportResources } from "./report-support";
import { claim, payment, paymentId } from "../reimbursement-fixtures";
import { rangeFixtures, reportIds } from "../report-range-fixtures";

test("cash flow and personal spending retain exact server values across views and ranges", async ({
  page,
  context,
}) => {
  await page.clock.install({ time: new Date("2026-09-15T12:00:00Z") });
  const financial = await startCapture(page, context);
  await reportResources(context, financial.auth.issuedTokens);
  await context.route(
    `**/api/v1/ledgers/${actor.ledgerId}/reimbursements/${reportIds.group}?*`,
    async (route) => {
      const entry = payment();
      entry.counterpart.occurred_on = "2026-10-03";
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          claim({ id: reportIds.group, ledger_id: actor.ledgerId, payments: [entry] }),
        ),
      });
    },
  );
  const requests: string[] = [];
  await context.route(
    /\/api\/v1\/ledgers\/[^/]+\/reports\/(personal-spending|merchants)\?/,
    async (route) => {
      const url = new URL(route.request().url());
      requests.push(url.search);
      const fixture = rangeFixtures(
        url.searchParams.get("date_from")!,
        url.searchParams.get("date_to")!,
      );
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          url.pathname.endsWith("merchants") ? fixture.merchants : fixture.spending,
        ),
      });
    },
  );
  // Capture focus mode omits the phone tab bar until we return to History.
  await page
    .locator(".transaction-breadcrumb")
    .getByRole("link", { name: "History", exact: true })
    .click();
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
  await page
    .getByRole("navigation", { name: "Transactions", exact: true })
    .filter({ visible: true })
    .getByRole("link", { name: "Reports", exact: true })
    .click();
  await expect(page.getByRole("heading", { name: "Monthly cash flow", exact: true })).toBeVisible();
  const cash = page.getByRole("table", { name: "USD cash flow: actual payment dates" });
  await expect(cash.getByRole("cell", { name: "$600.1233", exact: true })).toBeVisible();
  await expect(
    page.getByRole("table", { name: "USD transfers — not counted in cash flow" }),
  ).toBeVisible();
  const personal = page.getByRole("radio", { name: "Personal spending", exact: true });
  await personal.focus();
  await personal.check();
  await expect(personal).toBeChecked();
  await expect(page).toHaveURL(/view=personal-spending/);
  await expect(page.getByRole("heading", { name: "Personal spending", exact: true })).toBeVisible();
  await expect(personal).toBeFocused();
  const spending = page.getByRole("table", { name: "USD personal spending by category" });
  await expect(spending.getByRole("cell", { name: "$250.0001", exact: true })).toBeVisible();
  await expect(
    spending.getByRole("rowheader", { name: "Unclassified", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("list", { name: "USD merchant personal spending net" }),
  ).toContainText("Rail company");
  const adjustments = page.getByRole("button", { name: "Adjustments", exact: true });
  await expect(adjustments).toHaveAttribute("aria-expanded", "false");
  await adjustments.focus();
  await page.keyboard.press("Enter");
  await expect(adjustments).toHaveAttribute("aria-expanded", "true");
  await expect(
    page.getByRole("link", { name: "Refund transaction, 2026-10-02", exact: true }),
  ).toHaveAttribute("href", `/transactions/${reportIds.refund}`);
  await expect(
    page.getByRole("link", { name: "Original expense, 2026-09-15", exact: true }).first(),
  ).toHaveAttribute("href", `/transactions/${reportIds.original}`);
  await expect(page.getByRole("list", { name: "Linked adjustments" })).toContainText(
    "Latest payment: 2026-10-03",
  );
  await expect(
    page.getByRole("region", { name: "USD personal spending", exact: true }),
  ).toContainText("Over-payment, not attributed to spending: $3.00");
  await page
    .getByRole("button", { name: "Payment transactions for reimbursement group", exact: true })
    .click();
  await expect(
    page.getByRole("link", { name: "Payment transaction, 2026-10-03", exact: true }),
  ).toHaveAttribute("href", `/transactions/${paymentId}`);
  await adjustments.focus();
  await page.keyboard.press("Space");
  await expect(adjustments).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByRole("list", { name: "Linked adjustments" })).toBeHidden();
  await page.getByRole("combobox", { name: "Period", exact: true }).selectOption("3");
  await expect(page.getByRole("combobox", { name: "Period", exact: true })).toHaveValue("3");
  await expect(page).toHaveURL(/period=3/);
  await expect(spending).toBeVisible();
  expect(requests.some((query) => query === "?date_from=2026-07-01&date_to=2026-09-30")).toBe(true);
  await page.getByRole("radio", { name: "Cash flow", exact: true }).check();
  await expect(page.getByRole("heading", { name: "Cash flow", exact: true })).toBeVisible();
  await expect(cash).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("radio", { name: "Personal spending", exact: true })).toBeChecked();
  await page.goForward();
  await expect(page.getByRole("radio", { name: "Cash flow", exact: true })).toBeChecked();
  await expect(page.getByRole("combobox", { name: "Period", exact: true })).toHaveValue("3");
  await page.goBack();
  await expect(personal).toBeChecked();
  await page.getByRole("radio", { name: "Cash flow", exact: true }).focus();
  await page.keyboard.press("Space");
  await expect(page.getByRole("radio", { name: "Cash flow", exact: true })).toBeChecked();
});
