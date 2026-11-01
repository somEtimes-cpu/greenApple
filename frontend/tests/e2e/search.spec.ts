import { expect, observeErrors, test } from "./auth-support";
import { categoryId, fallbackId, saved, startCapture } from "./transaction-support";

const merchantId = "00000000-0000-4000-8000-000000000099";

test("structured filters apply, roundtrip through URL and browser navigation, and clear on desktop and mobile", async ({
  page,
  context,
}) => {
  const errors = observeErrors(page);
  const { resources } = await startCapture(page, context);
  const rows = [
    saved({ merchant_display_name: "Matching shop", amount: "19.0001" }),
    saved({ merchant_display_name: "Smaller shop", amount: "1.0000" }),
    saved({ merchant_display_name: "Other merchant", amount: "40.0000" }),
  ];
  const queries: URLSearchParams[] = [];
  const merchantQueries: URLSearchParams[] = [];
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/merchants\?/, async (route) => {
    merchantQueries.push(new URL(route.request().url()).searchParams);
    await route.fulfill({
      headers: { "cache-control": "no-store" },
      json: {
        items: [{ id: merchantId, name: "Synthetic merchant", transaction_count: 1 }],
        next_cursor: null,
      },
    });
  });
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/transactions\?/, async (route) => {
    const query = new URL(route.request().url()).searchParams;
    queries.push(query);
    let matches = rows;
    if (query.has("merchant_id")) matches = matches.slice(0, 2);
    if (query.has("amount_min")) matches = matches.filter((row) => row.amount !== "1.0000");
    await route.fulfill({
      headers: { "cache-control": "no-store" },
      json: {
        transactions: matches.map((detail) => {
          const row: Partial<typeof detail> = { ...detail };
          delete row.notes;
          delete row.allocations;
          delete row.items;
          return row;
        }),
        next_cursor: null,
      },
    });
  });
  await page
    .getByRole("link", { name: "History", exact: true })
    .filter({ visible: true })
    .first()
    .click();
  await expect(page.getByRole("link", { name: "Matching shop", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "Filter history", exact: true });
  await panel.getByRole("textbox", { name: "Find merchant", exact: true }).fill("Synthetic");
  await expect(
    panel.getByRole("option", { name: "Synthetic merchant", exact: true }),
  ).toBeAttached();
  await panel.getByRole("listbox", { name: "Merchants", exact: true }).selectOption(merchantId);
  await panel
    .getByRole("listbox", { name: "Category", exact: true })
    .selectOption([categoryId, fallbackId]);
  await panel.getByRole("textbox", { name: "Minimum amount", exact: true }).fill("19.0001");
  await panel.getByRole("button", { name: "Apply filters", exact: true }).click();
  await expect(panel).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Matching shop", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Smaller shop", exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Other merchant", exact: true })).toHaveCount(0);
  expect(queries.at(-1)!.getAll("category_id").sort()).toEqual([categoryId, fallbackId].sort());
  expect(queries.at(-1)!.getAll("merchant_id")).toEqual([merchantId]);
  expect(merchantQueries.at(-1)!.get("limit")).toBe("20");
  expect(merchantQueries.at(-1)!.get("query")).toBe("Synthetic");
  const appliedUrl = page.url();
  const applied = new URL(appliedUrl).searchParams;
  expect(applied.get("amount_min")).toBe("19.0001");
  expect(applied.getAll("category_id")).toHaveLength(2);
  expect(applied.has("cursor")).toBe(false);
  await page.reload();
  await expect(page.getByRole("link", { name: "Matching shop", exact: true })).toBeVisible();
  expect(new URL(page.url()).searchParams.get("amount_min")).toBe("19.0001");
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await expect(panel.getByRole("textbox", { name: "Minimum amount", exact: true })).toHaveValue(
    "19.0001",
  );
  await expect(panel.getByRole("listbox", { name: "Category", exact: true })).toHaveValues([
    categoryId,
    fallbackId,
  ]);
  await panel.getByRole("button", { name: "Close dialog", exact: true }).click();
  await page
    .getByRole("button", { name: "Remove Minimum amount: 19.0001 filter", exact: true })
    .click();
  await expect(page.getByRole("link", { name: "Smaller shop", exact: true })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("link", { name: "Smaller shop", exact: true })).toHaveCount(0);
  expect(new URL(page.url()).searchParams.get("amount_min")).toBe("19.0001");
  await page.goForward();
  await expect(page.getByRole("link", { name: "Smaller shop", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await panel.getByRole("button", { name: "Clear filters", exact: true }).click();
  await expect.poll(() => new URL(page.url()).search).toBe("");
  await panel.getByRole("button", { name: "Close dialog", exact: true }).click();
  await expect(page.getByRole("link", { name: "Other merchant", exact: true })).toBeVisible();
  expect(queries.at(-1)!.getAll("merchant_id")).toEqual([]);
  expect(queries.at(-1)!.has("cursor")).toBe(false);
  expect(resources.writes).toEqual([]);
  expect(errors).toEqual({ page: 0, csp: 0, sensitive: false });
});
