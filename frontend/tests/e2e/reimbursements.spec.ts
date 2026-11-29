import type { BrowserContext, Locator, Page } from "@playwright/test";
import { actor, expect, login, mockMe, observeErrors, provider, test } from "./auth-support";
import {
  categoryId,
  financialResources,
  financialValuesAbsentFromPersistence,
} from "./transaction-support";
import {
  claim,
  claimId,
  claimSummary,
  expense,
  expenseId,
  memberTransaction,
  payment,
  paymentId,
  secondExpenseId,
  timestamp,
} from "../reimbursement-fixtures";
import type { GroupDetail } from "../../features/reimbursements/contracts";

async function claimsResources(
  context: BrowserContext,
  auth: Awaited<ReturnType<typeof provider>>,
  initial: GroupDetail | null = null,
) {
  const controls = {
    group: initial,
    writes: [] as { method: string; path: string; json: Record<string, unknown> | null }[],
    bearerCorrect: true,
  };
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/reimbursements(?:[/?]|$)/, async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const parts = url.pathname.split("/");
    const memberId = parts[8];
    const bearer = req.headers().authorization ?? "";
    controls.bearerCorrect &&=
      bearer.startsWith("Bearer ") &&
      auth.issuedTokens.has(bearer.slice(7)) &&
      !req.headers().cookie;
    const json = req.postDataJSON() as Record<string, unknown> | null;
    const method = req.method();
    if (method !== "GET") controls.writes.push({ method, path: url.pathname, json });
    if (method === "POST" && !parts[6])
      controls.group = claim({
        name: String(json?.name),
        description: json?.description as string | null,
        start_date: json?.start_date as string | null,
        end_date: json?.end_date as string | null,
      });
    if (method === "GET" && !parts[6]) {
      await route.fulfill({
        json: {
          items:
            controls.group && controls.group.status === url.searchParams.get("status")
              ? [claimSummary(controls.group)]
              : [],
          next_cursor: null,
        },
        headers: { "cache-control": "no-store" },
      });
      return;
    }
    const group = controls.group;
    if (!group) {
      await route.fulfill({
        status: 404,
        json: { error: { code: "not_found", message: "Not found.", details: {} } },
      });
      return;
    }
    if (method === "PUT" && parts[7] === "expenses") {
      const member =
        memberId === expenseId
          ? expense({ reimbursable_amount: String(json?.reimbursable_amount) })
          : expense({
              transaction_id: secondExpenseId,
              reimbursable_amount: String(json?.reimbursable_amount),
              counterpart: {
                ...expense().counterpart,
                id: secondExpenseId,
                merchant_display_name: "Synthetic taxi",
                amount: "25.0000",
              },
            });
      group.expenses = [...group.expenses.filter((row) => row.transaction_id !== memberId), member];
      // Explicit server fixtures: no browser/application arithmetic is used to derive totals.
      group.expense_total = group.expenses.length === 2 ? "100.0001" : "75.0001";
    }
    if (method === "POST" && parts[7] === "status") {
      if (json?.status === "submitted") {
        group.status = "submitted";
        group.submitted_amount = "100.0001";
        group.difference = "100.0001";
      }
      if (json?.status === "closed") {
        group.status = "closed";
        group.closed_at = timestamp;
      }
    }
    if (method === "PUT" && parts[7] === "payments") {
      group.payments = [payment()];
      group.reimbursed_amount = "50.0000";
      if (group.status !== "open") {
        group.status = "partially_reimbursed";
        group.difference = "50.0001";
      }
    }
    await route.fulfill({
      status: method === "POST" && !parts[6] ? 201 : 200,
      json: {
        ...group,
        ...(method === "PUT" && parts[7] === "payments" ? { kind_warning: true } : {}),
      },
      headers: { "cache-control": "no-store" },
    });
  });
  return controls;
}
async function start(page: Page, context: BrowserContext, initial: GroupDetail | null = null) {
  const auth = await provider(context);
  await mockMe(context, auth);
  const finances = await financialResources(context, auth);
  for (const tx of [
    memberTransaction(),
    memberTransaction({
      ...expense().counterpart,
      id: secondExpenseId,
      merchant_display_name: "Synthetic taxi",
      amount: "25.0000",
    }),
    memberTransaction(payment().counterpart),
  ])
    finances.records.push({ ...tx, allocations: [{ category_id: categoryId, amount: tx.amount }] });
  const claims = await claimsResources(context, auth, initial);
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("heading", { name: "Today", exact: true })).toBeVisible();
  return { auth, claims };
}
async function openClaims(page: Page) {
  if (page.viewportSize()!.width < 1024) {
    await page.getByRole("button", { name: "Account", exact: true }).click();
    await page.locator(".account-menu").getByRole("link", { name: "Claims", exact: true }).click();
  } else {
    // Occasional pages sit under "More" in the sidebar.
    await page.locator(".navigation-more summary").click();
    await page
      .locator(".desktop-navigation")
      .getByRole("link", { name: "Claims", exact: true })
      .click();
  }
  await expect(page.getByRole("heading", { name: "Claims", exact: true })).toBeVisible();
}
function figure(view: Locator, name: string) {
  return view
    .locator(".claim-figures > div")
    .filter({ has: view.page().getByText(name, { exact: true }) })
    .locator("dd");
}
async function addExpense(page: Page, merchant: string, amount: string) {
  await page.getByRole("button", { name: "Add expenses", exact: true }).click();
  const picker = page.getByRole("dialog", { name: "Add expenses", exact: true });
  await picker.getByLabel("Merchant", { exact: true }).fill(merchant);
  await picker.getByRole("button", { name: new RegExp(merchant) }).click();
  await picker.getByRole("textbox", { name: "Reimbursable amount", exact: true }).fill(amount);
  await picker.getByRole("button", { name: "Add to claim", exact: true }).click();
  await expect(picker).not.toBeVisible();
}

