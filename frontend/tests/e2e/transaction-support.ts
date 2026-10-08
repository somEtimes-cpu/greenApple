import type { BrowserContext, Page } from "@playwright/test";
import { actor, expect, gate, login, mockMe, provider } from "./auth-support";
import type { CategoryList, PaymentMethodList, TransactionDetail } from "../../features/transactions/contracts";
const timestamp = "2026-10-08T12:00:00.123456Z";
export const categoryId = "00000000-0000-4000-8000-000000000011";
export const fallbackId = "00000000-0000-4000-8000-000000000012";
export const cardId = "00000000-0000-4000-8000-000000000013";
export const cashId = "00000000-0000-4000-8000-000000000014";
export const privateNote = "pei025-financial-note-7ed5d927";
export const categories: CategoryList["categories"] = [
  { id: categoryId, name: "Ordinary", direction_scope: "both", is_system: false, is_active: true, sort_order: 1, created_at: timestamp, updated_at: timestamp },
  { id: fallbackId, name: "Unclassified", direction_scope: "both", is_system: true, is_active: true, sort_order: 2, created_at: timestamp, updated_at: timestamp },
];
export const methods: PaymentMethodList["payment_methods"] = [
  { id: cashId, type: "cash", nickname: null, network: null, last_four: null, institution: null, active: true, created_at: timestamp, updated_at: timestamp },
  { id: cardId, type: "card", nickname: "Everyday", network: "visa", last_four: "1234", institution: "Synthetic bank", active: true, created_at: timestamp, updated_at: timestamp },
];
export function saved(overrides: Partial<TransactionDetail> = {}): TransactionDetail {
  return { id: crypto.randomUUID(), direction: "outflow", transaction_kind: "purchase", amount: "1.0000", currency: "USD", occurred_on: "2026-10-08", occurred_at: timestamp, merchant_display_name: "Synthetic merchant", source_name: null, payment_method_id: null, status: "confirmed", notes: privateNote, allocations: [{ category_id: categoryId, amount: "1.0000" }], created_at: timestamp, updated_at: timestamp, ...overrides };
}
function summary(detail: TransactionDetail) { const row: Partial<TransactionDetail> = { ...detail }; delete row.notes; delete row.allocations; return row; }
export async function mockReferences(context: BrowserContext) {
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/(?:categories|payment-methods)\?/, (route) => route.fulfill({ headers: { "cache-control": "no-store" }, json: route.request().url().includes("/categories?") ? { categories } : { payment_methods: methods } }));
}
export async function financialResources(context: BrowserContext, auth: Awaited<ReturnType<typeof provider>>) {
  const ledgerRecords = new Map<string, TransactionDetail[]>([[actor.ledgerId, []]]);
  const controls = {
    records: ledgerRecords.get(actor.ledgerId)!, ledgerRecords, categories: structuredClone(categories), methods: structuredClone(methods),
    categoriesStatus: 200, methodsStatus: 200, writes: [] as { method: string; path: string; json: Record<string, unknown> | undefined }[],
    bearerCorrect: true, cookies: 0, fixedList: true,
    failure: undefined as { abort?: boolean; malformed?: boolean; status?: number; code?: string } | undefined,
    writeGate: undefined as ReturnType<typeof gate> | undefined,
    readGate: undefined as ReturnType<typeof gate> | undefined,
    reads: { history: 0, detail: 0 },
    readFailure: undefined as { status: number; code: string } | undefined,
  };
  await context.route("**/api/v1/ledgers/**", async (route) => {
    const request = route.request(); const url = new URL(request.url()); const parts = url.pathname.split("/"); const ledgerId = parts[4]; const resource = parts[5]; const id = parts[6];
    const bearer = request.headers().authorization ?? "";
    controls.bearerCorrect &&= bearer.startsWith("Bearer ") && auth.issuedTokens.has(bearer.slice(7));
    if (request.headers().cookie) controls.cookies += 1;
    const headers = { "cache-control": "no-store", "retry-after": "1" };
    async function error(status: number, code: string) { await route.fulfill({ status, headers, json: { error: { code, message: "financial-private-error-sentinel", details: {} } } }); }
    if (resource === "categories" || resource === "payment-methods") {
      const status = resource === "categories" ? controls.categoriesStatus : controls.methodsStatus;
      if (status !== 200) { await error(status, status === 503 ? resource === "categories" ? "category_unavailable" : "payment_method_unavailable" : "not_found"); return; }
      await route.fulfill({ headers, json: resource === "categories" ? { categories: controls.categories } : { payment_methods: controls.methods } }); return;
    }
    const records = ledgerRecords.get(ledgerId) ?? []; ledgerRecords.set(ledgerId, records);
    if (resource !== "transactions") { await error(404, "not_found"); return; }
    if (request.method() === "GET") {
      if (!id) controls.reads.history += 1; else controls.reads.detail += 1;
      const failure = controls.readFailure; controls.readFailure = undefined;
      if (failure) { await error(failure.status, failure.code); return; }
      if (!id) {
        controls.fixedList &&= url.searchParams.get("status") === "all" && url.searchParams.get("limit") === "50" && [...url.searchParams.keys()].every((key) => ["status", "limit", "cursor"].includes(key));
        const start = url.searchParams.has("cursor") ? Number(url.searchParams.get("cursor")!.slice(5)) : 0;
        const rows = [...records].reverse().slice(start, start + 50).map(summary);
        const result = { transactions: rows, next_cursor: start + 50 < records.length ? `page_${start + 50}` : null };
        await controls.readGate?.waiting; await route.fulfill({ headers, json: result });
      } else {
        const detail = records.find((row) => row.id === id);
        const result = detail && structuredClone(detail);
        await controls.readGate?.waiting;
        if (!result) await error(404, "not_found"); else await route.fulfill({ headers, json: result });
      }
      return;
    }
    const json = request.postData() === null ? undefined : request.postDataJSON() as Record<string, unknown>;
    controls.writes.push({ method: request.method(), path: url.pathname, json });
    const failure = controls.failure; controls.failure = undefined;
    if (failure?.status && failure.status >= 400 && failure.status < 500) { await error(failure.status, failure.code ?? "validation_error"); return; }
    let result = records.find((row) => row.id === id);
    if (!id) { result = saved(json as Partial<TransactionDetail>); records.push(result); }
    else if (result && parts[7] === "void") result.status = "voided";
    else if (result) Object.assign(result, json);
    await controls.writeGate?.waiting;
    if (failure?.abort) await route.abort("failed");
    else if (failure?.malformed) await route.fulfill({ headers, json: { id: result?.id } });
    else if (failure?.status) await error(failure.status, failure.code ?? "internal_error");
    else if (result) await route.fulfill({ headers, json: result });
    else await error(404, "not_found");
  });
  return controls;
}
export async function startCapture(page: Page, context: BrowserContext, expiresAt?: number) {
  const auth = await provider(context, { ...actor, ...(expiresAt === undefined ? {} : { expiresAt }) }); const backend = await mockMe(context, auth); const resources = await financialResources(context, auth);
  await page.goto("/login"); await login(page); await expect(page.getByRole("list", { name: "Ledgers" })).toBeVisible();
  await page.getByRole("button", { name: `Open ledger: ${actor.ledgerName}`, exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transactions", exact: true })).toBeVisible();
  await page.getByRole("navigation", { name: "Transactions", exact: true }).getByRole("link", { name: "New transaction", exact: true }).click();
  await expect(page.getByRole("form", { name: "Manual transaction" })).toBeVisible();
  return { auth, backend, resources };
}
export async function enterPurchase(page: Page, amount = "1.0000") {
  await page.getByLabel("Amount (required)", { exact: true }).fill(amount);
  await page.getByLabel("One category — full amount", { exact: true }).selectOption(categoryId);
}
export async function moreDetails(page: Page) { const details = page.locator("details").filter({ has: page.locator("summary", { hasText: /^More details$/ }) }); if (!await details.evaluate((element) => (element as HTMLDetailsElement).open)) await details.locator("summary").click(); }
export async function financialValuesAbsentFromPersistence(page: Page, values: string[]) {
  const absent = await page.evaluate((needles) => {
    const persisted = [window.location.href, JSON.stringify(window.history.state), ...Object.values(window.localStorage), ...Object.values(window.sessionStorage)].join("\n");
    return needles.every((needle) => !persisted.includes(needle));
  }, values);
  expect(absent).toBe(true);
}
