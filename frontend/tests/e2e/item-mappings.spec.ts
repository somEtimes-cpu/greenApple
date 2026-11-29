import { expect, gate, test } from "./auth-support";
import { reviewEnvironment } from "./proposal-support";
import {
  categoryId,
  fallbackId,
  financialValuesAbsentFromPersistence,
} from "./transaction-support";

test("explicit item review confirms selected rows and accepts exact item choices", async ({
  page,
  context,
}) => {
  const e = await reviewEnvironment(page, context);
  e.controls.proposal.candidate.items = [0, 1, 2].map((item_order) => ({
    description: `Synthetic item ${item_order + 1}`,
    total_amount: "0.1250",
    category_id: categoryId,
    confidence: "0.5000",
    sources: [],
  }));
  await e.open();
  const form = page.getByRole("form", { name: "Proposal review" });
  const disclosure = form
    .locator("details")
    .filter({ has: page.locator("summary", { hasText: "Items (3)" }) });
  await expect(disclosure).not.toHaveAttribute("open");
  const summary = disclosure.locator("summary");
  await summary.focus();
  await page.keyboard.press("Enter");
  await expect(disclosure).toHaveAttribute("open", "");
  const first = form.getByLabel("Item 1: Synthetic item 1. Category", { exact: true });
  await expect(first).toHaveValue(categoryId);
  await first.selectOption(fallbackId);
  await expect(disclosure.getByText("Confirmed", { exact: true })).toHaveCount(1);
  await form.getByRole("button", { name: "Accept", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(e.controls.writes[0].body).toMatchObject({
    items: [{ item_order: 0, category_id: fallbackId }],
  });
  const saved = e.resources.records.at(-1)!;
  expect(saved.items.map((item) => item.user_confirmed)).toEqual([true, false, false]);
  expect(saved.allocations).toEqual([{ category_id: fallbackId, amount: "54.7525" }]);
  await financialValuesAbsentFromPersistence(page, ["Synthetic item 1", "0.1250"]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(e.errors).toEqual({ page: 0, csp: 0, sensitive: false });
});

test("mark all preserves corrections; detail edits save optimistically and roll back errors", async ({
  page,
  context,
}) => {
  const e = await reviewEnvironment(page, context);
  e.controls.proposal.candidate.items = [0, 1].map((item_order) => ({
    description: `Synthetic item ${item_order + 1}`,
    total_amount: "1.0000",
    category_id: categoryId,
    confidence: "0.5000",
    sources: [],
  }));
  await e.open();
  await page.locator("summary").filter({ hasText: "Items (2)" }).click();
  await page.getByLabel("Item 1: Synthetic item 1. Category", { exact: true }).selectOption("");
  await page.getByRole("button", { name: "Mark all as correct" }).click();
  await page.getByRole("button", { name: "Accept", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(e.controls.writes[0].body).toMatchObject({
    items: [
      { item_order: 0, category_id: null },
      { item_order: 1, category_id: categoryId },
    ],
  });
  const disclosure = page.locator(".transaction-detail details.transaction-items");
  await disclosure.locator("summary").focus();
  await page.keyboard.press("Enter");
  // Saved items read as a list until the person chooses to edit them.
  await disclosure.getByRole("button", { name: "Edit items" }).click();
  const second = disclosure.getByLabel("Item 2: Synthetic item 2. Category", { exact: true });
  e.resources.writeGate = gate();
  await second.selectOption(fallbackId);
  await expect(second).toHaveValue(fallbackId);
  await expect(second).toBeDisabled();
  await expect(page.getByRole("status").filter({ hasText: "Saving item…" })).toBeVisible();
  e.resources.writeGate.open();
  await expect(page.getByRole("status").filter({ hasText: "Item saved." })).toBeVisible();
  await expect(second).toBeEnabled();
  expect(e.resources.writes.at(-1)).toMatchObject({
    method: "PATCH",
    json: { category_id: fallbackId },
  });
  e.resources.failure = { status: 422, code: "validation_error" };
  await second.selectOption(categoryId);
  await expect(page.getByRole("alert").filter({ hasText: "Couldn’t save the item" })).toBeVisible();
  await expect(second).toHaveValue(fallbackId);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(e.errors).toEqual({ page: 0, csp: 0, sensitive: false });
});

test("removing an item asks first and leaves the amount and categories alone", async ({
  page,
  context,
}) => {
  const e = await reviewEnvironment(page, context);
  e.controls.proposal.candidate.items = [0, 1].map((item_order) => ({
    description: `Synthetic item ${item_order + 1}`,
    total_amount: "1.0000",
    category_id: categoryId,
    confidence: "0.5000",
    sources: [],
  }));
  await e.open();
  await page.getByRole("button", { name: "Accept", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  const before = structuredClone(e.resources.records.at(-1)!);
  const disclosure = page.locator(".transaction-detail details.transaction-items");
  await disclosure.locator("summary").click();
  await expect(disclosure.getByRole("button", { name: /^Remove/ })).toHaveCount(0);
  await disclosure.getByRole("button", { name: "Edit items" }).click();
  const remove = disclosure.getByRole("button", { name: "Remove Synthetic item 1" });
  await remove.click();
  const dialog = page.getByRole("dialog", { name: "Remove this item?" });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(remove).toBeFocused();
  expect(e.resources.writes.filter((write) => write.method === "DELETE")).toHaveLength(0);
  await remove.click();
  await dialog.getByRole("button", { name: "Remove item" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Item removed." })).toBeVisible();
  await expect(disclosure.locator("summary")).toHaveText("Items (1)");
  await expect(disclosure.locator("summary")).toBeFocused();
  await expect(disclosure.getByText("Synthetic item 1", { exact: true })).toHaveCount(0);
  await expect(disclosure.getByText("Synthetic item 2", { exact: true })).toBeVisible();
  expect(e.resources.writes.at(-1)).toMatchObject({
    method: "DELETE",
    path: expect.stringMatching(new RegExp(`/items/${before.items[0].id}$`)),
  });
  const after = e.resources.records.at(-1)!;
  expect([after.amount, after.allocations]).toEqual([before.amount, before.allocations]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(e.errors).toEqual({ page: 0, csp: 0, sensitive: false });
});

test("untouched items are not confirmed when accepting the proposal", async ({ page, context }) => {
  const e = await reviewEnvironment(page, context);
  e.controls.proposal.candidate.items = [
    {
      description: "Untouched synthetic item",
      category_id: categoryId,
      confidence: "0.5000",
      sources: [],
    },
  ];
  await e.open();
  await page.getByRole("button", { name: "Accept", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(e.controls.writes[0].body).not.toHaveProperty("items");
  expect(e.resources.records.at(-1)!.items[0].user_confirmed).toBe(false);
});
