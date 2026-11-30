import type { BrowserContext, Locator, Page } from "@playwright/test";
import { actor, expect, gate, login, mockMe, provider } from "./auth-support";
import type {
  CategoryList,
  PaymentMethodList,
  TransactionDetail,
} from "../../features/transactions/contracts";
const timestamp = "2026-10-08T12:00:00.123456Z";
/** Opens Add payment: the top-bar link on desktop, Add receipt → Type it in instead on phones. */
export async function openNewTransaction(page: Page) {
  if (page.viewportSize()!.width >= 1024)
    return page.locator(".top-bar").getByRole("link", { name: "Add payment", exact: true }).click();
  // The Add receipt tab, whatever review count its name carries.
  await page.locator('.tab-bar a[href="/evidence"]').click();
  await page.getByRole("link", { name: "Type it in instead", exact: true }).click();
}

export const categoryId = "00000000-0000-4000-8000-000000000011";
export const fallbackId = "00000000-0000-4000-8000-000000000012";
export const cardId = "00000000-0000-4000-8000-000000000013";
export const cashId = "00000000-0000-4000-8000-000000000014";
export const privateNote = "pei025-financial-note-7ed5d927";
export const categories: CategoryList["categories"] = [
  {
    id: categoryId,
    name: "Ordinary",
    direction_scope: "both",
    is_system: false,
    is_active: true,
    sort_order: 1,
    created_at: timestamp,
    updated_at: timestamp,
  },
  {
    id: fallbackId,
    name: "Unclassified",
    direction_scope: "both",
    is_system: true,
    is_active: true,
    sort_order: 2,
    created_at: timestamp,
    updated_at: timestamp,
  },
];
export const methods: PaymentMethodList["payment_methods"] = [
  {
    id: cashId,
    type: "cash",
    nickname: null,
    network: null,
    last_four: null,
    institution: null,
    active: true,
    created_at: timestamp,
    updated_at: timestamp,
  },
  {
    id: cardId,
    type: "card",
    nickname: "Everyday",
    network: "visa",
    last_four: "1234",
    institution: "Synthetic bank",
    active: true,
    created_at: timestamp,
    updated_at: timestamp,
  },
];
export function saved(overrides: Partial<TransactionDetail> = {}): TransactionDetail {
  return {
    id: crypto.randomUUID(),
    direction: "outflow",
    transaction_kind: "purchase",
    amount: "1.0000",
    currency: "USD",
    occurred_on: "2026-10-08",
    occurred_at: timestamp,
    merchant_display_name: "Synthetic merchant",
    source_name: null,
    payment_method_id: null,
    status: "confirmed",
    notes: privateNote,
    allocations: [{ category_id: categoryId, amount: "1.0000" }],
    items: [],
    created_at: timestamp,
    updated_at: timestamp,
    ...overrides,
  };
}
function summary(detail: TransactionDetail) {
  const row: Partial<TransactionDetail> = { ...detail };
  delete row.notes;
  delete row.allocations;
  delete row.items;
  return row;
}
export async function mockReferences(context: BrowserContext) {
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/(?:categories|payment-methods)\?/, (route) =>
    route.fulfill({
      headers: { "cache-control": "no-store" },
      json: route.request().url().includes("/categories?")
        ? { categories }
        : { payment_methods: methods },
    }),
  );
}
export async function financialResources(
  context: BrowserContext,
  auth: Awaited<ReturnType<typeof provider>>,
) {
  const ledgerRecords = new Map<string, TransactionDetail[]>([[actor.ledgerId, []]]);
  const cursors = new Map<string, { query: string; occurred_on: string; id: string }>();
  const controls = {
    records: ledgerRecords.get(actor.ledgerId)!,
    ledgerRecords,
    categories: structuredClone(categories),
    methods: structuredClone(methods),
    categoriesStatus: 200,
    methodsStatus: 200,
    reportStatus: 200,
    writes: [] as { method: string; path: string; json: Record<string, unknown> | undefined }[],
    bearerCorrect: true,
    cookies: 0,
    fixedList: true,
    failure: undefined as
      { abort?: boolean; malformed?: boolean; status?: number; code?: string } | undefined,
    writeGate: undefined as ReturnType<typeof gate> | undefined,
    readGate: undefined as ReturnType<typeof gate> | undefined,
    reads: { history: 0, detail: 0, finished: 0 },
    historyPaths: [] as string[],
    readFailure: undefined as { status: number; code: string } | undefined,
  };
  await context.route("**/api/v1/ledgers/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const parts = url.pathname.split("/");
    const ledgerId = parts[4];
    const resource = parts[5];
    const id = parts[6];
    const bearer = request.headers().authorization ?? "";
    controls.bearerCorrect &&=
      bearer.startsWith("Bearer ") && auth.issuedTokens.has(bearer.slice(7));
    if (request.headers().cookie) controls.cookies += 1;
    const headers = { "cache-control": "no-store", "retry-after": "1" };
    async function error(status: number, code: string) {
      await route.fulfill({
        status,
        headers,
        json: { error: { code, message: "financial-private-error-sentinel", details: {} } },
      });
    }
    if (request.method() === "GET" && resource === "monthly-targets") {
      await route.fulfill({
        headers,
        json: {
          month: url.searchParams.get("month"),
          currency: url.searchParams.get("currency"),
          target: null,
        },
      });
      return;
    }
    if (
      request.method() === "GET" &&
      resource === "evidence" &&
      id === "bundles" &&
      parts.length === 7
    ) {
      await route.fulfill({ headers, json: { items: [], next_cursor: null } });
      return;
    }
    if (resource === "evidence" && id === "review-count") {
      await route.fulfill({ headers, json: { count: 0 } });
      return;
    }
    if (resource === "evidence" && id === "bundles" && parts[7] === "counts") {
      await route.fulfill({
        headers,
        json: { all: 0, review: 0, processing: 0, failed: 0, saved: 0 },
      });
      return;
    }
    if (resource === "reports" && id === "monthly") {
      if (ledgerId !== auth.who.ledgerId) {
        await error(404, "not_found");
        return;
      }
      if (controls.reportStatus !== 200) {
        await error(controls.reportStatus, "report_unavailable");
        return;
      }
      await route.fulfill({
        headers,
        json: {
          month: url.searchParams.get("month"),
          transaction_count: "7",
          currencies: [
            {
              currency: "USD",
              transaction_count: "7",
              outflows: "2184.2000",
              inflows: "4539.9000",
              net: "2355.7000",
              categories: [],
            },
          ],
        },
      });
      return;
    }
    if (resource === "categories" || resource === "payment-methods") {
      const status = resource === "categories" ? controls.categoriesStatus : controls.methodsStatus;
      if (status !== 200) {
        await error(
          status,
          status === 503
            ? resource === "categories"
              ? "category_unavailable"
              : "payment_method_unavailable"
            : "not_found",
        );
        return;
      }
      await route.fulfill({
        headers,
        json:
          resource === "categories"
            ? { categories: controls.categories }
            : { payment_methods: controls.methods },
      });
      return;
    }
    const records = ledgerRecords.get(ledgerId) ?? [];
    ledgerRecords.set(ledgerId, records);
    if (resource !== "transactions") {
      await error(404, "not_found");
      return;
    }
    if (parts[7] === "evidence") {
      await route.fulfill({ headers, json: { items: [], next_cursor: null } });
      return;
    }
    if (request.method() === "GET") {
      if (!id) controls.reads.history += 1;
      else controls.reads.detail += 1;
      const failure = controls.readFailure;
      controls.readFailure = undefined;
      if (failure) {
        try {
          await controls.readGate?.waiting;
          await error(failure.status, failure.code);
        } finally {
          controls.reads.finished += 1;
        }
        return;
      }
      if (!id) {
        controls.historyPaths.push(url.pathname + url.search);
        controls.fixedList &&=
          url.searchParams.get("status") === "confirmed" &&
          url.searchParams.get("limit") === "50" &&
          [...url.searchParams.keys()].every((key) =>
            [
              "status",
              "limit",
              "cursor",
              "date_from",
              "date_to",
              "direction",
              "category_id",
            ].includes(key),
          );
        const from = url.searchParams.get("date_from"),
          to = url.searchParams.get("date_to"),
          direction = url.searchParams.get("direction"),
          category = url.searchParams.get("category_id"),
          status = url.searchParams.get("status") ?? "all";
        const query = JSON.stringify([ledgerId, from, to, direction, category, status, "50"]);
        const cursor = url.searchParams.get("cursor");
        const anchor = cursor ? cursors.get(cursor) : undefined;
        if (cursor && (!anchor || anchor.query !== query)) {
          await error(400, "invalid_request");
          return;
        }
        const matches = records
          .filter(
            (row) =>
              (!from || row.occurred_on >= from) &&
              (!to || row.occurred_on <= to) &&
              (!direction || row.direction === direction) &&
              (status === "all" || row.status === status) &&
              (!category ||
                row.allocations.some(
                  (allocation) => allocation.category_id.toLowerCase() === category.toLowerCase(),
                )) &&
              (!anchor ||
                row.occurred_on < anchor.occurred_on ||
                (row.occurred_on === anchor.occurred_on && row.id < anchor.id)),
          )
          .sort((a, b) => b.occurred_on.localeCompare(a.occurred_on) || b.id.localeCompare(a.id));
        const next = matches.length > 50 ? `page_50_${cursors.size}` : null;
        if (next)
          cursors.set(next, { query, occurred_on: matches[49].occurred_on, id: matches[49].id });
        const result = { transactions: matches.slice(0, 50).map(summary), next_cursor: next };
        try {
          await controls.readGate?.waiting;
          await route.fulfill({ headers, json: result });
        } finally {
          controls.reads.finished += 1;
        }
      } else {
        const detail = records.find((row) => row.id === id);
        const result = detail && structuredClone(detail);
        try {
          await controls.readGate?.waiting;
          if (!result) await error(404, "not_found");
          else await route.fulfill({ headers, json: result });
        } finally {
          controls.reads.finished += 1;
        }
      }
      return;
    }
    const json =
      request.postData() === null ? undefined : (request.postDataJSON() as Record<string, unknown>);
    controls.writes.push({ method: request.method(), path: url.pathname, json });
    const failure = controls.failure;
    controls.failure = undefined;
    if (failure?.status && failure.status >= 400 && failure.status < 500) {
      await error(failure.status, failure.code ?? "validation_error");
      return;
    }
    let result = records.find((row) => row.id === id);
    if (!id) {
      result = saved(json as Partial<TransactionDetail>);
      records.push(result);
    } else if (result && parts[7] === "void") result.status = "voided";
    else if (result && parts[7] === "items") {
      const item = result.items.find((row) => row.id === parts[8]);
      if (!item) return error(404, "not_found");
      if (request.method() === "DELETE") result.items = result.items.filter((row) => row !== item);
      else {
        item.category_id = json!.category_id as string | null;
        item.user_confirmed = true;
      }
    } else if (result) Object.assign(result, json);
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
  const auth = await provider(context, {
    ...actor,
    ...(expiresAt === undefined ? {} : { expiresAt }),
  });
  const backend = await mockMe(context, auth);
  const resources = await financialResources(context, auth);
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("heading", { name: "Today", level: 1 })).toBeVisible();
  await expect(page.locator(".today-skeleton")).toHaveCount(0);
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
  await openNewTransaction(page);
  await expect(page.getByRole("form", { name: "Manual transaction" })).toBeVisible();
  return { auth, backend, resources };
}
export async function enterPurchase(page: Page, amount = "1.0000") {
  await page.getByLabel("Amount", { exact: true }).fill(amount);
  await page.getByLabel("Category", { exact: true }).selectOption(categoryId);
}
export async function moreDetails(page: Page) {
  // The form's own "More" section, not the sidebar's "More" menu.
  const details = page.locator("details.more-details");
  if (!(await details.evaluate((element) => (element as HTMLDetailsElement).open)))
    await details.locator("summary").click();
}
export async function financialValuesAbsentFromPersistence(page: Page, values: string[]) {
  const absent = await page.evaluate((needles) => {
    const persisted = [
      window.location.href,
      JSON.stringify(window.history.state),
      ...Object.values(window.localStorage),
      ...Object.values(window.sessionStorage),
    ].join("\n");
    return needles.every((needle) => !persisted.includes(needle));
  }, values);
  expect(absent).toBe(true);
}

