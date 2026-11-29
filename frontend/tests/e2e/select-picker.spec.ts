import type { Page } from "@playwright/test";
import { expect, observeErrors, test } from "./auth-support";
import { categoryId, openHistoryFilters, startCapture } from "./transaction-support";

const list = (page: Page) => page.getByRole("listbox");

test("selects open the styled option list for mouse and keyboard", async ({ page, context }) => {
  const errors = observeErrors(page);
  await startCapture(page, context);

  const category = page.getByLabel("Category", { exact: true });
  await category.click();
  await expect(list(page)).toBeVisible();
  await expect(list(page)).toBeFocused();
  // The list sits in the top layer: nothing, not even the sticky save bar, covers it.
  const option = list(page).getByRole("option", { name: "Ordinary", exact: true });
  await option.click();
  await expect(list(page)).toHaveCount(0);
  await expect(category).toHaveValue(categoryId);
  await expect(category).toBeFocused();

  await page.keyboard.press("Space");
  await expect(list(page)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(list(page)).toHaveCount(0);
  await expect(category).toHaveValue(categoryId);
  await expect(page.getByRole("form", { name: "Manual transaction" })).toBeVisible();
  // F4 opens the native menu on Windows and Linux.
  await category.press("F4");
  await expect(list(page)).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(list(page)).toHaveCount(0);

  await page
    .getByRole("link", { name: "History", exact: true })
    .filter({ visible: true })
    .first()
    .click();
  await openHistoryFilters(page);
  const direction = page.getByLabel("Direction", { exact: true });
  await direction.click();
  await expect(list(page).getByRole("option", { name: "All directions" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  const box = await list(page).boundingBox();
  const viewport = page.viewportSize()!;
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(viewport.width);
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(direction).toHaveValue("outflow");
  // An open sheet stays open: Escape closes only the list.
  await direction.press("ArrowDown");
  await page.keyboard.press("Escape");
  await expect(list(page)).toHaveCount(0);
  await expect(
    page.getByRole("form", { name: "Filter transaction history", exact: true }),
  ).toBeVisible();
  expect(errors).toEqual({ page: 0, csp: 0, sensitive: false });
});
