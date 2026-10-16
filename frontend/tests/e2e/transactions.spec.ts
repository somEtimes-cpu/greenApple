import { actor, assertPrivateValuesAbsent, expect, gate, login, me, mockMe, observeErrors, provider, test } from "./auth-support";
import { cardId, cashId, categoryId, fallbackId, enterPurchase, financialResources, financialValuesAbsentFromPersistence, moreDetails, privateNote, saved, startCapture } from "./transaction-support";

// Only bounded flags and a source line reach the private-error reporter.
async function diagnoseFilteredHistory(page: import("@playwright/test").Page, resources: Awaited<ReturnType<typeof financialResources>>, field: "direction" | "category_id", expected: string, error: unknown): Promise<never> {
  let flags = await page.evaluate(({ field, expected }) => {
    const history = document.querySelector(".transaction-history");
    const status = history?.querySelector(".history-result-status");
    const appAlerts = history?.querySelectorAll('[role="alert"]').length ?? 0;
    return (appAlerts ? 4 : 0) |
      (document.querySelectorAll('[role="alert"]').length > appAlerts ? 8 : 0) |
      (document.querySelector("next-route-announcer")?.shadowRoot?.querySelector('[role="alert"]') ? 16 : 0) |
      (!status?.textContent?.includes("1 matching transaction on page 1.") ? 32 : 0) |
      ((history?.querySelector(`#history-${field}`) as HTMLSelectElement | null)?.value !== expected ? 64 : 0) |
      (history?.textContent?.includes("Old outflow") ? 128 : 0);
  }, { field, expected });
  const query = new URL(resources.historyPaths.at(-1) ?? "/", "https://synthetic.invalid");
  flags |= (query.searchParams.get(field) !== expected ? 1 : 0) | (resources.historyMatchCount !== 1 ? 2 : 0) |
    (resources.readDeliveryFailure ? 256 : 0) | (resources.readDeliveryFailure === 1 ? 512 : 0);
  const diagnostic = new Error(`Expected: 2048\nReceived: ${flags}`);
  const line = error instanceof Error ? /\/tests\/e2e\/transactions\.spec\.ts:(\d+):\d+/.exec(error.stack ?? "")?.[1] : undefined;
  if (line) diagnostic.stack = `Error: ${diagnostic.message}\n    at /tests/e2e/transactions.spec.ts:${line}:1`;
  throw diagnostic;
}

test("history filters keep inclusive dates, whole split amounts and applied paging while drafts change", async ({ page, context }) => {
  const { resources } = await startCapture(page, context);
  resources.categories[0].is_active = false;
  resources.records.push(...Array.from({ length: 55 }, () => saved({ occurred_on: "2024-02-29", merchant_display_name: "Matching split", amount: "2.0001", allocations: [{ category_id: categoryId, amount: "1.0000" }, { category_id: fallbackId, amount: "1.0001" }] })));
  resources.records.push(saved({ occurred_on: "2024-03-01", merchant_display_name: "Outside range" }), saved({ occurred_on: "2024-02-29", direction: "inflow", transaction_kind: "income", source_name: "Other direction" }));
  await page.getByRole("button", { name: "Refresh Categories", exact: true }).click();
  await page.getByRole("navigation", { name: "Transactions", exact: true }).getByRole("link", { name: "Transactions", exact: true }).click();
  await expect(page.getByRole("button", { name: "Next page", exact: true })).toBeEnabled();
  await expect(page.getByRole("option", { name: "Ordinary — Inactive", exact: true })).toHaveCount(1);
  const before = resources.reads.history;
  await page.getByLabel("From date", { exact: true }).fill("2024-02-29"); await page.getByLabel("To date", { exact: true }).fill("2024-02-29");
  await page.getByLabel("Direction", { exact: true }).selectOption("outflow"); await page.getByLabel("Category", { exact: true }).selectOption(categoryId);
  expect(resources.reads.history === before).toBe(true);
  const apply = page.getByRole("button", { name: "Apply filters", exact: true }); await apply.focus(); await page.keyboard.press("Enter");
  await expect(page.locator(".page-number")).toHaveText("Page 1"); await expect(page.locator(".history-result-status")).toContainText("50 matching transactions"); await expect(apply).toBeFocused();
  await expect(page.getByText("USD 2.0001", { exact: true }).filter({ visible: true })).toHaveCount(50);
  await expect(page.getByText("Outside range", { exact: true })).toHaveCount(0); await expect(page.getByText("Other direction", { exact: true })).toHaveCount(0);
  await page.getByLabel("Direction", { exact: true }).selectOption("inflow");
  await page.getByRole("button", { name: "Next page", exact: true }).click(); await expect(page.locator(".page-number")).toHaveText("Page 2");
  const next = new URL(resources.historyPaths.at(-1)!, "https://synthetic.invalid");
  expect(next.searchParams.get("direction") === "outflow" && !!next.searchParams.get("cursor")).toBe(true);
  await expect(page.getByText("USD 2.0001", { exact: true }).filter({ visible: true })).toHaveCount(5);
  await page.getByRole("button", { name: "Previous page", exact: true }).click(); await expect(page.locator(".page-number")).toHaveText("Page 1");
  await page.getByRole("button", { name: "Refresh history", exact: true }).click(); await expect(page.locator(".history-result-status")).toContainText("50 matching transactions");
  await expect(page.getByLabel("Direction", { exact: true })).toHaveValue("inflow");
  expect(new URL(resources.historyPaths.at(-1)!, "https://synthetic.invalid").searchParams.get("direction") === "outflow").toBe(true);
  await page.getByLabel("Direction", { exact: true }).selectOption("outflow"); await page.getByLabel("Category", { exact: true }).selectOption(fallbackId); await apply.click();
  await expect(page.locator(".history-result-status")).toContainText("Unclassified");
  await expect(page.locator(".history-result-status")).toContainText("50 matching transactions");
  expect(new URL(resources.historyPaths.at(-1)!, "https://synthetic.invalid").searchParams.get("category_id") === fallbackId).toBe(true);
  const validReads = resources.reads.history;
  await page.getByLabel("From date", { exact: true }).fill("2024-03-01"); await apply.click();
  await expect(page.getByLabel("To date", { exact: true })).toBeFocused();
  await expect(page.getByLabel("To date", { exact: true })).toHaveAttribute("aria-describedby", /history-date_to-error/);
  expect(resources.reads.history === validReads).toBe(true);
  await expect(page.getByText("USD 2.0001", { exact: true }).filter({ visible: true })).toHaveCount(50);
  const clear = page.getByRole("button", { name: "Clear filters", exact: true }); await clear.click();
  await expect(page.getByLabel("From date", { exact: true })).toHaveValue(""); await expect(page.getByLabel("Direction", { exact: true })).toHaveValue(""); await expect(clear).toBeFocused();
  await expect(page.locator(".history-result-status")).toContainText("All categories");
  await expect(page.locator(".history-result-status")).toContainText("50 transactions on page 1.");
  expect(Object.fromEntries(new URL(resources.historyPaths.at(-1)!, "https://synthetic.invalid").searchParams)).toEqual({ status: "all", limit: "50" });
  await page.getByLabel("From date", { exact: true }).fill("2099-01-01"); await apply.click();
  await expect(page.getByText("No transactions match these filters.", { exact: true })).toBeVisible();
  await financialValuesAbsentFromPersistence(page, ["2024-02-29", "2099-01-01", categoryId, fallbackId, next.searchParams.get("cursor")!]);
  expect(resources.writes.length === 0 && resources.fixedList && resources.bearerCorrect && resources.cookies === 0).toBe(true);
  await expect(page).toHaveURL("/transactions");
});

