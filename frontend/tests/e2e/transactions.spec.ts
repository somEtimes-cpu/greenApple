import {
  signOutFromAccount,
  actor,
  assertPrivateValuesAbsent,
  expect,
  gate,
  login,
  me,
  mockMe,
  observeErrors,
  provider,
  receiptsLink,
  test,
} from "./auth-support";
import {
  openHistoryFilters,
  closeHistoryFilters,
  closeDetailPanel,
  detailHeading,
  cardId,
  cashId,
  categoryId,
  checklistOption,
  checklistValue,
  chooseInChecklist,
  fallbackId,
  enterPurchase,
  financialResources,
  financialValuesAbsentFromPersistence,
  moreDetails,
  privateNote,
  saved,
  startCapture,
  openNewTransaction,
} from "./transaction-support";

test("history filters keep inclusive dates, whole split amounts and applied paging while drafts change", async ({
  page,
  context,
}) => {
  const { resources } = await startCapture(page, context);
  resources.categories[0].is_active = false;
  resources.records.push(
    ...Array.from({ length: 55 }, () =>
      saved({
        occurred_on: "2024-02-29",
        merchant_display_name: "Matching split",
        amount: "2.0001",
        allocations: [
          { category_id: categoryId, amount: "1.0000" },
          { category_id: fallbackId, amount: "1.0001" },
        ],
      }),
    ),
  );
  resources.records.push(
    saved({ occurred_on: "2024-03-01", merchant_display_name: "Outside range" }),
    saved({
      occurred_on: "2024-02-29",
      direction: "inflow",
      transaction_kind: "income",
      source_name: "Other direction",
    }),
  );
  await page.getByRole("button", { name: "Refresh categories", exact: true }).click();
  await page
    .locator(".transaction-breadcrumb")
    .getByRole("link", { name: "History", exact: true })
    .click();
  await expect(page.getByRole("button", { name: "Load more", exact: true })).toBeEnabled();
  await openHistoryFilters(page);
  await expect(checklistOption(page, "Category", "Ordinary, Inactive")).toHaveCount(1);
  const before = resources.reads.history;
  await openHistoryFilters(page);
  await page.getByLabel("From date", { exact: true }).fill("2024-02-29");
  await page.getByLabel("To date", { exact: true }).fill("2024-02-29");
  await openHistoryFilters(page);
  await page.getByLabel("Direction", { exact: true }).selectOption("outflow");
  await chooseInChecklist(page, "Category", [categoryId]);
  expect(resources.reads.history === before).toBe(true);
  const apply = page.getByRole("button", { name: "Apply filters", exact: true });
  await apply.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator(".history-result-status")).toContainText("50 matching transactions");
  await expect(
    page.viewportSize()!.width < 1024
      ? page.getByRole("button", { name: "Filter", exact: true })
      : apply,
  ).toBeFocused();
  await expect(page.getByText("$2.0001", { exact: true }).filter({ visible: true })).toHaveCount(
    50,
  );
  await expect(page.getByText("Outside range", { exact: true })).toHaveCount(0);
  await expect(page.getByText("Other direction", { exact: true })).toHaveCount(0);
  await openHistoryFilters(page);
  await page.getByLabel("Direction", { exact: true }).selectOption("inflow");
  await closeHistoryFilters(page);
  await page.getByRole("button", { name: "Load more", exact: true }).click();
  await expect(page.getByText("$2.0001", { exact: true }).filter({ visible: true })).toHaveCount(
    55,
  );
  const next = new URL(resources.historyPaths.at(-1)!, "https://synthetic.invalid");
  expect(
    next.searchParams.get("direction") === "outflow" && !!next.searchParams.get("cursor"),
  ).toBe(true);
  await expect(page.getByRole("button", { name: "Load more", exact: true })).toHaveAttribute(
    "aria-disabled",
    "true",
  );
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(page.locator(".history-result-status")).toContainText("50 matching transactions");
  await openHistoryFilters(page);
  await expect(page.getByLabel("Direction", { exact: true })).toHaveValue("inflow");
  expect(
    new URL(resources.historyPaths.at(-1)!, "https://synthetic.invalid").searchParams.get(
      "direction",
    ) === "outflow",
  ).toBe(true);
  await openHistoryFilters(page);
  await page.getByLabel("Direction", { exact: true }).selectOption("outflow");
  await chooseInChecklist(page, "Category", [fallbackId]);
  await apply.click();
  await expect(page.locator(".filter-chips")).toContainText("Unclassified");
  await expect(page.locator(".history-result-status")).toContainText("50 matching transactions");
  expect(
    new URL(resources.historyPaths.at(-1)!, "https://synthetic.invalid").searchParams.get(
      "category_id",
    ) === fallbackId,
  ).toBe(true);
  await openHistoryFilters(page);
  const validReads = resources.reads.history;
  await openHistoryFilters(page);
  await page.getByLabel("From date", { exact: true }).fill("2024-03-01");
  await apply.click();
  await expect(page.getByLabel("To date", { exact: true })).toBeFocused();
  await expect(page.getByLabel("To date", { exact: true })).toHaveAttribute(
    "aria-describedby",
    /history-date_to-error/,
  );
  expect(resources.reads.history === validReads).toBe(true);
  await expect(page.getByText("$2.0001", { exact: true }).filter({ visible: true })).toHaveCount(
    50,
  );
  const clear = page.getByRole("button", { name: "Clear filters", exact: true });
  await clear.click();
  await expect(page.getByLabel("From date", { exact: true })).toHaveValue("");
  await expect(page.getByLabel("Direction", { exact: true })).toHaveValue("");
  await expect(clear).toBeFocused();
  await expect(page.getByRole("list", { name: "Applied filters" })).toHaveCount(0);
  await expect(page.locator(".history-result-status")).toHaveCount(0);
  await expect(page).toHaveURL("/transactions");
  await expect(page.locator(".history-day li")).toHaveCount(50);
  expect(
    Object.fromEntries(
      new URL(resources.historyPaths.at(-1)!, "https://synthetic.invalid").searchParams,
    ),
  ).toEqual({ status: "confirmed", limit: "50" });
  await openHistoryFilters(page);
  await page.getByLabel("From date", { exact: true }).fill("2099-01-01");
  await apply.click();
  await expect(page.getByText("Nothing matches these filters.", { exact: true })).toBeVisible();
  await financialValuesAbsentFromPersistence(page, [
    "2024-02-29",
    categoryId,
    fallbackId,
    next.searchParams.get("cursor")!,
  ]);
  // PEI-083 permits applied filters in the URL; storage and cursor protections still apply.
  expect(
    await page.evaluate(() =>
      [
        JSON.stringify(window.history.state),
        ...Object.values(window.localStorage),
        ...Object.values(window.sessionStorage),
      ].every((value) => !value.includes("2099-01-01")),
    ),
  ).toBe(true);
  expect(
    resources.writes.length === 0 &&
      resources.fixedList &&
      resources.bearerCorrect &&
      resources.cookies === 0,
  ).toBe(true);
  await expect(page).toHaveURL(
    `/transactions?date_from=2099-01-01&filter_ledger=${actor.ledgerId}`,
  );
});

