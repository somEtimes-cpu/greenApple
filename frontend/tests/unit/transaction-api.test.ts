import { expect, test, vi } from "vitest";
import { z } from "zod";
import { ApiFailure, requestApi } from "../../lib/api";
import {
  createTransaction,
  getTransaction,
  listCategories,
  listPaymentMethods,
  listTransactions,
  patchTransaction,
  patchTransactionItem,
  voidTransaction,
  isDefiniteRejection,
  transactionError,
} from "../../features/transactions/api";
const id = "00000000-0000-4000-8000-000000000001";
const time = "2026-10-08T12:34:56.123456Z";
const summary = {
  id,
  direction: "outflow",
  transaction_kind: "purchase",
  amount: "1.0000",
  currency: "USD",
  occurred_on: "2024-02-29",
  occurred_at: null,
  merchant_display_name: null,
  source_name: null,
  payment_method_id: null,
  status: "confirmed",
  created_at: time,
  updated_at: time,
};
const detail = { ...summary, notes: null, allocations: [] };

test("seven scoped operations use fixed paths, no-store, full response validation and bodyless void", async () => {
  const requests: unknown[] = [];
  const request = async <T>(options: import("../../lib/api").ApiRequest<T>) => {
    requests.push({
      path: options.path,
      method: options.method,
      json: options.json,
      cache: options.cache,
      signal: options.signal,
    });
    const payload = options.path.includes("categories?")
      ? { categories: [] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
        : options.path.includes("transactions?")
          ? { transactions: [summary], next_cursor: null }
          : detail;
    const result = options.schema.safeParse(payload);
    if (!result.success) throw new ApiFailure("contract");
    return result.data;
  };
  const signal = new AbortController().signal;
  const body = { amount: "1.0000" };
  const results = await Promise.allSettled([
    listTransactions(request, id, signal, "opaque_-ABC"),
    getTransaction(request, id, id, signal),
    createTransaction(request, id, body, signal),
    patchTransaction(request, id, id, body, signal),
    voidTransaction(request, id, id, signal),
    listCategories(request, id, signal),
    listPaymentMethods(request, id, signal),
  ]);
  expect(results.every((result) => result.status === "fulfilled")).toBe(true);
  const root = `/api/v1/ledgers/${id}`;
  const expected = [
    {
      path: `${root}/transactions?status=confirmed&limit=50&cursor=opaque_-ABC`,
      method: "GET",
      json: undefined,
    },
    { path: `${root}/transactions/${id}`, method: "GET", json: undefined },
    { path: `${root}/transactions`, method: "POST", json: body },
    { path: `${root}/transactions/${id}`, method: "PATCH", json: body },
    { path: `${root}/transactions/${id}/void`, method: "POST", json: undefined },
    { path: `${root}/categories?status=all`, method: "GET", json: undefined },
    { path: `${root}/payment-methods?status=all`, method: "GET", json: undefined },
  ].map((entry) => ({ ...entry, cache: "no-store", signal }));
  expect(JSON.stringify(requests) === JSON.stringify(expected)).toBe(true);
});
test.each(["bad", `${id}/void`, `${id}?private=1`, `${id}\n`])(
  "rejects unsafe identifiers before request (case %#)",
  async (bad) => {
    const request = vi.fn();
    await expect(getTransaction(request, bad, id)).rejects.toMatchObject({ kind: "contract" });
    await expect(voidTransaction(request, id, bad)).rejects.toMatchObject({ kind: "contract" });
    expect(request).not.toHaveBeenCalled();
  },
);
test.each(["", "a".repeat(1025), "a&direction=inflow", "a=", "a\n"])(
  "rejects arbitrary cursor query content (case %#)",
  async (cursor) => {
    const request = vi.fn();
    await expect(listTransactions(request, id, undefined, cursor)).rejects.toMatchObject({
      kind: "contract",
    });
    expect(request).not.toHaveBeenCalled();
  },
);
test("history list sends applied date, direction and category filters with its page cursor", async () => {
  const request = vi.fn().mockResolvedValue({ transactions: [], next_cursor: null });
  const signal = new AbortController().signal;
  await listTransactions(request, id, signal, "opaque_-ABC", {
    date_from: "2024-02-29",
    date_to: "2024-03-01",
    direction: "outflow",
    category_id: id,
  });
  const options = request.mock.calls[0][0];
  expect(options.path.split("?")[0]).toBe(`/api/v1/ledgers/${id}/transactions`);
  expect(Object.fromEntries(new URLSearchParams(options.path.split("?")[1]))).toEqual({
    status: "confirmed",
    limit: "50",
    cursor: "opaque_-ABC",
    date_from: "2024-02-29",
    date_to: "2024-03-01",
    direction: "outflow",
    category_id: id,
  });
  expect(options.signal).toBe(signal);
  expect(options.cache).toBe("no-store");
});
test("mutations reject malformed success via the installed transport", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json(summary)));
  const credential = {
    accessToken: "synthetic",
    principal: "synthetic",
    revision: 1,
    expiresAt: Date.now() + 10000,
  };
  const request = <T>(options: import("../../lib/api").ApiRequest<T>) =>
    requestApi(options, {
      readCredential: async () => credential,
      reconcile: () => {},
      isCurrent: () => true,
    });
  try {
    await expect(createTransaction(request, id, {})).rejects.toMatchObject({ kind: "contract" });
  } finally {
    vi.unstubAllGlobals();
  }
});
test("only allowlisted expected four-hundred outcomes are definite rejection", () => {
  expect(isDefiniteRejection(new ApiFailure("http", 422, "allocation_total_mismatch"))).toBe(true);
  for (const failure of [
    new Error("private-sentinel"),
    new ApiFailure("http", 422),
    new ApiFailure("contract"),
    new ApiFailure("cancelled"),
    new ApiFailure("unavailable"),
    new ApiFailure("http", 500, "internal_error"),
    new ApiFailure("unavailable", 503, "transaction_unavailable"),
    new ApiFailure("http", 409, "unexpected"),
  ]) {
    expect(isDefiniteRejection(failure)).toBe(false);
    expect(transactionError(failure).includes("private-sentinel")).toBe(false);
  }
  expect(
    transactionError(new ApiFailure("http", 422, "allocation_total_mismatch")).includes(
      "Allocations",
    ),
  ).toBe(true);
  expect(z.config().jitless).toBe(true);
});