test("confirmed save and void return to the applied history without changing its draft controls", async ({ page, context }) => {
  const { resources } = await startCapture(page, context);
  resources.records.push(saved({ direction: "inflow", transaction_kind: "income", source_name: "Income history" }));
  await page.getByRole("navigation", { name: "Transactions", exact: true }).getByRole("link", { name: "Transactions", exact: true }).click();
  await page.getByLabel("Direction", { exact: true }).selectOption("inflow"); await page.getByRole("button", { name: "Apply filters", exact: true }).click();
  await expect(page.locator(".history-result-status")).toContainText("1 matching transaction");
  await page.getByLabel("From date", { exact: true }).fill("2099-01-01");
  await page.getByRole("link", { name: "New transaction", exact: true }).click(); await enterPurchase(page);
  await page.getByLabel("Merchant (optional)", { exact: true }).fill("Excluded new purchase");
  await page.getByRole("button", { name: "Save transaction", exact: true }).click(); await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Back to history", exact: true }).click(); await expect(page.locator(".history-result-status")).toContainText("1 matching transaction");
  await expect(page.getByLabel("From date", { exact: true })).toHaveValue("2099-01-01"); await expect(page.getByText("Excluded new purchase", { exact: true })).toHaveCount(0);
  await page.locator(".history-mobile:visible a, .history-desktop:visible tbody a").first().click();
  await page.getByRole("button", { name: "Void transaction", exact: true }).click(); await page.getByRole("dialog").getByRole("button", { name: "Void transaction", exact: true }).click();
  await expect(page.getByText("Voided", { exact: true })).toBeVisible(); await page.getByRole("link", { name: "Back to history", exact: true }).click();
  await expect(page.getByText("Voided", { exact: true }).filter({ visible: true })).toBeVisible();
  await expect(page.getByLabel("From date", { exact: true })).toHaveValue("2099-01-01");
  expect(Object.fromEntries(new URL(resources.historyPaths.at(-1)!, "https://synthetic.invalid").searchParams)).toEqual({ status: "all", limit: "50", direction: "inflow" });
  expect(resources.writes.length === 2).toBe(true);
});

for (const failure of [false, true]) test(`a newer applied filter suppresses a gated old history outcome (${failure ? "error" : "success"})`, async ({ page, context }) => {
  const { resources } = await startCapture(page, context);
  resources.records.push(saved({ merchant_display_name: "Old outflow" }), saved({ direction: "inflow", transaction_kind: "income", source_name: "Current inflow" }));
  await page.getByRole("navigation", { name: "Transactions", exact: true }).getByRole("link", { name: "Transactions", exact: true }).click();
  await expect(page.locator(".history-result-status")).toContainText("2 transactions");
  const old = gate(); resources.readGate = old; if (failure) resources.readFailure = { status: 401, code: "invalid_token" };
  try {
    const before = resources.reads.history;
    const finished = resources.reads.finished;
    await page.getByLabel("Direction", { exact: true }).selectOption("outflow"); await page.getByRole("button", { name: "Apply filters", exact: true }).click();
    await expect.poll(() => resources.reads.history).toBe(before + 1);
    await expect(page.getByText("Old outflow", { exact: true })).toHaveCount(0);
    resources.readGate = undefined;
    await page.getByLabel("Direction", { exact: true }).selectOption("inflow"); await page.getByRole("button", { name: "Apply filters", exact: true }).click();
    await expect(page.getByText("Current inflow", { exact: true }).filter({ visible: true })).toBeVisible();
    old.open();
    await expect.poll(() => resources.reads.finished).toBe(finished + 2);
    await expect(page.getByText("Old outflow", { exact: true })).toHaveCount(0);
    await expect(page.getByRole("alert")).toHaveCount(0);
    await expect(page.getByLabel("Direction", { exact: true })).toHaveValue("inflow");
    await expect(page.getByRole("button", { name: "Previous page", exact: true })).toBeDisabled();
    await expect(page.getByRole("button", { name: "Apply filters", exact: true })).toBeFocused();
  } catch (error) { await diagnoseFilteredHistory(page, resources, "direction", "inflow", error); }
  finally { old.open(); resources.readGate = undefined; }
});