export async function openHistoryFilters(page: Page) {
  if (page.viewportSize()!.width < 1024) {
    const sheet = page.getByRole("dialog", { name: "Filter history", exact: true });
    if (!(await sheet.isVisible()))
      await page.getByRole("button", { name: "Filter", exact: true }).click();
    await expect(sheet).toBeVisible();
  }
  await expect(
    page.getByRole("form", { name: "Filter transaction history", exact: true }),
  ).toBeVisible();
}
export async function closeHistoryFilters(page: Page) {
  const sheet = page.getByRole("dialog", { name: "Filter history", exact: true });
  if (await sheet.isVisible())
    await sheet.getByRole("button", { name: "Close dialog", exact: true }).click();
}
// A History row opens the receipt sheet at phone width, headed by the payment's name;
// wider, the full detail headed "Transaction".
export function detailHeading(page: Page) {
  return page.viewportSize()!.width < 768
    ? page.locator("#receipt-heading")
    : page.getByRole("heading", { name: "Transaction", exact: true });
}

export async function closeDetailPanel(page: Page) {
  const panel = page.getByRole("dialog", { name: "Transaction detail", exact: true });
  if (await panel.isVisible())
    await panel.getByRole("button", { name: "Close dialog", exact: true }).click();
}

// History's multi-value filters are checklists behind a button. Located through markup, not
// roles, because a closed panel hides its checkboxes from the accessibility tree.
function checklist(scope: Page | Locator, label: string) {
  // `has` is matched inside each candidate, so it must start from the page, not from `scope`.
  const page = "page" in scope && typeof scope.page === "function" ? scope.page() : scope;
  return scope.locator(".ui-multiselect").filter({
    has: page.locator(".ui-multiselect-label", { hasText: new RegExp(`^${label}$`) }),
  });
}
// Leave exactly `values` checked.
export async function chooseInChecklist(
  scope: Page | Locator,
  label: string,
  values: readonly string[],
) {
  const list = checklist(scope, label);
  const toggle = list.locator("summary");
  if (!(await list.locator("details").evaluate((element) => (element as HTMLDetailsElement).open)))
    await toggle.click();
  for (const box of await list.locator('input[type="checkbox"][value]').all())
    await box.setChecked(values.includes((await box.getAttribute("value"))!));
  await toggle.click();
}
export function checklistValue(scope: Page | Locator, label: string, value: string) {
  return checklist(scope, label).locator(`input[type="checkbox"][value="${value}"]`);
}
export function checklistOption(scope: Page | Locator, label: string, text: string) {
  return checklist(scope, label).locator("label", { hasText: new RegExp(`^${text}$`) });
}