test("create, partial expenses, submit, payment and close keep server figures on desktop and phone", async ({
  page,
  context,
}) => {
  const { auth, claims } = await start(page, context);
  const errors = observeErrors(page, () => [...auth.issuedTokens]);
  await openClaims(page);
  await page.locator(".page-title").getByRole("button", { name: "New claim", exact: true }).click();
  const editor = page.getByRole("dialog", { name: "New claim", exact: true });
  await expect(editor.getByRole("button", { name: "Close dialog" })).toBeFocused();
  await editor.getByRole("textbox", { name: "Name", exact: true }).fill("Chicago trip");
  await expect(editor.getByRole("combobox", { name: "Currency", exact: true })).toHaveValue("USD");
  await editor.getByRole("button", { name: "Create claim" }).click();
  const detail = page.getByRole("region", { name: "Claim detail", exact: true });
  await expect(detail.getByRole("heading", { name: "Chicago trip", exact: true })).toBeVisible();
  await expect(figure(detail, "Difference")).toHaveText("—");
  await openClaims(page);
  const listing = page.getByRole("region", { name: "Claims", exact: true });
  await expect(figure(listing, "Difference")).toHaveText("—");
  await listing.getByRole("link", { name: "Chicago trip", exact: true }).click();
  await addExpense(page, "Synthetic hotel", "75.0001");
  await addExpense(page, "Synthetic taxi", "25.0000");
  await expect(figure(detail, "Expense total")).toHaveText("$100.0001");
  await detail.getByRole("button", { name: "Submit claim", exact: true }).click();
  const submit = page.getByRole("dialog", { name: "Submit claim", exact: true });
  await submit.getByRole("button", { name: "Submit claim", exact: true }).click();
  await expect(figure(detail, "Submitted")).toHaveText("$100.0001");
  await detail.getByRole("button", { name: "Add reimbursement", exact: true }).click();
  const picker = page.getByRole("dialog", { name: "Add reimbursement", exact: true });
  await picker.getByRole("button", { name: /Synthetic employer/ }).click();
  await picker.getByRole("textbox", { name: "Applied amount", exact: true }).fill("50.0000");
  await picker.getByRole("button", { name: "Add to claim", exact: true }).click();
  await expect(picker).not.toBeVisible();
  await expect(detail.getByText("Partially reimbursed", { exact: true })).toBeVisible();
  await expect(figure(detail, "Reimbursed")).toHaveText("$50.00");
  await expect(figure(detail, "Difference")).toHaveText("$50.0001");
  await expect(detail.getByText("This payment is recorded as income.")).toBeVisible();
  await openClaims(page);
  await expect(figure(listing, "Submitted")).toHaveText("$100.0001");
  await expect(figure(listing, "Reimbursed")).toHaveText("$50.00");
  await expect(figure(listing, "Difference")).toHaveText("$50.0001");
  await listing.getByRole("link", { name: "Chicago trip", exact: true }).click();
  await detail.getByRole("button", { name: "Close claim", exact: true }).click();
  await page
    .getByRole("dialog", { name: "Close claim", exact: true })
    .getByRole("button", { name: "Close claim", exact: true })
    .click();
  await expect(detail.getByText("Closed", { exact: true })).toBeVisible();
  await expect(figure(detail, "Difference")).toHaveText("$50.0001");
  expect(claims.writes.map((write) => write.method)).toEqual([
    "POST",
    "PUT",
    "PUT",
    "POST",
    "PUT",
    "POST",
  ]);
  expect(claims.writes[1].json).toEqual({
    reimbursable_amount: "75.0001",
    claim_status: "planned",
  });
  expect(claims.writes[3].json).toEqual({ status: "submitted" });
  expect(claims.writes[4].json).toEqual({ applied_amount: "50.0000" });
  expect(claims.bearerCorrect && errors.page === 0 && errors.csp === 0 && !errors.sensitive).toBe(
    true,
  );
  await financialValuesAbsentFromPersistence(page, ["Chicago trip", "75.0001", "100.0001"]);
});
for (const direction of ["outflow", "inflow"] as const) {
  test(`transaction detail adds ${direction} to an open or new claim`, async ({
    page,
    context,
  }) => {
    const { claims } = await start(page, context, direction === "outflow" ? claim() : null);
    await page.goto(`/transactions/${direction === "outflow" ? expenseId : paymentId}`);
    const action = page.getByRole("button", { name: "Add to claim", exact: true });
    await action.click();
    const chooser = page.getByRole("dialog", { name: "Add to claim", exact: true });
    if (direction === "inflow") {
      await chooser.getByRole("button", { name: "New claim", exact: true }).click();
      const editor = page.getByRole("dialog", { name: "New claim", exact: true });
      await editor.getByRole("textbox", { name: "Name", exact: true }).fill("Chicago trip");
      await editor.getByRole("button", { name: "Create claim", exact: true }).click();
      await expect(editor).not.toBeVisible();
    } else await chooser.getByRole("button", { name: "Chicago trip", exact: true }).click();
    await chooser
      .getByRole("textbox", {
        name: direction === "outflow" ? "Reimbursable amount" : "Applied amount",
        exact: true,
      })
      .fill(direction === "outflow" ? "75.0001" : "50.0000");
    await chooser.getByRole("button", { name: "Add to claim", exact: true }).click();
    await expect(chooser.getByRole("status")).toHaveText("Added to Chicago trip.");
    expect(claims.writes.at(-1)?.path).toContain(
      `/${direction === "outflow" ? "expenses" : "payments"}/`,
    );
    await page.keyboard.press("Escape");
    await expect(action).toBeFocused();
    await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  });
}
test("Claims keyboard sheets, responsive layout, reduced motion and fresh CSP", async ({
  page,
  context,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await start(page, context, claim());
  await openClaims(page);
  await page.getByRole("link", { name: "Chicago trip", exact: true }).click();
  const open = page.getByRole("button", { name: "Add expenses", exact: true });
  await open.focus();
  await page.keyboard.press("Enter");
  const sheet = page.getByRole("dialog", { name: "Add expenses", exact: true });
  await expect(sheet.getByRole("button", { name: "Close dialog" })).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect
    .poll(() => sheet.evaluate((element) => element.contains(document.activeElement)))
    .toBe(true);
  await page.keyboard.press("Escape");
  await expect(open).toBeFocused();
  for (const width of [320, 390, 1024, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
    const box = await open.boundingBox();
    expect(box !== null && box.width >= 44 && box.height >= 44).toBe(true);
    if (width < 1024) await expect(page.locator(".tab-bar a")).toHaveCount(4);
  }
  const first = await page.request.get(`/reimbursements/${claimId}`);
  const second = await page.request.get(`/reimbursements/${claimId}`);
  const nonce = (policy: string) => policy.match(/'nonce-([^']+)'/)?.[1];
  expect(first.status()).toBe(200);
  expect(nonce(first.headers()["content-security-policy"])).toBeTruthy();
  expect(nonce(first.headers()["content-security-policy"])).not.toBe(
    nonce(second.headers()["content-security-policy"]),
  );
  expect(actor.ledgerId).toBe(claim().ledger_id);
});
