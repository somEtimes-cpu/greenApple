import { expect } from "@playwright/test";
import { test, actor, login, mockMe, observeErrors, provider } from "./auth-support";
import { financialResources } from "./transaction-support";

test("receipt state URLs, counts and sequential failed retry", async ({ page, context }) => {
  const errors = observeErrors(page);
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  const rows = ["review_required", "failed", "failed", "saved", "queued"].map((status, index) => ({
    id: `00000000-0000-4000-8000-00000000010${index}`,
    status,
    title: `Synthetic ${index}`,
    created_at: "2026-10-31T12:00:00Z",
    pending_proposal_id: index === 0 ? "00000000-0000-4000-8000-000000000200" : null,
    file_count: 0,
    first_file: null,
  }));
  const writes: string[] = [];
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/evidence\//, async (route) => {
    const url = new URL(route.request().url());
    const headers = { "cache-control": "no-store" };
    expect(auth.issuedTokens.has((route.request().headers().authorization ?? "").slice(7))).toBe(
      true,
    );
    if (url.pathname.endsWith("review-count"))
      return route.fulfill({ headers, json: { count: 1 } });
    if (url.pathname.endsWith("counts"))
      return route.fulfill({
        headers,
        json: {
          all: rows.length,
          review: 1,
          processing: rows.filter((row) => row.status === "queued").length,
          failed: rows.filter((row) => row.status === "failed").length,
          saved: 1,
        },
      });
    if (url.pathname.endsWith("/process")) {
      const id = url.pathname.split("/").at(-2)!;
      writes.push(id);
      rows.find((row) => row.id === id)!.status = "queued";
      return route.fulfill({ status: 202, headers, json: { id, status: "queued" } });
    }
    const state = url.searchParams.get("state");
    const statuses: Record<string, string> = {
      review: "review_required",
      processing: "queued",
      failed: "failed",
      saved: "saved",
    };
    const filtered = rows.filter((row) => !state || row.status === statuses[state]);
    return route.fulfill({ headers, json: { items: filtered, next_cursor: null } });
  });
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("heading", { name: "Today", exact: true })).toBeVisible();
  await page
    .getByRole("navigation", { name: "Transactions" })
    .filter({ visible: true })
    .getByRole("link", { name: /^Receipts/ })
    .click();
  const filters = page.getByRole("group", { name: "Receipt state" });
  await expect(filters.getByRole("radio", { name: "All (5)", exact: true })).toBeChecked();
  await filters.getByRole("radio", { name: "Needs review (1)", exact: true }).check();
  await expect(page).toHaveURL(/state=review$/);
  await expect(page.getByRole("button", { name: "Open Synthetic 0", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Open Synthetic 1", exact: true })).toHaveCount(0);
  await filters.getByRole("radio", { name: "Failed (2)", exact: true }).check();
  await expect(page).toHaveURL(/state=failed$/);
  await page.getByRole("button", { name: "Retry all failed", exact: true }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "2 receipts queued for retry." }),
  ).toBeVisible();
  await expect(page.getByText("No failed receipts.", { exact: true })).toBeVisible();
  expect(writes).toEqual([rows[1].id, rows[2].id]);
  await filters.getByRole("radio", { name: "Processing (3)", exact: true }).check();
  await page.reload();
  await expect(page.getByRole("radio", { name: "Processing (3)", exact: true })).toBeChecked();
  await expect(page.getByRole("button", { name: "Open Synthetic 1", exact: true })).toBeVisible();
  expect(errors).toEqual({ page: 0, csp: 0, sensitive: false });
});

for (const format of ["csv", "json"] as const) {
  test(`Account exports ${format} using an authenticated Blob download`, async ({
    page,
    context,
  }) => {
    const errors = observeErrors(page);
    const auth = await provider(context);
    await mockMe(context, auth);
    await financialResources(context, auth);
    let reads = 0;
    const filename = `transactions-2026-01-01-2026-10-31.${format}`;
    await context.route(/\/exports\/transactions\?/, (route) => {
      const request = route.request();
      const url = new URL(request.url());
      reads++;
      expect(url.pathname).toBe(`/api/v1/ledgers/${actor.ledgerId}/exports/transactions`);
      expect(Object.fromEntries(url.searchParams)).toEqual({
        format,
        date_from: "2026-01-01",
        date_to: "2026-10-31",
        include_voided: "false",
      });
      expect(auth.issuedTokens.has((request.headers().authorization ?? "").slice(7))).toBe(true);
      expect(request.headers().cookie).toBeUndefined();
      return route.fulfill({
        headers: {
          "cache-control": "no-store",
          "content-disposition": `attachment; filename="${filename}"`,
          "content-type": format === "csv" ? "text/csv; charset=utf-8" : "application/json",
        },
        body:
          format === "csv"
            ? "transaction_id,allocation_amount\r\nsynthetic,0.0001\r\n"
            : '{"transactions":[]}',
      });
    });
    await page.goto("/login");
    await login(page);
    await expect(page.getByRole("heading", { name: "Today", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Account", exact: true }).click();
    await page.getByRole("button", { name: "Data & account", exact: true }).click();
    await page.getByRole("button", { name: "Export", exact: true }).click();
    const form = page.getByRole("form", { name: "Export transactions", exact: true });
    await form.getByRole("combobox", { name: /Format/ }).selectOption(format);
    await form.getByLabel(/From date/).fill("2026-01-01");
    await form.getByLabel(/To date/).fill("2026-10-31");
    const downloading = page.waitForEvent("download");
    await form.getByRole("button", { name: "Download export", exact: true }).click();
    const download = await downloading;
    expect(download.suggestedFilename()).toBe(filename);
    expect(download.url()).toMatch(/^blob:/);
    await download.delete();
    await expect(form.getByRole("status")).toHaveText(`Download started: ${filename}`);
    expect(reads).toBe(1);
    expect(errors).toEqual({ page: 0, csp: 0, sensitive: false });
  });
}