test("history retains a selected category through a reference failure and explicit retry", async ({ page, context }) => {
  const { resources } = await startCapture(page, context); resources.records.push(saved());
  const historyLink = page.getByRole("navigation", { name: "Transactions", exact: true }).getByRole("link", { name: "Transactions", exact: true });
  await historyLink.click(); await page.getByLabel("Category", { exact: true }).selectOption(categoryId); await page.getByRole("button", { name: "Apply filters", exact: true }).click();
  try { await expect(page.locator(".history-result-status")).toContainText("1 matching transaction"); }
  catch (error) { await diagnoseFilteredHistory(page, resources, "category_id", categoryId, error); }
  await page.getByRole("link", { name: "New transaction", exact: true }).click();
  resources.categoriesStatus = 503; await page.getByRole("button", { name: "Refresh Categories", exact: true }).click();
  await expect(page.getByText(/Categories could not be loaded/)).toBeVisible();
  await historyLink.click(); await expect(page.getByLabel("Category", { exact: true })).toBeDisabled();
  await expect(page.getByLabel("Category", { exact: true })).toHaveValue(categoryId);
  await expect(page.locator(".history-result-status")).toContainText("Ordinary");
  await page.getByLabel("From date", { exact: true }).fill("2026-10-08"); await page.getByRole("button", { name: "Apply filters", exact: true }).click();
  await expect(page.locator(".history-result-status")).toContainText("1 matching transaction");
  expect(Object.fromEntries(new URL(resources.historyPaths.at(-1)!, "https://synthetic.invalid").searchParams)).toEqual({ status: "all", limit: "50", date_from: "2026-10-08", category_id: categoryId });
  resources.categoriesStatus = 200;
  const retry = page.getByRole("button", { name: "Retry categories", exact: true }); await expect(retry).toBeEnabled(); await retry.click();
  await expect(page.getByLabel("Category", { exact: true })).toBeEnabled(); await expect(page.getByLabel("Category", { exact: true })).toHaveValue(categoryId);
  expect(resources.writes.length === 0).toBe(true);
});