test("item PATCH validates identifiers and explicit category before using the private detail boundary", async () => {
  const item = {
    id,
    item_order: 0,
    raw_description: "Synthetic eggs",
    quantity: null,
    unit_price: null,
    total_amount: "1.0000",
    category_id: null,
    user_confirmed: true,
  };
  const request = vi.fn().mockResolvedValue({ ...detail, items: [item] });
  const signal = new AbortController().signal;
  await patchTransactionItem(request, id, id, id, null, signal);
  expect(request.mock.lastCall![0]).toMatchObject({
    path: `/api/v1/ledgers/${id}/transactions/${id}/items/${id}`,
    method: "PATCH",
    json: { category_id: null },
    cache: "no-store",
    signal,
  });
  await expect(patchTransactionItem(request, id, id, "../bad", null)).rejects.toMatchObject({
    kind: "contract",
  });
  await expect(patchTransactionItem(request, id, id, id, "bad")).rejects.toMatchObject({
    kind: "contract",
  });
  expect(request).toHaveBeenCalledOnce();
  request.mockResolvedValue({ ...detail, items: [] });
  await expect(patchTransactionItem(request, id, id, id, null)).rejects.toMatchObject({
    kind: "contract",
  });
});

test("financial-link conflicts explain how to unlock a claim member transaction", () => {
  expect(transactionError(new ApiFailure("http", 409, "transaction_relations_conflict"))).toContain(
    "Remove its claim or refund links",
  );
});