test("confirmed save and void return to the applied history without changing its draft controls", async ({
  page,
  context,
}) => {
  const { resources } = await startCapture(page, context);
  resources.records.push(
    saved({ direction: "inflow", transaction_kind: "income", source_name: "Income history" }),
  );
  await page
    .locator(".transaction-breadcrumb")
    .getByRole("link", { name: "History", exact: true })
    .click();
  await openHistoryFilters(page);
  await page.getByLabel("Direction", { exact: true }).selectOption("inflow");
  await page.getByRole("button", { name: "Apply filters", exact: true }).click();
  await expect(page.locator(".history-result-status")).toContainText("1 matching transaction");
  await openHistoryFilters(page);
  await page.getByLabel("From date", { exact: true }).fill("2099-01-01");
  await closeHistoryFilters(page);
  await openNewTransaction(page);
  await enterPurchase(page);
  await page.getByLabel("Merchant", { exact: true }).fill("Excluded new purchase");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Back to history", exact: true }).click();
  await expect(page.locator(".history-result-status")).toContainText("1 matching transaction");
  await openHistoryFilters(page);
  await expect(page.getByLabel("From date", { exact: true })).toHaveValue("2099-01-01");
  await expect(page.getByText("Excluded new purchase", { exact: true })).toHaveCount(0);
  await closeHistoryFilters(page);
  await page.locator(".history-day .ui-list-leading a").first().click();
  await page.getByRole("button", { name: "Void transaction", exact: true }).click();
  await page
    .getByRole("dialog", { name: "Void this transaction?", exact: true })
    .getByRole("button", { name: "Void transaction", exact: true })
    .click();
  await expect(
    page.locator(".transaction-detail, .receipt-detail").getByText("Voided", { exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Back to history", exact: true }).click();
  await expect(page.getByText("Voided", { exact: true }).filter({ visible: true })).toBeVisible();
  await openHistoryFilters(page);
  await expect(page.getByLabel("From date", { exact: true })).toHaveValue("2099-01-01");
  expect(
    Object.fromEntries(
      new URL(resources.historyPaths.at(-1)!, "https://synthetic.invalid").searchParams,
    ),
  ).toEqual({ status: "confirmed", limit: "50", direction: "inflow" });
  expect(resources.writes.length === 2).toBe(true);
});

for (const failure of [false, true])
  test(`a newer applied filter suppresses a gated old history outcome (${failure ? "error" : "success"})`, async ({
    page,
    context,
  }) => {
    const { resources } = await startCapture(page, context);
    resources.records.push(
      saved({ merchant_display_name: "Old outflow" }),
      saved({ direction: "inflow", transaction_kind: "income", source_name: "Current inflow" }),
    );
    await page
      .locator(".transaction-breadcrumb")
      .getByRole("link", { name: "History", exact: true })
      .click();
    await expect(page.locator(".history-result-status")).toHaveCount(0);
    await expect(page.locator(".history-day li")).toHaveCount(2);
    const old = gate();
    resources.readGate = old;
    if (failure) resources.readFailure = { status: 401, code: "invalid_token" };
    try {
      const before = resources.reads.history;
      const finished = resources.reads.finished;
      await openHistoryFilters(page);
      await page.getByLabel("Direction", { exact: true }).selectOption("outflow");
      await page.getByRole("button", { name: "Apply filters", exact: true }).click();
      await expect.poll(() => resources.reads.history).toBe(before + 1);
      await expect(page.getByText("Old outflow", { exact: true })).toHaveCount(0);
      resources.readGate = undefined;
      await openHistoryFilters(page);
      await page.getByLabel("Direction", { exact: true }).selectOption("inflow");
      await page.getByRole("button", { name: "Apply filters", exact: true }).click();
      await expect(
        page.getByText("Current inflow", { exact: true }).filter({ visible: true }),
      ).toBeVisible();
      old.open();
      await expect.poll(() => resources.reads.finished).toBe(finished + 2);
      await expect(page.getByText("Old outflow", { exact: true })).toHaveCount(0);
      await expect(page.getByRole("main").getByRole("alert")).toHaveCount(0);
      await expect(page.getByLabel("Direction", { exact: true })).toHaveValue("inflow");
      await expect(page.getByRole("button", { name: "Load more", exact: true })).toHaveCount(0);
      await expect(
        page.viewportSize()!.width < 1024
          ? page.getByRole("button", { name: "Filter", exact: true })
          : page.getByRole("button", { name: "Apply filters", exact: true }),
      ).toBeFocused();
    } finally {
      old.open();
      resources.readGate = undefined;
    }
  });

test("history retains a selected category through a reference failure and explicit retry", async ({
  page,
  context,
}) => {
  const { resources } = await startCapture(page, context);
  resources.records.push(saved());
  const historyLink = page
    .locator(".transaction-breadcrumb")
    .getByRole("link", { name: "History", exact: true });
  const filters = page.getByRole("form", { name: "Filter transaction history", exact: true });
  await historyLink.click();
  await openHistoryFilters(page);
  await expect(filters).toBeVisible();
  await expect(page.locator(".history-result-status")).toHaveCount(0);
  await expect(page.locator(".history-day li")).toHaveCount(1);
  await chooseInChecklist(filters, "Category", [categoryId]);
  await expect(checklistValue(filters, "Category", categoryId)).toBeChecked();
  await filters.getByRole("button", { name: "Apply filters", exact: true }).click();
  await expect(page.locator(".history-result-status")).toContainText("1 matching transaction");
  await closeHistoryFilters(page);
  await openNewTransaction(page);
  resources.categoriesStatus = 503;
  await page.getByRole("button", { name: "Refresh categories", exact: true }).click();
  await expect(page.getByText(/Couldn’t load categories/)).toBeVisible();
  await historyLink.click();
  await openHistoryFilters(page);
  await expect(filters).toBeVisible();
  const categoryButton = filters.getByRole("button", { name: /^Category / });
  await expect(categoryButton).toHaveAttribute("aria-disabled", "true");
  await expect(checklistValue(filters, "Category", categoryId)).toBeChecked();
  await expect(page.locator(".filter-chips")).toContainText("Ordinary");
  await openHistoryFilters(page);
  await page.getByLabel("From date", { exact: true }).fill("2026-10-08");
  await page.getByRole("button", { name: "Apply filters", exact: true }).click();
  await expect(page.locator(".history-result-status")).toContainText("1 matching transaction");
  expect(
    Object.fromEntries(
      new URL(resources.historyPaths.at(-1)!, "https://synthetic.invalid").searchParams,
    ),
  ).toEqual({ status: "confirmed", limit: "50", date_from: "2026-10-08", category_id: categoryId });
  await openHistoryFilters(page);
  resources.categoriesStatus = 200;
  const retry = page.getByRole("button", { name: "Retry categories", exact: true });
  await expect(retry).toBeEnabled();
  await retry.click();
  await expect(categoryButton).not.toHaveAttribute("aria-disabled");
  await expect(checklistValue(filters, "Category", categoryId)).toBeChecked();
  expect(resources.writes.length === 0).toBe(true);
});

test("initial voided Edit offers keyboard-reachable read-only Detail without a mutation", async ({
  page,
  context,
}) => {
  const { resources } = await startCapture(page, context);
  const record = saved({ status: "voided" });
  resources.records.push(record);
  await page.goto(`/transactions/${record.id}/edit`);
  await expect(page.getByRole("status", { name: "Edit unavailable" })).toBeFocused();
  await expect(page.getByRole("form", { name: "Manual transaction" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Save", exact: true })).toHaveCount(0);
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("link", { name: "View read-only detail", exact: true }),
  ).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(
    page.locator(".transaction-detail, .receipt-detail").getByText("Voided", { exact: true }),
  ).toBeVisible();
  expect(resources.writes.length === 0).toBe(true);
});

test("initial Edit read recovery is explicit, focused and keyboard operable without writes", async ({
  page,
  context,
}) => {
  const { resources } = await startCapture(page, context);
  const record = saved();
  resources.records.push(record);
  resources.readFailure = { status: 503, code: "transaction_unavailable" };
  await page.goto(`/transactions/${record.id}/edit`);
  const error = page.getByRole("alert", { name: "Edit unavailable" });
  const retry = page.getByRole("button", { name: "Retry loading transaction", exact: true });
  await expect(error).toBeFocused();
  await expect(retry).toBeDisabled();
  await expect(retry).toBeEnabled();
  expect(
    resources.reads.detail === 1 &&
      resources.writes.length === 0 &&
      !(await error.textContent())?.includes("financial-private-error-sentinel"),
  ).toBe(true);
  resources.readFailure = { status: 500, code: "internal_error" };
  await page.keyboard.press("Tab");
  await expect(retry).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(error).toBeFocused();
  expect(resources.reads.detail === 2 && resources.writes.length === 0).toBe(true);
  await page.keyboard.press("Tab");
  await expect(retry).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByLabel("Merchant", { exact: true })).toHaveValue("Synthetic merchant");
  expect(resources.reads.detail === 3 && resources.writes.length === 0).toBe(true);
});

test("route changes focus the page heading once and confirmed void uses that heading", async ({
  page,
  context,
}) => {
  const { resources } = await startCapture(page, context);
  await expect(page.getByRole("heading", { name: "New transaction", exact: true })).toBeFocused();
  await enterPurchase(page);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeFocused();
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Edit transaction", exact: true })).toBeFocused();
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeFocused();
  const refresh = page.getByRole("button", { name: "Refresh", exact: true });
  await expect(refresh).toBeEnabled();
  const reads = resources.reads.history;
  const pending = gate();
  resources.readGate = pending;
  // A navigation link outside History keeps focus while the list refreshes.
  const navigation = receiptsLink(page);
  try {
    await refresh.click();
    await expect.poll(() => resources.reads.history).toBe(reads + 1);
    await navigation.focus();
    pending.open();
    await expect(refresh).toBeEnabled();
    await expect(navigation).toBeFocused();
  } finally {
    pending.open();
    resources.readGate = undefined;
  }
  await page.locator(".history-day .ui-list-leading a").first().click();
  const heading = detailHeading(page);
  await expect(heading).toBeFocused();
  await page.getByRole("button", { name: "Void transaction", exact: true }).click();
  await page
    .getByRole("dialog", { name: "Void this transaction?", exact: true })
    .getByRole("button", { name: "Void transaction", exact: true })
    .click();
  await expect(
    page.locator(".transaction-detail, .receipt-detail").getByText("Voided", { exact: true }),
  ).toBeVisible();
  await expect(heading).toBeFocused();
});

test("purchase create, metadata and split edits, void and retained history work with exact strings", async ({
  page,
  context,
}) => {
  const { auth, resources } = await startCapture(page, context);
  const errors = observeErrors(page, () => [...auth.issuedTokens, privateNote]);
  await enterPurchase(page, "0.3000");
  await moreDetails(page);
  await page.getByLabel("Notes", { exact: true }).fill(privateNote);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(
    resources.writes.length === 1 &&
      resources.writes[0].json?.amount === "0.3000" &&
      JSON.stringify(resources.writes[0].json?.allocations) ===
        JSON.stringify([{ category_id: categoryId, amount: "0.3000" }]),
  ).toBe(true);
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await moreDetails(page);
  await page.getByLabel("Notes", { exact: true }).fill(`${privateNote}-edited`);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(
    resources.writes.length === 2 &&
      JSON.stringify(resources.writes[1].json) ===
        JSON.stringify({ notes: `${privateNote}-edited` }),
  ).toBe(true);
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await page.getByRole("button", { name: "Split", exact: true }).click();
  await page.getByLabel("Allocation amount 1", { exact: true }).fill("0.1");
  await page.getByRole("button", { name: "Put the rest in Unclassified", exact: true }).click();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(
    resources.writes.length === 3 &&
      (resources.writes[2].json?.allocations as unknown[]).length === 2,
  ).toBe(true);
  await page.getByRole("button", { name: "Void transaction", exact: true }).click();
  await expect(
    page.getByRole("dialog").getByRole("button", { name: "Cancel", exact: true }),
  ).toBeFocused();
  await page
    .getByRole("dialog", { name: "Void this transaction?", exact: true })
    .getByRole("button", { name: "Void transaction", exact: true })
    .click();
  await expect(
    page.locator(".transaction-detail, .receipt-detail").getByText("Voided", { exact: true }),
  ).toBeVisible();
  expect(
    resources.writes.length === 4 &&
      resources.writes[3].json === undefined &&
      resources.records[0].notes === `${privateNote}-edited`,
  ).toBe(true);
  await financialValuesAbsentFromPersistence(page, [privateNote]);
  await page.getByRole("link", { name: "Back to history", exact: true }).click();
  await expect(page.getByText("Voided", { exact: true }).filter({ visible: true })).toBeVisible();
  expect(
    resources.bearerCorrect &&
      resources.cookies === 0 &&
      resources.fixedList &&
      errors.page + errors.csp === 0 &&
      !errors.sensitive,
  ).toBe(true);
});

test("maximum exact money, compatible kinds, zero and nullable timestamp are deliberate", async ({
  page,
  context,
}) => {
  const { resources } = await startCapture(page, context);
  await enterPurchase(page, "999999999999999.9999");
  await moreDetails(page);
  await page.getByLabel("Exact time", { exact: true }).fill("2026-10-08T07:00:00.123456-05:00");
  await page.getByLabel("Source", { exact: true }).fill("Secondary kept");
  await page.getByLabel("Payment method", { exact: true }).selectOption(cardId);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(
    resources.writes[0].json?.amount === "999999999999999.9999" &&
      resources.writes[0].json?.occurred_at === "2026-10-08T12:00:00.123456Z",
  ).toBe(true);
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await moreDetails(page);
  await expect(page.getByLabel("Exact time", { exact: true })).toHaveValue(
    "2026-10-08T12:00:00.123456Z",
  );
  await page.getByLabel("Exact time", { exact: true }).fill("");
  await page.getByLabel("Payment method", { exact: true }).selectOption(cashId);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(
    resources.writes[1].json?.occurred_at === null &&
      resources.writes[1].json?.payment_method_id === cashId &&
      !Object.hasOwn(resources.writes[1].json!, "allocations"),
  ).toBe(true);
  for (const kind of ["income", "refund", "reimbursement", "transfer", "adjustment"]) {
    await openNewTransaction(page);
    await page.getByLabel("In", { exact: true }).check();
    await moreDetails(page);
    await page.getByLabel("Kind", { exact: true }).selectOption(kind);
    await page.getByLabel("Amount", { exact: true }).fill("0");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
    const json = resources.writes.at(-1)!.json!;
    expect(
      json.amount === "0.0000" &&
        json.transaction_kind === kind &&
        Array.isArray(json.allocations) &&
        json.allocations.length === 0 &&
        json.payment_method_id === null &&
        json.occurred_at === null,
    ).toBe(true);
  }
});

test("invalid direction preserves text and linked error summary focuses the right advanced field", async ({
  page,
  context,
}) => {
  const { resources } = await startCapture(page, context);
  await enterPurchase(page);
  await page.getByLabel("Merchant", { exact: true }).fill("Merchant kept");
  await moreDetails(page);
  await page.getByLabel("Source", { exact: true }).fill("Source kept");
  await page.getByLabel("Exact time", { exact: true }).fill("2026-10-08T00:00:00");
  await page.getByLabel("In", { exact: true }).check();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("alert", { name: "Review transaction", exact: true })).toBeFocused();
  expect(resources.writes.length === 0).toBe(true);
  await page
    .getByRole("alert", { name: "Review transaction", exact: true })
    .getByRole("link", { name: /^Exact time:/ })
    .click();
  await expect(page.getByLabel("Exact time", { exact: true })).toBeFocused();
  await expect(page.getByLabel("Merchant", { exact: true })).toHaveValue("Merchant kept");
  await expect(page.getByLabel("Source", { exact: true })).toHaveValue("Source kept");
  await page.getByLabel("Exact time", { exact: true }).fill("");
  await page.getByLabel("Kind", { exact: true }).selectOption("income");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
});

test("Category initial/refresh failures and optional method failure recover without clearing the draft", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  const resources = await financialResources(context, auth);
  resources.categoriesStatus = 503;
  resources.methodsStatus = 503;
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("heading", { name: "Today", level: 1 })).toBeVisible();
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  await openNewTransaction(page);
  await page.getByLabel("Amount", { exact: true }).fill("2");
  await moreDetails(page);
  await page.getByLabel("Notes", { exact: true }).fill(privateNote);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("alert", { name: "Review transaction", exact: true })).toBeVisible();
  expect(resources.writes.length === 0).toBe(true);
  resources.categoriesStatus = 200;
  resources.methods = [];
  await expect(page.getByRole("button", { name: "Retry categories", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "Retry categories", exact: true }).click();
  await page.getByLabel("Category", { exact: true }).selectOption(categoryId);
  resources.categoriesStatus = 503;
  await page.getByRole("button", { name: "Refresh categories", exact: true }).click();
  await expect(page.getByText(/Couldn’t load categories/)).toBeVisible();
  await expect(page.getByLabel("Notes", { exact: true })).toHaveValue(privateNote);
  resources.categoriesStatus = 200;
  resources.methodsStatus = 200;
  await expect(page.getByRole("button", { name: "Retry categories", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "Retry categories", exact: true }).click();
  await page.getByRole("button", { name: "Retry payment methods", exact: true }).click();
  await expect(
    page.getByText("No saved payment methods. That’s fine, it’s optional.", { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(
    resources.writes.length === 1 && resources.writes[0].json?.payment_method_id === null,
  ).toBe(true);
});

for (const failure of ["abort", "malformed", "500", "503"])
  test(`uncertain create keeps its exact draft across every inspection action (${failure})`, async ({
    page,
    context,
  }) => {
    const { resources } = await startCapture(page, context);
    const errors = observeErrors(page, () => [privateNote]);
    resources.records.push(...Array.from({ length: 55 }, () => saved({ notes: null })));
    await enterPurchase(page, "2.0001");
    await moreDetails(page);
    await page.getByLabel("Notes", { exact: true }).fill(privateNote);
    resources.failure =
      failure === "abort"
        ? { abort: true }
        : failure === "malformed"
          ? { malformed: true }
          : {
              status: Number(failure),
              code: failure === "503" ? "transaction_unavailable" : "internal_error",
            };
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByText(/The save may have gone through/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Save", exact: true })).toBeDisabled();
    const submittedSummary = page
      .locator("summary")
      .filter({ hasText: /^Submitted draft values$/ });
    const submittedValues = submittedSummary.locator("..");
    await expect(submittedSummary).toBeVisible();
    expect(
      await submittedSummary.evaluate((element) => {
        const target = element.getBoundingClientRect();
        return target.height >= 44 && target.width >= 44;
      }),
    ).toBe(true);
    await expect(submittedValues).not.toHaveAttribute("open");
    await submittedSummary.focus();
    await page.keyboard.press("Enter");
    await expect(submittedValues).toHaveAttribute("open", "");
    await expect(submittedSummary).toBeFocused();
    await page.keyboard.press("Space");
    await expect(submittedValues).not.toHaveAttribute("open");
    await expect(page.getByRole("button", { name: "Save", exact: true })).toBeDisabled();
    expect(resources.writes.length === 1).toBe(true);
    // This fixture commits before losing the acknowledgement; only a later GET exposes that saved row.
    expect(resources.records).toHaveLength(56);
    const committed = resources.records.at(-1)!;
    expect(committed.status).toBe("confirmed");
    expect(committed.amount).toBe("2.0001");
    await page.getByRole("link", { name: "View history", exact: true }).click();
    await page.getByRole("button", { name: "Load more", exact: true }).click();
    await expect(page.locator(".history-result-status")).toHaveCount(0);
    const historyRows = page.locator(".history-day li");
    await expect(historyRows).toHaveCount(56);
    expect(
      await historyRows
        .getByRole("link")
        .evaluateAll((links) => links.map((link) => link.getAttribute("href")).sort()),
    ).toEqual(resources.records.map((row) => `/transactions/${row.id}`).sort());
    await expect(historyRows.locator(`a[href='/transactions/${committed.id}']`)).toHaveCount(1);
    await expect(historyRows.getByText("$2.0001", { exact: true })).toHaveCount(1);
    await expect(page.getByRole("button", { name: "Load more", exact: true })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    await page.getByRole("button", { name: "Refresh", exact: true }).click();
    await expect(page.locator(".history-result-status")).toHaveCount(0);
    await expect(page.locator(".history-day li")).toHaveCount(50);
    const visibleLink = page.locator(".history-day .ui-list-leading a").first();
    await visibleLink.click();
    await expect(detailHeading(page)).toBeVisible();
    await closeDetailPanel(page);
    await page.getByRole("link", { name: "Resume draft", exact: true }).click();
    await moreDetails(page);
    await expect(page.getByLabel("Amount", { exact: true })).toHaveValue("2.0001");
    await expect(page.getByLabel("Notes", { exact: true })).toHaveValue(privateNote);
    expect(resources.writes.length === 1).toBe(true);
    await financialValuesAbsentFromPersistence(page, [privateNote, "page_50"]);
    await page.getByRole("button", { name: "Save as another transaction", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByRole("button", { name: "Cancel", exact: true })).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(
      dialog.getByRole("button", { name: "Save as another transaction", exact: true }),
    ).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(dialog.getByRole("button", { name: "Cancel", exact: true })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(
      page.getByRole("button", { name: "Save as another transaction", exact: true }),
    ).toBeFocused();
    expect(resources.writes.length === 1).toBe(true);
    await page.getByRole("button", { name: "Save as another transaction", exact: true }).click();
    await dialog.getByRole("button", { name: "Save as another transaction", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
    expect(
      resources.writes.length === 2 && errors.page + errors.csp === 0 && !errors.sensitive,
    ).toBe(true);
  });

test("pending save can finish after navigation without pulling the user back", async ({
  page,
  context,
}) => {
  const { resources } = await startCapture(page, context);
  const pending = gate();
  resources.writeGate = pending;
  try {
    await enterPurchase(page);
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect.poll(() => resources.writes.length).toBe(1);
    await page
      .locator(".transaction-breadcrumb")
      .getByRole("link", { name: "History", exact: true })
      .click();
    await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
    pending.open();
    await expect(page.getByRole("link", { name: "Resume draft", exact: true })).toHaveCount(0);
    await expect(page).toHaveURL("/transactions");
    expect(resources.writes.length === 1).toBe(true);
  } finally {
    pending.open();
  }
});

test("two-tab logout and account replacement purge a pending financial draft before a late response", async ({
  page,
  context,
}) => {
  const { auth, backend, resources } = await startCapture(page, context);
  const other = await context.newPage();
  const pending = gate();
  resources.writeGate = pending;
  const replacement = {
    ...actor,
    id: "00000000-0000-4000-8000-000000000003",
    ledgerId: "00000000-0000-4000-8000-000000000004",
    ledgerName: "Replacement ledger",
  };
  try {
    await enterPurchase(page);
    await moreDetails(page);
    await page.getByLabel("Notes", { exact: true }).fill(privateNote);
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect.poll(() => resources.writes.length).toBe(1);
    await other.goto("/");
    await expect(other.locator(".top-bar-ledger")).toBeVisible();
    await signOutFromAccount(other);
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
    await assertPrivateValuesAbsent(page, [privateNote, actor.ledgerName]);
    auth.who = replacement;
    backend.who = replacement;
    await login(other, replacement);
    await expect(other.locator(".top-bar-ledger")).toContainText(replacement.ledgerName);
    pending.open();
    await expect(page.locator(".top-bar-ledger")).toContainText(replacement.ledgerName);
    await assertPrivateValuesAbsent(page, [privateNote, actor.ledgerName]);
    expect(resources.writes.length === 1).toBe(true);
  } finally {
    pending.open();
    await other.close();
  }
});

test("direct routes stay neutral, scoped requests use no-store, and only visible history is accessible at all widths", async ({
  page,
  context,
}) => {
  await context.addInitScript(() => {
    const original = window.fetch;
    const checks = { calls: 0, safe: true };
    Object.defineProperty(window, "pei025WireChecks", { value: checks });
    window.fetch = (...args) => {
      if (String(args[0]).includes("/api/v1/ledgers/")) {
        checks.calls += 1;
        checks.safe &&=
          args[1]?.cache === "no-store" &&
          args[1]?.credentials === "omit" &&
          args[1]?.referrerPolicy === "no-referrer";
      }
      return original(...args);
    };
  });
  const { auth, resources } = await startCapture(page, context);
  const errors = observeErrors(page, () => [...auth.issuedTokens, privateNote]);
  resources.records.push(
    saved({
      merchant_display_name: "A".repeat(255),
      amount: "999999999999999.9999",
      payment_method_id: cardId,
      notes: privateNote,
    }),
  );
  await page
    .locator(".transaction-breadcrumb")
    .getByRole("link", { name: "History", exact: true })
    .click();
  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const width of [320, 360, 768, 1000, 1440, 1536]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(page.locator(".history-days")).toBeVisible();
    expect(await page.getByRole("link", { name: "A".repeat(255), exact: true }).count()).toBe(1);
    await expect(
      page.getByText("$999,999,999,999,999.9999", { exact: true }).filter({ visible: true }),
    ).toHaveCount(1);
    await expect(
      page
        .getByText("Card, Everyday ••1234, Synthetic bank", { exact: true })
        .filter({ visible: true }),
    ).toHaveCount(1);
    const dimensions = await page.evaluate(() => ({
      content: document.documentElement.scrollWidth,
      viewport: window.innerWidth,
    }));
    expect(dimensions.content, `History must fit the ${width}px viewport`).toBeLessThanOrEqual(
      dimensions.viewport,
    );
    expect(
      dimensions.content,
      "Mobile overflow must not widen the layout viewport",
    ).toBeLessThanOrEqual(width);
    const filters = page.getByRole("form", { name: "Filter transaction history", exact: true });
    if (width < 1024) {
      await expect(filters).toHaveCount(0);
      await expect(page.getByRole("combobox", { name: "Direction", exact: true })).toHaveCount(0);
    } else await expect(filters).toBeVisible();
  }
  const id = resources.records[0].id;
  for (const path of [
    "/transactions",
    "/transactions/new",
    `/transactions/${id}`,
    `/transactions/${id}/edit`,
  ]) {
    const response = await page.request.get(path);
    const html = await response.text();
    const policy = response.headers()["content-security-policy"] ?? "";
    expect(
      response.status() === 200 &&
        !html.includes(privateNote) &&
        !html.includes(actor.ledgerName) &&
        policy.includes("'nonce-") &&
        !policy.includes("unsafe-eval") &&
        !policy.includes("unsafe-inline"),
    ).toBe(true);
    const rsc = await page.request.get(path, { headers: { RSC: "1" } });
    expect(!(await rsc.text()).includes(privateNote)).toBe(true);
  }
  expect(
    await page.evaluate(() => {
      const checks = (window as unknown as { pei025WireChecks: { calls: number; safe: boolean } })
        .pei025WireChecks;
      return checks.calls > 0 && checks.safe;
    }),
  ).toBe(true);
  await financialValuesAbsentFromPersistence(page, [privateNote, "page_50"]);
  expect(
    await page.evaluate(
      async () =>
        (await caches.keys()).length === 0 &&
        (await indexedDB.databases()).length === 0 &&
        (await navigator.serviceWorker.getRegistrations()).length === 0,
    ),
  ).toBe(true);
  expect(errors.page + errors.csp === 0 && !errors.sensitive).toBe(true);
});

test("inactive references preserve history and an ordinary complete set works without fallback", async ({
  page,
  context,
}) => {
  const { resources } = await startCapture(page, context);
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  await expect(page).toHaveURL("/transactions");
  const record = saved({ payment_method_id: cardId });
  resources.records.push(record);
  resources.categories[0].is_active = false;
  resources.methods.find((row) => row.id === cardId)!.active = false;
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await page.locator(".history-day .ui-list-leading a").first().click();
  // The current dictionary is explicitly refreshed by a full document entry.
  await expect(detailHeading(page)).toBeVisible();
  await page.goto(`/transactions/${record.id}`);
  await expect(page.getByText("Ordinary, Inactive", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await expect(page.getByLabel("Allocation amount 1", { exact: true })).toHaveAttribute(
    "readonly",
    "",
  );
  await moreDetails(page);
  expect(
    await page
      .getByLabel("Payment method", { exact: true })
      .evaluate((element) =>
        (element as HTMLSelectElement).selectedOptions[0].textContent?.includes("Inactive"),
      ),
  ).toBe(true);
  await moreDetails(page);
  await page.getByLabel("Notes", { exact: true }).fill("Metadata only");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(JSON.stringify(resources.writes.at(-1)!.json) === '{"notes":"Metadata only"}').toBe(true);
  resources.categories[0].is_active = true;
  resources.categories = resources.categories.filter((row) => !row.is_system);
  await openNewTransaction(page);
  await page.getByRole("button", { name: "Refresh categories", exact: true }).click();
  await expect(
    page.getByText("Unclassified is missing from this ledger. Ask the ledger owner to check it.", {
      exact: true,
    }),
  ).toBeVisible();
  await enterPurchase(page);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
});

test("viewer deep link requires an explicit ledger choice and cannot open mutations", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  const resources = await financialResources(context, auth);
  const record = saved();
  resources.records.push(record);
  await context.route("**/api/v1/me", (route) =>
    route.fulfill({
      headers: { "cache-control": "no-store" },
      json: {
        ...me(),
        ledgers: [
          { ...me().ledgers[0], role: "viewer" },
          {
            ...me().ledgers[0],
            id: "00000000-0000-4000-8000-000000000099",
            name: "Other ledger",
            role: "owner",
          },
        ],
      },
    }),
  );
  await page.goto("/login");
  await login(page);
  await expect(page).toHaveURL("/");
  await page.goto(`/transactions/${record.id}`);
  await expect(page.getByRole("list", { name: "Ledgers" })).toBeVisible();
  expect(resources.reads.detail === 0).toBe(true);
  await page.getByRole("button", { name: `Open ledger: ${actor.ledgerName}`, exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(await page.getByRole("button", { name: "Void transaction", exact: true }).count()).toBe(0);
  expect(await page.getByRole("link", { name: "Edit transaction", exact: true }).count()).toBe(0);
  await page.goto(`/transactions/${record.id}/edit`);
  await page.getByRole("button", { name: `Open ledger: ${actor.ledgerName}`, exact: true }).click();
  await expect(page.getByText("This ledger is read-only.", { exact: true })).toBeVisible();
  await page.goto("/transactions/new");
  await page.getByRole("button", { name: `Open ledger: ${actor.ledgerName}`, exact: true }).click();
  await expect(page.getByText("This ledger is read-only.", { exact: true })).toBeVisible();
  expect(resources.writes.length === 0).toBe(true);
});

test("real SDK rotation preserves the continuously mounted financial draft", async ({
  page,
  context,
}) => {
  await page.clock.install();
  const { auth, resources } = await startCapture(
    page,
    context,
    Math.floor(Date.now() / 1000) + 180,
  );
  await enterPurchase(page);
  await moreDetails(page);
  await page.getByLabel("Notes", { exact: true }).fill(privateNote);
  const form = await page.getByRole("form", { name: "Manual transaction" }).elementHandle();
  const oldToken = auth.token;
  auth.who = { ...actor, expiresAt: Math.floor(Date.now() / 1000) + 3600 };
  await page.clock.runFor(90_001);
  await expect.poll(() => auth.calls.refresh > 0 && auth.token !== oldToken).toBe(true);
  expect(await form!.evaluate((element) => element.isConnected)).toBe(true);
  await expect(page.getByLabel("Notes", { exact: true })).toHaveValue(privateNote);
  expect(resources.writes.length === 0 && auth.calls.login === 1).toBe(true);
});

test("expired refresh outage hides financial values then restores the same draft after verification", async ({
  page,
  context,
}) => {
  await page.clock.install();
  const { auth, resources } = await startCapture(
    page,
    context,
    Math.floor(Date.now() / 1000) + 180,
  );
  await enterPurchase(page);
  await moreDetails(page);
  await page.getByLabel("Notes", { exact: true }).fill(privateNote);
  auth.refreshStatus = 503;
  await page.clock.runFor(90_001);
  await expect.poll(() => auth.calls.refresh > 0).toBe(true);
  await page.clock.runFor(100_000);
  await expect(page.getByRole("main").getByRole("alert")).toContainText(
    "Sign-in isn’t available right now",
  );
  await assertPrivateValuesAbsent(page, [privateNote]);
  auth.refreshStatus = 200;
  auth.who = { ...actor, expiresAt: Math.floor(Date.now() / 1000) + 3600 };
  await page.clock.runFor(30_000);
  await expect(page.getByRole("button", { name: "Retry", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await moreDetails(page);
  await expect(page.getByLabel("Notes", { exact: true })).toHaveValue(privateNote);
  expect(resources.writes.length === 0 && auth.calls.login === 1).toBe(true);
});

test("unsupported exact-integer browsers show a fixed message and cannot dispatch financial writes", async ({
  page,
  context,
}) => {
  await context.addInitScript(() => {
    Object.defineProperty(window, "BigInt", { value: undefined });
  });
  const auth = await provider(context);
  await mockMe(context, auth);
  const resources = await financialResources(context, auth);
  await page.goto("/transactions/new");
  await expect(
    page.getByText(
      "This browser does not support exact money entry. Use a browser with BigInt support.",
      { exact: true },
    ),
  ).toBeVisible();
  expect(resources.writes.length === 0).toBe(true);
});

test("stale gated history cannot replace a newer same-ledger page or draft", async ({
  page,
  context,
}) => {
  const { resources } = await startCapture(page, context);
  await enterPurchase(page);
  await moreDetails(page);
  await page.getByLabel("Notes", { exact: true }).fill(privateNote);
  resources.records.push(saved({ merchant_display_name: "Old financial counterparty" }));
  const old = gate();
  resources.readGate = old;
  const beforeHistory = resources.reads.history;
  try {
    await page
      .locator(".transaction-breadcrumb")
      .getByRole("link", { name: "History", exact: true })
      .click();
    await expect.poll(() => resources.reads.history).toBe(beforeHistory + 1);
    await page.getByRole("link", { name: "Resume draft", exact: true }).click();
    await expect(page.getByRole("form", { name: "Manual transaction" })).toBeVisible();
    resources.readGate = undefined;
    resources.records.splice(0, 1, saved({ merchant_display_name: "New financial counterparty" }));
    await page
      .locator(".transaction-breadcrumb")
      .getByRole("link", { name: "History", exact: true })
      .click();
    await expect(
      page.getByText("New financial counterparty", { exact: false }).filter({ visible: true }),
    ).toBeVisible();
    old.open();
    expect(await page.getByText("Old financial counterparty", { exact: false }).count()).toBe(0);
    await page.getByRole("link", { name: "Resume draft", exact: true }).click();
    await moreDetails(page);
    await expect(page.getByLabel("Notes", { exact: true })).toHaveValue(privateNote);
    expect(resources.writes.length === 0).toBe(true);
  } finally {
    old.open();
  }
});

test("403 preserves a disabled draft, while malicious error text never becomes explanation", async ({
  page,
  context,
}) => {
  const { resources } = await startCapture(page, context);
  const errors = observeErrors(page, () => [privateNote]);
  await enterPurchase(page);
  await moreDetails(page);
  await page.getByLabel("Notes", { exact: true }).fill(privateNote);
  resources.failure = { status: 403, code: "insufficient_ledger_role" };
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(
    page.getByText(
      "This ledger is read-only. Your draft is kept so you can review or discard it.",
      { exact: true },
    ),
  ).toBeVisible();
  await expect(page.getByLabel("Notes", { exact: true })).toHaveValue(privateNote);
  await expect(page.getByRole("button", { name: "Save", exact: true })).toBeDisabled();
  expect(await page.getByText("financial-private-error-sentinel", { exact: false }).count()).toBe(
    0,
  );
  expect(resources.writes.length === 1 && resources.records.length === 0 && !errors.sensitive).toBe(
    true,
  );
});

for (const outcome of ["resource401", "scope404"])
  test(`resource authorization loss closes all private presentation (${outcome})`, async ({
    page,
    context,
  }) => {
    const { auth, resources } = await startCapture(page, context);
    await enterPurchase(page);
    await moreDetails(page);
    await page.getByLabel("Notes", { exact: true }).fill(privateNote);
    await page
      .locator(".transaction-breadcrumb")
      .getByRole("link", { name: "History", exact: true })
      .click();
    await openHistoryFilters(page);
    await page.getByLabel("From date", { exact: true }).fill("2024-02-29");
    await chooseInChecklist(page, "Category", [fallbackId]);
    await page.getByRole("button", { name: "Apply filters", exact: true }).click();
    await expect(page.getByText("Nothing matches these filters.", { exact: true })).toBeVisible();
    expect(new URL(page.url()).searchParams.get("date_from")).toBe("2024-02-29");
    expect(new URL(page.url()).searchParams.getAll("category_id")).toEqual([fallbackId]);
    await page.getByRole("link", { name: "Resume draft", exact: true }).click();
    if (outcome === "resource401") {
      resources.failure = { status: 401, code: "invalid_token" };
      await page.getByRole("button", { name: "Save", exact: true }).click();
    } else {
      resources.readFailure = { status: 404, code: "not_found" };
      await page
        .locator(".transaction-breadcrumb")
        .getByRole("link", { name: "History", exact: true })
        .click();
    }
    await expect(page.getByText(/Your data stays hidden until then/)).toBeVisible();
    await assertPrivateValuesAbsent(page, [
      privateNote,
      actor.ledgerName,
      actor.displayName,
      "2024-02-29",
    ]);
    expect(auth.calls.refresh === 0).toBe(true);
    await signOutFromAccount(page);
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
  });

test("restyled History preserves the scroll surface while appending and opens responsive Detail", async ({
  page,
  context,
}) => {
  const { resources } = await startCapture(page, context);
  resources.records.push(
    ...Array.from({ length: 55 }, (_, index) =>
      saved({ merchant_display_name: `Paper ledger ${index}`, amount: "2.0001" }),
    ),
  );
  resources.records[0].notes = "Synthetic detail line\n".repeat(80);
  await page
    .locator(".transaction-breadcrumb")
    .getByRole("link", { name: "History", exact: true })
    .click();
  const rows = page.locator(".history-day li");
  await expect(rows).toHaveCount(50);
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
  await expect(rows.locator(".ui-tag")).toHaveCount(0);
  await expect(rows.locator(".merchant-mark")).toHaveCount(50);
  for (const mark of await rows.locator(".merchant-mark").all())
    await expect(mark).toHaveAttribute("aria-hidden", "true");
  await expect(rows.getByRole("link").first()).toHaveAccessibleName(/^Paper ledger \d+$/);
  const first = rows.getByRole("link").first();
  const firstNode = await first.elementHandle();
  const more = page.getByRole("button", { name: "Load more", exact: true });
  await more.scrollIntoViewIfNeeded();
  await more.focus();
  const scroll = await page.evaluate(() => window.scrollY);
  const pending = gate();
  resources.readGate = pending;
  try {
    await more.click();
    await expect(more).toHaveAttribute("aria-busy", "true");
    await expect(rows).toHaveCount(50);
    await expect(more).toBeFocused();
    expect(await firstNode!.evaluate((element) => element.isConnected)).toBe(true);
    expect(await page.evaluate(() => window.scrollY)).toBeGreaterThanOrEqual(scroll - 4);
    pending.open();
    await expect(rows).toHaveCount(55);
    await expect(more).toHaveAttribute("aria-disabled", "true");
    await expect(more).toBeFocused();
    await expect(page.getByText("$2.0001", { exact: true })).toHaveCount(55);
  } finally {
    pending.open();
    resources.readGate = undefined;
  }
  const href = await first.getAttribute("href");
  await first.click();
  const detail = page.locator(".transaction-detail");
  if (page.viewportSize()!.width < 768) {
    // A phone keeps History beneath the receipt sheet, as the iPhone app does.
    const sheet = page.getByRole("dialog", { name: "Transaction detail", exact: true });
    await expect(sheet.locator(".receipt-amount")).toHaveText("$2.0001");
    await expect(rows).toHaveCount(55);
    await expect(sheet.getByRole("link", { name: "All details", exact: true })).toHaveAttribute(
      "href",
      href!,
    );
    await page.keyboard.press("Escape");
    await expect(sheet).toHaveCount(0);
    await expect(first).toBeFocused();
    expect(resources.writes).toHaveLength(0);
    return;
  }
  await expect(detail.locator(".detail-hero .money")).toHaveText("$2.0001");
  await expect(detail.getByText("Exact time (UTC)", { exact: true })).toHaveCount(0);
  if (page.viewportSize()!.width >= 1024) {
    const panel = page.getByRole("dialog", { name: "Transaction detail", exact: true });
    await expect(panel).toBeVisible();
    await expect(rows).toHaveCount(55);
    await expect(
      panel.getByRole("heading", { name: "Transaction detail", exact: true }),
    ).toHaveCount(0);
    const viewport = page.viewportSize()!;
    for (const action of [
      detail.getByRole("link", { name: "Edit transaction", exact: true }),
      detail.getByRole("button", { name: "Void transaction", exact: true }),
    ]) {
      const box = await action.boundingBox();
      expect(box && box.y >= 0 && box.y + box.height <= viewport.height).toBe(true);
    }
    expect(
      await detail
        .locator(".detail-scroll")
        .evaluate((element) => element.scrollHeight > element.clientHeight),
    ).toBe(true);
    await page.keyboard.press("Escape");
    await expect(first).toBeFocused();
    await expect(panel).toHaveCount(0);
    await page.goto(href!);
    await expect(detail.locator(".detail-hero .money")).toHaveText("$2.0001");
    await expect(page.getByRole("dialog", { name: "Transaction detail", exact: true })).toHaveCount(
      0,
    );
  } else {
    await expect(page).toHaveURL(href!);
    await expect(page.getByRole("dialog", { name: "Transaction detail", exact: true })).toHaveCount(
      0,
    );
  }
  expect(resources.writes).toHaveLength(0);
});

test("restyled entry keeps exact split balance, accessible errors and responsive Save actions", async ({
  page,
  context,
}) => {
  const { resources } = await startCapture(page, context);
  const form = page.getByRole("form", { name: "Manual transaction", exact: true });
  const more = form.locator(".more-details");
  await expect(form.getByRole("radio", { name: "Out", exact: true })).toBeChecked();
  await expect(more).not.toHaveAttribute("open");
  await expect(form.getByLabel("Currency", { exact: true })).toHaveValue("USD");
  await expect(form.getByLabel("Payment method", { exact: true })).toBeHidden();
  await form.getByRole("button", { name: "Save", exact: true }).click();
  const summary = form.getByRole("alert", { name: "Review transaction", exact: true });
  await expect(summary).toBeFocused();
  await summary.getByRole("link", { name: /^Amount:/ }).click();
  await expect(form.getByLabel("Amount", { exact: true })).toBeFocused();
  await enterPurchase(page, "54.7500");
  await form.getByRole("button", { name: "Split", exact: true }).click();
  await form.getByLabel("Allocation amount 1", { exact: true }).fill("40.0000");
  await expect(form.getByLabel("Allocation amount 1", { exact: true })).toHaveCSS(
    "font-size",
    "16px",
  );
  const balance = form.locator(".allocation-balance");
  await expect(balance).toHaveText("Allocated $40.00 of $54.75, $14.75 left");
  await form.getByRole("button", { name: "Save", exact: true }).click();
  expect(resources.writes).toHaveLength(0);
  await form.getByRole("button", { name: "Put the rest in Unclassified", exact: true }).click();
  await expect(balance).toHaveText("Balanced");
  await expect(form.getByLabel("Allocation amount 2", { exact: true })).toHaveValue("14.75");
  for (const width of [320, 390, 768, 1000, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
      width,
    );
    const actions = form.locator(".transaction-form-actions");
    await expect(actions).toHaveCSS("position", width < 1024 ? "fixed" : "static");
    for (const action of ["Save", "Discard"]) {
      const box = await actions.getByRole("button", { name: action, exact: true }).boundingBox();
      expect(box && box.height >= 44 && box.width >= 44).toBe(true);
    }
    if (width < 1024) {
      const box = await actions.boundingBox();
      await expect(page.locator(".tab-bar")).toHaveCount(0);
      expect(box && box.y >= 0 && Math.abs(box.y + box.height - 900) <= 1).toBe(true);
    }
  }
  await moreDetails(page);
  await form.getByLabel("Currency", { exact: true }).selectOption("");
  await more.locator("summary").click();
  await form.getByRole("button", { name: "Save", exact: true }).click();
  await expect(more).toHaveAttribute("open", "");
  await summary.getByRole("link", { name: /^Currency:/ }).click();
  await expect(form.getByLabel("Currency", { exact: true })).toBeFocused();
  expect(resources.writes).toHaveLength(0);
  await form.getByLabel("Currency", { exact: true }).selectOption("USD");
  await form.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(resources.writes).toHaveLength(1);
  expect(resources.writes[0].json?.amount).toBe("54.7500");
  expect(resources.writes[0].json?.allocations).toEqual([
    { category_id: categoryId, amount: "40.0000" },
    { category_id: fallbackId, amount: "14.7500" },
  ]);
});

test("History shows the month summary from the report on desktop", async ({ page, context }) => {
  test.skip(page.viewportSize()!.width < 1024, "History month summary is desktop-only");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await startCapture(page, context);
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  const summary = page.getByRole("region", { name: /summary$/ });
  for (const amount of ["$2,184.20", "+$4,539.90", "+$2,355.70"])
    await expect(summary.getByText(amount, { exact: true })).toHaveText(amount);
});

test("History survives an unavailable summary on desktop", async ({ page, context }) => {
  test.skip(page.viewportSize()!.width < 1024, "History month summary is desktop-only");
  const { resources } = await startCapture(page, context);
  resources.reportStatus = 500;
  resources.records.push(saved());
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  await expect(page.getByText("Couldn’t load this month’s totals", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Synthetic merchant", exact: true })).toBeVisible();
});

test("phone History keeps sticky day titles below the glass bar and collapses the large title on scroll", async ({
  page,
  context,
}) => {
  test.skip(page.viewportSize()!.width >= 1024, "phone only");
  await page.setViewportSize({ width: 320, height: 640 });
  const { resources } = await startCapture(page, context);
  resources.records.push(...Array.from({ length: 40 }, () => saved()));
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  await expect(page.locator(".history-day li")).toHaveCount(40);
  // Phone History leaves the month totals to Reports.
  await expect(page.locator(".instrument")).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  await page.evaluate(() => window.scrollTo(0, 400));
  const title = page.locator(".history-day h2").first();
  await expect
    .poll(async () => (await title.boundingBox())!.y)
    .toBeGreaterThanOrEqual(
      (await page.locator(".top-bar").boundingBox())!.y +
        (await page.locator(".top-bar").boundingBox())!.height,
    );
  if (await page.evaluate(() => CSS.supports("animation-timeline: scroll()")))
    await expect
      .poll(() =>
        page
          .locator(".top-bar-compact-title")
          .evaluate((node) => Number(getComputedStyle(node).opacity)),
      )
      .toBeGreaterThan(0.5);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.reload();
  await expect(page.locator(".history-day li")).toHaveCount(40);
  await page.evaluate(() => window.scrollTo(0, 400));
  await expect(page.locator(".top-bar-compact-title")).toHaveCSS("opacity", "0");
});

test("History Net stays visible without sideways navigation and preserves 34-digit amounts", async ({
  page,
  context,
}) => {
  // Phones keep History for finding payments; the month totals live in Reports there.
  test.skip(page.viewportSize()!.width < 1024, "History month summary is desktop-only");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await startCapture(page, context);
  await context.route("**/reports/monthly?**", (route) =>
    route.fulfill({
      headers: { "cache-control": "no-store" },
      json: {
        month: new URL(route.request().url()).searchParams.get("month"),
        transaction_count: "1",
        currencies: [
          {
            currency: "USD",
            transaction_count: "1",
            categories: [],
            outflows: "9999999999999999999999999999999999.9999",
            inflows: "0.0001",
            net: "-9999999999999999999999999999999999.9998",
          },
        ],
      },
    }),
  );
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  const summary = page.getByRole("region", { name: /summary$/ });
  await expect(summary.getByRole("definition").last()).toHaveText(
    "-$9,999,999,999,999,999,999,999,999,999,999,999.9998",
  );
  for (const width of [1024, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await summary.scrollIntoViewIfNeeded();
    await expect(summary.getByRole("term")).toHaveText(["Money out", "Money in", "Net"]);
    await expect(summary.getByText("Net", { exact: true })).toBeInViewport();
    expect(
      await summary.evaluate((node) =>
        [...node.querySelectorAll("dl, dd")].every((el) => el.scrollWidth <= el.clientWidth),
      ),
    ).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
  }
});