test("initial voided Edit offers keyboard-reachable read-only Detail without a mutation", async ({ page, context }) => {
  const { resources } = await startCapture(page, context); const record = saved({ status: "voided" }); resources.records.push(record);
  await page.goto(`/transactions/${record.id}/edit`);
  await expect(page.getByRole("status", { name: "Edit unavailable" })).toBeFocused();
  await expect(page.getByRole("form", { name: "Manual transaction" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Save transaction", exact: true })).toHaveCount(0);
  await page.keyboard.press("Tab"); await expect(page.getByRole("link", { name: "View read-only detail", exact: true })).toBeFocused(); await page.keyboard.press("Enter");
  await expect(page.getByText("Voided", { exact: true })).toBeVisible();
  expect(resources.writes.length === 0).toBe(true);
});

test("initial Edit read recovery is explicit, focused and keyboard operable without writes", async ({ page, context }) => {
  const { resources } = await startCapture(page, context); const record = saved(); resources.records.push(record);
  resources.readFailure = { status: 503, code: "transaction_unavailable" };
  await page.goto(`/transactions/${record.id}/edit`);
  const error = page.getByRole("alert", { name: "Edit unavailable" }); const retry = page.getByRole("button", { name: "Retry loading transaction", exact: true });
  await expect(error).toBeFocused(); await expect(retry).toBeDisabled(); await expect(retry).toBeEnabled();
  expect(resources.reads.detail === 1 && resources.writes.length === 0 && !(await error.textContent())?.includes("financial-private-error-sentinel")).toBe(true);
  resources.readFailure = { status: 500, code: "internal_error" };
  await page.keyboard.press("Tab"); await expect(retry).toBeFocused(); await page.keyboard.press("Enter");
  await expect(error).toBeFocused(); expect(resources.reads.detail === 2 && resources.writes.length === 0).toBe(true);
  await page.keyboard.press("Tab"); await expect(retry).toBeFocused(); await page.keyboard.press("Enter");
  await expect(page.getByLabel("Merchant (optional)", { exact: true })).toHaveValue("Synthetic merchant");
  expect(resources.reads.detail === 3 && resources.writes.length === 0).toBe(true);
});

test("route changes focus the page heading once and confirmed void uses that heading", async ({ page, context }) => {
  const { resources } = await startCapture(page, context);
  await expect(page.getByRole("heading", { name: "New transaction", exact: true })).toBeFocused();
  await enterPurchase(page);
  await page.getByRole("button", { name: "Save transaction", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeFocused();
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Edit transaction", exact: true })).toBeFocused();
  await page.getByRole("button", { name: "Discard draft", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transactions", exact: true })).toBeFocused();
  const refresh = page.getByRole("button", { name: "Refresh history", exact: true });
  await expect(refresh).toBeEnabled();
  const reads = resources.reads.history;
  const pending = gate(); resources.readGate = pending;
  const navigation = page.getByRole("link", { name: "New transaction", exact: true });
  try {
    await refresh.click(); await expect.poll(() => resources.reads.history).toBe(reads + 1);
    await navigation.focus(); pending.open();
    await expect(refresh).toBeEnabled();
    await expect(navigation).toBeFocused();
  } finally { pending.open(); resources.readGate = undefined; }
  await page.locator('.history-mobile:visible a, .history-desktop:visible tbody a').first().click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeFocused();
  await page.getByRole("button", { name: "Void transaction", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Void transaction", exact: true }).click();
  await expect(page.getByText("Voided", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeFocused();
});

test("purchase create, metadata and split edits, void and retained history work with exact strings", async ({ page, context }) => {
  const { auth, resources } = await startCapture(page, context); const errors = observeErrors(page, () => [...auth.issuedTokens, privateNote]);
  await enterPurchase(page, "0.3000"); await moreDetails(page); await page.getByLabel("Notes (optional)", { exact: true }).fill(privateNote);
  await page.getByRole("button", { name: "Save transaction", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(resources.writes.length === 1 && resources.writes[0].json?.amount === "0.3000" && JSON.stringify(resources.writes[0].json?.allocations) === JSON.stringify([{ category_id: categoryId, amount: "0.3000" }])).toBe(true);
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click(); await moreDetails(page);
  await page.getByLabel("Notes (optional)", { exact: true }).fill(`${privateNote}-edited`); await page.getByRole("button", { name: "Save transaction", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(resources.writes.length === 2 && JSON.stringify(resources.writes[1].json) === JSON.stringify({ notes: `${privateNote}-edited` })).toBe(true);
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click(); await page.getByRole("button", { name: "Split across categories", exact: true }).click();
  await page.getByLabel("Allocation amount 1", { exact: true }).fill("0.1");
  await page.getByRole("button", { name: "Assign remainder to Unclassified", exact: true }).click();
  await page.getByRole("button", { name: "Save transaction", exact: true }).click(); await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(resources.writes.length === 3 && (resources.writes[2].json?.allocations as unknown[]).length === 2).toBe(true);
  await page.getByRole("button", { name: "Void transaction", exact: true }).click();
  await expect(page.getByRole("dialog").getByRole("button", { name: "Cancel", exact: true })).toBeFocused();
  await page.getByRole("dialog").getByRole("button", { name: "Void transaction", exact: true }).click();
  await expect(page.getByText("Voided", { exact: true })).toBeVisible();
  expect(resources.writes.length === 4 && resources.writes[3].json === undefined && resources.records[0].notes === `${privateNote}-edited`).toBe(true);
  await financialValuesAbsentFromPersistence(page, [privateNote]);
  await page.getByRole("link", { name: "Back to history", exact: true }).click(); await expect(page.getByText("Voided", { exact: true }).filter({ visible: true })).toBeVisible();
  expect(resources.bearerCorrect && resources.cookies === 0 && resources.fixedList && errors.page + errors.csp === 0 && !errors.sensitive).toBe(true);
});

test("maximum exact money, compatible kinds, zero and nullable timestamp are deliberate", async ({ page, context }) => {
  const { resources } = await startCapture(page, context);
  await enterPurchase(page, "999999999999999.9999"); await moreDetails(page);
  await page.getByLabel("Exact time (optional, with UTC offset)", { exact: true }).fill("2026-10-08T07:00:00.123456-05:00");
  await page.getByLabel("Source (optional)", { exact: true }).fill("Secondary kept");
  await page.getByLabel("Payment method (optional)", { exact: true }).selectOption(cardId);
  await page.getByRole("button", { name: "Save transaction", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(resources.writes[0].json?.amount === "999999999999999.9999" && resources.writes[0].json?.occurred_at === "2026-10-08T12:00:00.123456Z").toBe(true);
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click(); await moreDetails(page);
  await expect(page.getByLabel("Exact time (optional, with UTC offset)", { exact: true })).toHaveValue("2026-10-08T12:00:00.123456Z");
  await page.getByLabel("Exact time (optional, with UTC offset)", { exact: true }).fill("");
  await page.getByLabel("Payment method (optional)", { exact: true }).selectOption(cashId);
  await page.getByRole("button", { name: "Save transaction", exact: true }).click(); await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(resources.writes[1].json?.occurred_at === null && resources.writes[1].json?.payment_method_id === cashId && !Object.hasOwn(resources.writes[1].json!, "allocations")).toBe(true);
  for (const kind of ["income", "refund", "reimbursement", "transfer", "adjustment"]) {
    await page.getByRole("link", { name: "New transaction", exact: true }).click();
    await page.getByLabel("Money in", { exact: true }).check(); await page.getByLabel("Transaction kind", { exact: true }).selectOption(kind);
    await page.getByLabel("Amount (required)", { exact: true }).fill("0");
    await page.getByRole("button", { name: "Save transaction", exact: true }).click(); await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
    const json = resources.writes.at(-1)!.json!;
    expect(json.amount === "0.0000" && json.transaction_kind === kind && Array.isArray(json.allocations) && json.allocations.length === 0 && json.payment_method_id === null && json.occurred_at === null).toBe(true);
  }
});

test("invalid direction preserves text and linked error summary focuses the right advanced field", async ({ page, context }) => {
  const { resources } = await startCapture(page, context); await enterPurchase(page);
  await page.getByLabel("Merchant (optional)", { exact: true }).fill("Merchant kept"); await moreDetails(page);
  await page.getByLabel("Source (optional)", { exact: true }).fill("Source kept");
  await page.getByLabel("Exact time (optional, with UTC offset)", { exact: true }).fill("2026-10-08T00:00:00");
  await page.getByLabel("Money in", { exact: true }).check(); await page.getByRole("button", { name: "Save transaction", exact: true }).click();
  await expect(page.getByRole("alert", { name: "Review transaction", exact: true })).toBeFocused();
  expect(resources.writes.length === 0).toBe(true);
  await page.getByRole("alert", { name: "Review transaction", exact: true }).getByRole("link", { name: /^Exact time:/ }).click();
  await expect(page.getByLabel("Exact time (optional, with UTC offset)", { exact: true })).toBeFocused();
  await expect(page.getByLabel("Merchant (optional)", { exact: true })).toHaveValue("Merchant kept"); await expect(page.getByLabel("Source (optional)", { exact: true })).toHaveValue("Source kept");
  await page.getByLabel("Exact time (optional, with UTC offset)", { exact: true }).fill(""); await page.getByLabel("Transaction kind", { exact: true }).selectOption("income");
  await page.getByRole("button", { name: "Save transaction", exact: true }).click(); await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
});

test("Category initial/refresh failures and optional method failure recover without clearing the draft", async ({ page, context }) => {
  const auth = await provider(context); await mockMe(context, auth); const resources = await financialResources(context, auth);
  resources.categoriesStatus = 503; resources.methodsStatus = 503;
  await page.goto("/login"); await login(page); await expect(page.getByRole("list", { name: "Ledgers" })).toBeVisible();
  await page.getByRole("button", { name: `Open ledger: ${actor.ledgerName}`, exact: true }).click();
  await page.getByRole("link", { name: "New transaction", exact: true }).click();
  await page.getByLabel("Amount (required)", { exact: true }).fill("2"); await moreDetails(page); await page.getByLabel("Notes (optional)", { exact: true }).fill(privateNote);
  await page.getByRole("button", { name: "Save transaction", exact: true }).click(); await expect(page.getByRole("alert", { name: "Review transaction", exact: true })).toBeVisible(); expect(resources.writes.length === 0).toBe(true);
  resources.categoriesStatus = 200; resources.methods = [];
  await expect(page.getByRole("button", { name: "Retry Categories", exact: true })).toBeEnabled(); await page.getByRole("button", { name: "Retry Categories", exact: true }).click();
  await page.getByLabel("Category", { exact: true }).selectOption(categoryId);
  resources.categoriesStatus = 503; await page.getByRole("button", { name: "Refresh Categories", exact: true }).click();
  await expect(page.getByText(/Categories could not be loaded/)).toBeVisible(); await expect(page.getByLabel("Notes (optional)", { exact: true })).toHaveValue(privateNote);
  resources.categoriesStatus = 200; resources.methodsStatus = 200;
  await expect(page.getByRole("button", { name: "Retry Categories", exact: true })).toBeEnabled(); await page.getByRole("button", { name: "Retry Categories", exact: true }).click();
  await page.getByRole("button", { name: "Retry payment methods", exact: true }).click();
  await expect(page.getByText("No saved payment methods. You can save without one.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Save transaction", exact: true }).click(); await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(resources.writes.length === 1 && resources.writes[0].json?.payment_method_id === null).toBe(true);
});

for (const failure of ["abort", "malformed", "500", "503"]) test(`uncertain create keeps its exact draft across every inspection action (${failure})`, async ({ page, context }) => {
  const { resources } = await startCapture(page, context); const errors = observeErrors(page, () => [privateNote]);
  resources.records.push(...Array.from({ length: 55 }, () => saved({ notes: null })));
  await enterPurchase(page, "2.0001"); await moreDetails(page); await page.getByLabel("Notes (optional)", { exact: true }).fill(privateNote);
  resources.failure = failure === "abort" ? { abort: true } : failure === "malformed" ? { malformed: true } : { status: Number(failure), code: failure === "503" ? "transaction_unavailable" : "internal_error" };
  await page.getByRole("button", { name: "Save transaction", exact: true }).click(); await expect(page.getByText(/Saving may have succeeded/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Save transaction", exact: true })).toBeDisabled();
  const submittedSummary = page.locator("summary").filter({ hasText: /^Submitted draft values$/ });
  const submittedValues = submittedSummary.locator("..");
  await expect(submittedSummary).toBeVisible();
  expect(await submittedSummary.evaluate((element) => {
    const target = element.getBoundingClientRect();
    return target.height >= 44 && target.width >= 44;
  })).toBe(true);
  await expect(submittedValues).not.toHaveAttribute("open");
  await submittedSummary.focus(); await page.keyboard.press("Enter");
  await expect(submittedValues).toHaveAttribute("open", ""); await expect(submittedSummary).toBeFocused();
  await page.keyboard.press("Space"); await expect(submittedValues).not.toHaveAttribute("open");
  await expect(page.getByRole("button", { name: "Save transaction", exact: true })).toBeDisabled();
  expect(resources.writes.length === 1).toBe(true);
  await page.getByRole("link", { name: "View history", exact: true }).click(); await page.getByRole("button", { name: "Next page", exact: true }).click();
  await expect(page.getByRole("button", { name: "Previous page", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "Previous page", exact: true }).click(); await page.getByRole("button", { name: "Next page", exact: true }).click();
  await page.getByRole("button", { name: "Newest page", exact: true }).click(); await page.getByRole("button", { name: "Refresh history", exact: true }).click();
  const visibleLink = page.locator('.history-mobile:visible a, .history-desktop:visible tbody a').first(); await visibleLink.click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible(); await page.getByRole("link", { name: "Resume draft", exact: true }).click(); await moreDetails(page);
  await expect(page.getByLabel("Amount (required)", { exact: true })).toHaveValue("2.0001"); await expect(page.getByLabel("Notes (optional)", { exact: true })).toHaveValue(privateNote);
  expect(resources.writes.length === 1).toBe(true); await financialValuesAbsentFromPersistence(page, [privateNote, "page_50"]);
  await page.getByRole("button", { name: "Save as another transaction", exact: true }).click(); const dialog = page.getByRole("dialog"); await expect(dialog.getByRole("button", { name: "Cancel", exact: true })).toBeFocused();
  await page.keyboard.press("Tab"); await expect(dialog.getByRole("button", { name: "Save as another transaction", exact: true })).toBeFocused();
  await page.keyboard.press("Tab"); await expect(dialog.getByRole("button", { name: "Cancel", exact: true })).toBeFocused();
  await page.keyboard.press("Escape"); await expect(page.getByRole("button", { name: "Save as another transaction", exact: true })).toBeFocused(); expect(resources.writes.length === 1).toBe(true);
  await page.getByRole("button", { name: "Save as another transaction", exact: true }).click(); await dialog.getByRole("button", { name: "Save as another transaction", exact: true }).click(); await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(resources.writes.length === 2 && errors.page + errors.csp === 0 && !errors.sensitive).toBe(true);
});

test("pending save can finish after navigation without pulling the user back", async ({ page, context }) => {
  const { resources } = await startCapture(page, context); const pending = gate(); resources.writeGate = pending;
  try {
    await enterPurchase(page); await page.getByRole("button", { name: "Save transaction", exact: true }).click(); await expect.poll(() => resources.writes.length).toBe(1);
    await page.getByRole("navigation", { name: "Transactions", exact: true }).getByRole("link", { name: "Transactions", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Transactions", exact: true })).toBeVisible(); pending.open();
    await expect(page.getByRole("link", { name: "Resume draft", exact: true })).toHaveCount(0);
    await expect(page).toHaveURL("/transactions"); expect(resources.writes.length === 1).toBe(true);
  } finally { pending.open(); }
});

test("two-tab logout and account replacement purge a pending financial draft before a late response", async ({ page, context }) => {
  const { auth, backend, resources } = await startCapture(page, context); const other = await context.newPage(); const pending = gate(); resources.writeGate = pending;
  const replacement = { ...actor, id: "00000000-0000-4000-8000-000000000003", ledgerId: "00000000-0000-4000-8000-000000000004", ledgerName: "Replacement ledger" };
  try {
    await enterPurchase(page); await moreDetails(page); await page.getByLabel("Notes (optional)", { exact: true }).fill(privateNote);
    await page.getByRole("button", { name: "Save transaction", exact: true }).click(); await expect.poll(() => resources.writes.length).toBe(1);
    await other.goto("/"); await expect(other.getByRole("list", { name: "Ledgers" })).toBeVisible(); await other.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled(); await assertPrivateValuesAbsent(page, [privateNote, actor.ledgerName]);
    auth.who = replacement; backend.who = replacement; await login(other, replacement); await expect(other.getByRole("list", { name: "Ledgers" })).toContainText(replacement.ledgerName);
    pending.open(); await expect(page.getByRole("list", { name: "Ledgers" })).toContainText(replacement.ledgerName);
    await assertPrivateValuesAbsent(page, [privateNote, actor.ledgerName]); expect(resources.writes.length === 1).toBe(true);
  } finally { pending.open(); await other.close(); }
});

test("direct routes stay neutral, scoped requests use no-store, and only visible history is accessible at all widths", async ({ page, context }) => {
  await context.addInitScript(() => {
    const original = window.fetch;
    const checks = { calls: 0, safe: true };
    Object.defineProperty(window, "pei025WireChecks", { value: checks });
    window.fetch = (...args) => {
      if (String(args[0]).includes("/api/v1/ledgers/")) { checks.calls += 1; checks.safe &&= args[1]?.cache === "no-store" && args[1]?.credentials === "omit" && args[1]?.referrerPolicy === "no-referrer"; }
      return original(...args);
    };
  });
  const { auth, resources } = await startCapture(page, context); const errors = observeErrors(page, () => [...auth.issuedTokens, privateNote]);
  resources.records.push(saved({ merchant_display_name: "A".repeat(255), amount: "999999999999999.9999", payment_method_id: cardId, notes: privateNote }));
  await page.getByRole("navigation", { name: "Transactions", exact: true }).getByRole("link", { name: "Transactions", exact: true }).click();
  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const width of [320, 360, 768, 1000, 1440, 1536]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(page.locator(width < 1000 ? ".history-mobile" : ".history-desktop")).toBeVisible();
    expect(await page.getByRole("link", { name: width < 1000 ? "A".repeat(255) : "Oct 8, 2026", exact: true }).count()).toBe(1);
    await expect(page.getByText("USD 999999999999999.9999", { exact: true }).filter({ visible: true })).toHaveCount(1);
    await expect(page.getByText("Card — Everyday ••1234 — Synthetic bank", { exact: true }).filter({ visible: true })).toHaveCount(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  }
  const id = resources.records[0].id;
  for (const path of ["/transactions", "/transactions/new", `/transactions/${id}`, `/transactions/${id}/edit`]) {
    const response = await page.request.get(path); const html = await response.text(); const policy = response.headers()["content-security-policy"] ?? "";
    expect(response.status() === 200 && !html.includes(privateNote) && !html.includes(actor.ledgerName) && policy.includes("'nonce-") && !policy.includes("unsafe-eval") && !policy.includes("unsafe-inline")).toBe(true);
    const rsc = await page.request.get(path, { headers: { RSC: "1" } }); expect(!(await rsc.text()).includes(privateNote)).toBe(true);
  }
  expect(await page.evaluate(() => { const checks = (window as unknown as { pei025WireChecks: { calls: number; safe: boolean } }).pei025WireChecks; return checks.calls > 0 && checks.safe; })).toBe(true);
  await financialValuesAbsentFromPersistence(page, [privateNote, "page_50"]);
  expect(await page.evaluate(async () => (await caches.keys()).length === 0 && (await indexedDB.databases()).length === 0 && (await navigator.serviceWorker.getRegistrations()).length === 0)).toBe(true);
  expect(errors.page + errors.csp === 0 && !errors.sensitive).toBe(true);
});

test("inactive references preserve history and an ordinary complete set works without fallback", async ({ page, context }) => {
  const { resources } = await startCapture(page, context);
  await page.getByRole("button", { name: "Discard draft", exact: true }).click(); await expect(page).toHaveURL("/transactions");
  const record = saved({ payment_method_id: cardId }); resources.records.push(record);
  resources.categories[0].is_active = false; resources.methods.find((row) => row.id === cardId)!.active = false;
  await page.getByRole("button", { name: "Refresh history", exact: true }).click(); await page.locator('.history-mobile:visible a, .history-desktop:visible tbody a').first().click();
  // The current dictionary is explicitly refreshed by a full document entry.
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible(); await page.reload(); await expect(page.getByText("Ordinary — Inactive", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await expect(page.getByLabel("Allocation amount 1", { exact: true })).toHaveAttribute("readonly", "");
  expect(await page.getByLabel("Payment method (optional)", { exact: true }).evaluate((element) => (element as HTMLSelectElement).selectedOptions[0].textContent?.includes("Inactive"))).toBe(true);
  await moreDetails(page); await page.getByLabel("Notes (optional)", { exact: true }).fill("Metadata only"); await page.getByRole("button", { name: "Save transaction", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible(); expect(JSON.stringify(resources.writes.at(-1)!.json) === '{"notes":"Metadata only"}').toBe(true);
  resources.categories[0].is_active = true; resources.categories = resources.categories.filter((row) => !row.is_system);
  await page.getByRole("link", { name: "New transaction", exact: true }).click(); await page.getByRole("button", { name: "Refresh Categories", exact: true }).click();
  await expect(page.getByText("Unclassified is unavailable; this ledger needs attention.", { exact: true })).toBeVisible(); await enterPurchase(page);
  await page.getByRole("button", { name: "Save transaction", exact: true }).click(); await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
});

test("viewer deep link requires an explicit ledger choice and cannot open mutations", async ({ page, context }) => {
  const auth = await provider(context); await mockMe(context, auth); const resources = await financialResources(context, auth); const record = saved(); resources.records.push(record);
  await context.route("**/api/v1/me", (route) => route.fulfill({ headers: { "cache-control": "no-store" }, json: { ...me(), ledgers: [{ ...me().ledgers[0], role: "viewer" }, { ...me().ledgers[0], id: "00000000-0000-4000-8000-000000000099", name: "Other ledger", role: "owner" }] } }));
  await page.goto("/login"); await login(page); await expect(page).toHaveURL("/"); await page.goto(`/transactions/${record.id}`); await expect(page.getByRole("list", { name: "Ledgers" })).toBeVisible();
  expect(resources.reads.detail === 0).toBe(true); await page.getByRole("button", { name: `Open ledger: ${actor.ledgerName}`, exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(await page.getByRole("button", { name: "Void transaction", exact: true }).count()).toBe(0); expect(await page.getByRole("link", { name: "Edit transaction", exact: true }).count()).toBe(0);
  await page.goto(`/transactions/${record.id}/edit`); await page.getByRole("button", { name: `Open ledger: ${actor.ledgerName}`, exact: true }).click(); await expect(page.getByText("This ledger is read-only.", { exact: true })).toBeVisible();
  await page.goto("/transactions/new"); await page.getByRole("button", { name: `Open ledger: ${actor.ledgerName}`, exact: true }).click(); await expect(page.getByText("This ledger is read-only.", { exact: true })).toBeVisible();
  expect(resources.writes.length === 0).toBe(true);
});

test("real SDK rotation preserves the continuously mounted financial draft", async ({ page, context }) => {
  await page.clock.install(); const { auth, resources } = await startCapture(page, context, Math.floor(Date.now() / 1000) + 180);
  await enterPurchase(page); await moreDetails(page); await page.getByLabel("Notes (optional)", { exact: true }).fill(privateNote);
  const form = await page.getByRole("form", { name: "Manual transaction" }).elementHandle(); const oldToken = auth.token;
  auth.who = { ...actor, expiresAt: Math.floor(Date.now() / 1000) + 3600 };
  await page.clock.runFor(90_001); await expect.poll(() => auth.calls.refresh > 0 && auth.token !== oldToken).toBe(true);
  expect(await form!.evaluate((element) => element.isConnected)).toBe(true); await expect(page.getByLabel("Notes (optional)", { exact: true })).toHaveValue(privateNote);
  expect(resources.writes.length === 0 && auth.calls.login === 1).toBe(true);
});

test("expired refresh outage hides financial values then restores the same draft after verification", async ({ page, context }) => {
  await page.clock.install(); const { auth, resources } = await startCapture(page, context, Math.floor(Date.now() / 1000) + 180);
  await enterPurchase(page); await moreDetails(page); await page.getByLabel("Notes (optional)", { exact: true }).fill(privateNote);
  auth.refreshStatus = 503; await page.clock.runFor(90_001); await expect.poll(() => auth.calls.refresh > 0).toBe(true);
  await page.clock.runFor(100_000); await expect(page.getByRole("main").getByRole("alert")).toContainText("Sign-in is temporarily unavailable");
  await assertPrivateValuesAbsent(page, [privateNote]);
  auth.refreshStatus = 200; auth.who = { ...actor, expiresAt: Math.floor(Date.now() / 1000) + 3600 };
  await page.clock.runFor(30_000); await expect(page.getByRole("button", { name: "Retry", exact: true })).toBeEnabled(); await page.getByRole("button", { name: "Retry", exact: true }).click();
  await moreDetails(page); await expect(page.getByLabel("Notes (optional)", { exact: true })).toHaveValue(privateNote); expect(resources.writes.length === 0 && auth.calls.login === 1).toBe(true);
});

test("unsupported exact-integer browsers show a fixed message and cannot dispatch financial writes", async ({ page, context }) => {
  await context.addInitScript(() => { Object.defineProperty(window, "BigInt", { value: undefined }); });
  const auth = await provider(context); await mockMe(context, auth); const resources = await financialResources(context, auth);
  await page.goto("/transactions/new"); await expect(page.getByText("This browser does not support exact money entry. Use a browser with BigInt support.", { exact: true })).toBeVisible();
  expect(resources.writes.length === 0).toBe(true);
});

test("stale gated history cannot replace a newer same-ledger page or draft", async ({ page, context }) => {
  const { resources } = await startCapture(page, context); await enterPurchase(page); await moreDetails(page); await page.getByLabel("Notes (optional)", { exact: true }).fill(privateNote);
  resources.records.push(saved({ merchant_display_name: "Old financial counterparty" })); const old = gate(); resources.readGate = old;
  try {
    await page.getByRole("navigation", { name: "Transactions", exact: true }).getByRole("link", { name: "Transactions", exact: true }).click(); await expect.poll(() => resources.reads.history).toBe(2);
    await page.getByRole("link", { name: "Resume draft", exact: true }).click(); await expect(page.getByRole("form", { name: "Manual transaction" })).toBeVisible();
    resources.readGate = undefined; resources.records.splice(0, 1, saved({ merchant_display_name: "New financial counterparty" }));
    await page.getByRole("navigation", { name: "Transactions", exact: true }).getByRole("link", { name: "Transactions", exact: true }).click(); await expect(page.getByText("New financial counterparty", { exact: false }).filter({ visible: true })).toBeVisible();
    old.open(); expect(await page.getByText("Old financial counterparty", { exact: false }).count()).toBe(0);
    await page.getByRole("link", { name: "Resume draft", exact: true }).click(); await moreDetails(page); await expect(page.getByLabel("Notes (optional)", { exact: true })).toHaveValue(privateNote); expect(resources.writes.length === 0).toBe(true);
  } finally { old.open(); }
});

test("403 preserves a disabled draft, while malicious error text never becomes explanation", async ({ page, context }) => {
  const { resources } = await startCapture(page, context); const errors = observeErrors(page, () => [privateNote]); await enterPurchase(page); await moreDetails(page); await page.getByLabel("Notes (optional)", { exact: true }).fill(privateNote);
  resources.failure = { status: 403, code: "insufficient_ledger_role" }; await page.getByRole("button", { name: "Save transaction", exact: true }).click();
  await expect(page.getByText("This ledger is read-only. Your same-ledger draft is kept for review or deliberate discard.", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Notes (optional)", { exact: true })).toHaveValue(privateNote); await expect(page.getByRole("button", { name: "Save transaction", exact: true })).toBeDisabled();
  expect(await page.getByText("financial-private-error-sentinel", { exact: false }).count()).toBe(0); expect(resources.writes.length === 1 && resources.records.length === 0 && !errors.sensitive).toBe(true);
});

for (const outcome of ["resource401", "scope404"]) test(`resource authorization loss closes all private presentation (${outcome})`, async ({ page, context }) => {
  const { auth, resources } = await startCapture(page, context); await enterPurchase(page); await moreDetails(page); await page.getByLabel("Notes (optional)", { exact: true }).fill(privateNote);
  await page.getByRole("navigation", { name: "Transactions", exact: true }).getByRole("link", { name: "Transactions", exact: true }).click();
  await page.getByLabel("From date", { exact: true }).fill("2024-02-29"); await page.getByLabel("Category", { exact: true }).selectOption(fallbackId);
  await page.getByRole("button", { name: "Apply filters", exact: true }).click(); await expect(page.getByText("No transactions match these filters.", { exact: true })).toBeVisible();
  await financialValuesAbsentFromPersistence(page, ["2024-02-29", fallbackId]);
  await page.getByRole("link", { name: "Resume draft", exact: true }).click();
  if (outcome === "resource401") { resources.failure = { status: 401, code: "invalid_token" }; await page.getByRole("button", { name: "Save transaction", exact: true }).click(); }
  else { resources.readFailure = { status: 404, code: "not_found" }; await page.getByRole("navigation", { name: "Transactions", exact: true }).getByRole("link", { name: "Transactions", exact: true }).click(); }
  await expect(page.getByText(/Protected results are hidden/)).toBeVisible(); await assertPrivateValuesAbsent(page, [privateNote, actor.ledgerName, actor.displayName, "2024-02-29"]);
  expect(auth.calls.refresh === 0).toBe(true); await page.getByRole("button", { name: "Sign out", exact: true }).click(); await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
});
