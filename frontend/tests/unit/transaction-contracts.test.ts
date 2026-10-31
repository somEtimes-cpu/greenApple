import { expect, test } from "vitest";
import {
  CategoryListSchema,
  PaymentMethodListSchema,
  TransactionDetailSchema,
  TransactionListSchema,
  TransactionSummarySchema,
  ItemConfirmationsSchema,
} from "../../features/transactions/contracts";
const id = "00000000-0000-4000-8000-000000000001";
const time = "2026-10-08T12:34:56.123456Z";
const summary = {
  id,
  direction: "outflow",
  transaction_kind: "purchase",
  amount: "1.0000",
  currency: "USD",
  occurred_on: "2024-02-29",
  occurred_at: time,
  merchant_display_name: null,
  source_name: null,
  payment_method_id: null,
  status: "confirmed",
  created_at: time,
  updated_at: time,
};
const detail = { ...summary, notes: null, allocations: [{ category_id: id, amount: "1.0000" }] };
const category = {
  id,
  name: "Category",
  direction_scope: "both",
  is_active: true,
  is_system: false,
  sort_order: 0,
  created_at: time,
  updated_at: time,
};
const method = {
  id,
  type: "cash",
  network: null,
  nickname: null,
  institution: null,
  last_four: null,
  active: true,
  created_at: time,
  updated_at: time,
};

test("accepts real read shapes without losing microseconds or server order", () => {
  expect(TransactionSummarySchema.safeParse(summary).success).toBe(true);
  expect(TransactionDetailSchema.safeParse(detail).success).toBe(true);
  expect(
    TransactionListSchema.safeParse({ transactions: [summary], next_cursor: "opaque_ABC-123" })
      .success,
  ).toBe(true);
  expect(
    CategoryListSchema.safeParse({
      categories: [category, { ...category, id: "00000000-0000-4000-8000-000000000002" }],
    }).success,
  ).toBe(true);
  const parsed = PaymentMethodListSchema.safeParse({
    payment_methods: [method, { ...method, type: "card", last_four: "1234" }],
  });
  expect(parsed.success && parsed.data.payment_methods[0].type === "cash").toBe(true);
  const result = TransactionDetailSchema.safeParse(detail);
  expect(result.success && result.data.occurred_at === time).toBe(true);
});
test.each([
  { amount: 1 },
  { amount: "01.0000" },
  { amount: "1.0000\n" },
  { id: "bad" },
  { occurred_on: "2023-02-29" },
  { occurred_on: "0000-01-01" },
  { occurred_on: "2024-04-31" },
  { occurred_at: "2026-10-08T12:34:56" },
  { occurred_at: "2026-10-08T24:00:00.000000Z" },
  { occurred_at: "2026-10-08T12:34:56.1234567Z" },
  { status: "pending" },
  { direction: "out" },
  { transaction_kind: "expense" },
  { ledger_id: id },
  { receipt: true },
  { notes: undefined },
])("rejects malformed or authority-bearing detail (case %#)", (change) => {
  expect(TransactionDetailSchema.safeParse({ ...detail, ...change }).success).toBe(false);
});

const item = {
  id,
  item_order: 0,
  raw_description: "Synthetic eggs",
  quantity: "1.0000",
  unit_price: null,
  total_amount: "0.1250",
  category_id: null,
  user_confirmed: false,
};
test("detail items validate exact nullable decimals and old detail responses remain readable", () => {
  expect(TransactionDetailSchema.parse(detail).items).toEqual([]);
  expect(TransactionDetailSchema.parse({ ...detail, items: [item] }).items).toEqual([item]);
});
test.each([
  { total_amount: 0.125 },
  { quantity: "1e2" },
  { unit_price: "-1.0000" },
  { item_order: -1 },
  { category_id: "foreign" },
  { user_confirmed: 1 },
  { ledger_id: id },
])("rejects malformed item response (case %#)", (change) => {
  expect(
    TransactionDetailSchema.safeParse({ ...detail, items: [{ ...item, ...change }] }).success,
  ).toBe(false);
});
test("confirmation payload enforces explicit nullable categories, unique orders and a bounded list", () => {
  expect(ItemConfirmationsSchema.safeParse([{ item_order: 0, category_id: null }]).success).toBe(
    true,
  );
  for (const input of [
    [{ item_order: 0 }],
    [{ item_order: -1, category_id: id }],
    [
      { item_order: 0, category_id: id },
      { item_order: 0, category_id: null },
    ],
    Array.from({ length: 501 }, (_, item_order) => ({ item_order, category_id: null })),
  ])
    expect(ItemConfirmationsSchema.safeParse(input).success).toBe(false);
});
test("keeps summary and detail wrappers distinct and requires nullable fields", () => {
  expect(TransactionSummarySchema.safeParse(detail).success).toBe(false);
  expect(TransactionDetailSchema.safeParse(summary).success).toBe(false);
  const missing: Partial<typeof detail> = { ...detail };
  delete missing.source_name;
  expect(TransactionDetailSchema.safeParse(missing).success).toBe(false);
  expect(
    TransactionListSchema.safeParse({ transactions: [detail], next_cursor: null }).success,
  ).toBe(false);
  expect(CategoryListSchema.safeParse({ payment_methods: [] }).success).toBe(false);
});
test.each(["", "a".repeat(1025), "bad=", "bad?secret", "bad\n"])(
  "rejects malformed opaque cursor (case %#)",
  (next_cursor) => {
    expect(TransactionListSchema.safeParse({ transactions: [], next_cursor }).success).toBe(false);
  },
);
test("legacy aggregates stay readable without write-policy repair", () => {
  expect(
    TransactionDetailSchema.safeParse({
      ...detail,
      currency: "OLD",
      merchant_display_name: "x".repeat(256),
      transaction_kind: "income",
      allocations: Array.from({ length: 101 }, () => ({ category_id: id, amount: "0.0000" })),
    }).success,
  ).toBe(true);
});
test.each([
  { is_active: "true" },
  { sort_order: 0.5 },
  { direction_scope: "any" },
  { id: "bad" },
  { user_id: id },
])("rejects malformed category (case %#)", (change) => {
  expect(CategoryListSchema.safeParse({ categories: [{ ...category, ...change }] }).success).toBe(
    false,
  );
});
test.each([
  { active: 1 },
  { type: "bank" },
  { last_four: "12345" },
  { last_four: 1234 },
  { secret: "private-sentinel" },
])("rejects malformed payment method (case %#)", (change) => {
  expect(
    PaymentMethodListSchema.safeParse({ payment_methods: [{ ...method, ...change }] }).success,
  ).toBe(false);
});
