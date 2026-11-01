import type { BrowserContext, Page } from "@playwright/test";
import { expect, login, mockMe, observeErrors, provider, test } from "./auth-support";
import { categoryId, financialResources } from "./transaction-support";
import { expenseId, incoming, suggestionData, timestamp } from "../suggestions-fixtures";
import { memberTransaction, paymentId } from "../reimbursement-fixtures";

async function start(page: Page, context: BrowserContext, outflow = false) {
  const auth = await provider(context);
  await mockMe(context, auth);
  const finances = await financialResources(context, auth);
  const tx = outflow ? memberTransaction() : incoming();
  finances.records.push({ ...tx, allocations: [{ category_id: categoryId, amount: tx.amount }] });
  let hints = suggestionData();
  const writes: { path: string; json: unknown }[] = [];
  let suggestionReads = 0;
  await context.route(
    /\/transactions\/[^/]+\/(suggestions(?:\/dismiss)?|relations)$/,
    async (route) => {
      const req = route.request();
      const path = new URL(req.url()).pathname;
      if (req.method() === "GET") {
        suggestionReads++;
        await route.fulfill({ json: hints });
        return;
      }
      const json = req.postDataJSON() as Record<string, unknown>;
      writes.push({ path, json });
      hints = { refund: [], reimbursement_groups: [], forgotten_expenses: [] };
      if (path.endsWith("/dismiss")) await route.fulfill({ status: 204 });
      else
        await route.fulfill({
          status: 201,
          json: {
            id: "00000000-0000-4000-8000-000000000199",
            from_transaction_id: paymentId,
            to_transaction_id: expenseId,
            relation_type: "refund_of",
            amount: json.amount,
            user_confirmed: true,
            created_at: timestamp,
          },
        });
    },
  );
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("heading", { name: "Today", exact: true })).toBeVisible();
  await page.goto(`/transactions/${tx.id}`);
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  return { writes, reads: () => suggestionReads };
}
test("link a suggested refund with an editable amount", async ({ page, context }) => {
  const errors = observeErrors(page);
  const controls = await start(page, context);
  await expect(page.getByRole("button", { name: "Link as refund" })).toBeVisible();
  await page.getByLabel("Amount to link").fill("25.0001");
  await page.getByRole("button", { name: "Link as refund" }).click();
  await expect(page.getByText("Refund linked.", { exact: true })).toBeVisible();
  await expect(page.getByText("Possible match", { exact: true })).toHaveCount(0);
  expect(controls.writes).toHaveLength(1);
  expect(controls.writes[0].json).toEqual({
    to_transaction_id: expenseId,
    relation_type: "refund_of",
    amount: "25.0001",
  });
  expect(errors).toEqual({ page: 0, csp: 0, sensitive: false });
});
test("dismiss is optional and leaves the detail unchanged", async ({ page, context }) => {
  const errors = observeErrors(page);
  const controls = await start(page, context);
  const amount = await page.locator(".detail-hero").innerText();
  await page.getByRole("button", { name: "Dismiss", exact: true }).click();
  await expect(page.getByText("Possible match", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("status").filter({ hasText: "Suggestion dismissed." })).toBeVisible();
  expect(await page.locator(".detail-hero").innerText()).toBe(amount);
  expect(controls.writes).toHaveLength(1);
  expect(controls.writes[0].path).toContain("/suggestions/dismiss");
  expect(controls.writes[0].json).toEqual({ kind: "refund", candidate_id: expenseId });
  expect(errors).toEqual({ page: 0, csp: 0, sensitive: false });
});
test("outflows have no possible-match section", async ({ page, context }) => {
  const errors = observeErrors(page);
  const controls = await start(page, context, true);
  await expect(page.getByText("Possible match", { exact: true })).toHaveCount(0);
  expect(controls.reads()).toBe(0);
  expect(errors).toEqual({ page: 0, csp: 0, sensitive: false });
});
