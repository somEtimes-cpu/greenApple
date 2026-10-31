import { expect, test, vi } from "vitest";
import { isDeepStrictEqual } from "node:util";
import {
  editDraft,
  exceedsRequestBodyLimit,
  isDirty,
  newDraft,
  serializeCreate,
  serializePatch,
  validateDraft,
  type Draft,
  type ReferenceState,
} from "../../features/transactions/draft";
import type { TransactionDetail } from "../../features/transactions/contracts";
const id = "00000000-0000-4000-8000-000000000001";
const other = "00000000-0000-4000-8000-000000000002";
const time = "2026-10-08T12:34:56.123456Z";
const ledger = {
  id,
  name: "Ledger",
  role: "owner" as const,
  base_currency: "USD",
  timezone: "America/Chicago",
};
const category = {
  id,
  name: "Ordinary",
  direction_scope: "both" as const,
  is_active: true,
  is_system: false,
  sort_order: 0,
  created_at: time,
  updated_at: time,
};
const refs: ReferenceState = {
  categories: { tag: "ready", data: [category, { ...category, id: other }] },
  methods: { tag: "ready", data: [] },
};
const baseline: TransactionDetail = {
  items: [],
  id,
  direction: "outflow",
  transaction_kind: "purchase",
  amount: "1.0000",
  currency: "USD",
  occurred_on: "2026-10-08",
  occurred_at: time,
  merchant_display_name: "Merchant",
  source_name: "Source",
  payment_method_id: null,
  status: "confirmed",
  notes: "Notes",
  created_at: time,
  updated_at: time,
  allocations: [{ category_id: id, amount: "1.0000" }],
};
function valid(): Draft {
  const draft = newDraft(ledger, new Date("2026-10-08T12:00:00Z"));
  return {
    ...draft,
    fields: { ...draft.fields, amount: "1", occurred_on: "2026-10-08" },
    rows: [{ key: "row", category_id: id, amount: "1" }],
  };
}
function ok(draft: Draft, references = refs) {
  return Object.keys(validateDraft(draft, references).errors).length === 0;
}

test("create defaults are visible proposals and exact payload contains no hidden authority", () => {
  const draft = newDraft(ledger, new Date("2026-01-01T02:00:00Z"));
  expect(
    draft.fields.occurred_on === "2025-12-31" &&
      draft.fields.amount === "" &&
      draft.fields.currency === "USD" &&
      draft.rows.length === 0,
  ).toBe(true);
  expect(
    draft.fields.direction === "outflow" &&
      draft.fields.transaction_kind === "purchase" &&
      draft.fields.occurred_at === "" &&
      draft.fields.notes === "",
  ).toBe(true);
  const result = serializeCreate(valid(), refs);
  expect(
    result.tag === "valid" &&
      isDeepStrictEqual(result.json, {
        direction: "outflow",
        transaction_kind: "purchase",
        amount: "1.0000",
        currency: "USD",
        occurred_on: "2026-10-08",
        occurred_at: null,
        merchant_display_name: null,
        source_name: null,
        payment_method_id: null,
        notes: null,
        allocations: [{ category_id: id, amount: "1.0000" }],
      }),
  ).toBe(true);
});
test.each(["2024-03-10T07:59:00Z", "2024-11-03T07:01:00Z", "2024-02-29T12:00:00Z"])(
  "derives ledger Gregorian day around transitions (case %#)",
  (instant) => {
    const expected = instant.slice(0, 10);
    expect(newDraft(ledger, new Date(instant)).fields.occurred_on === expected).toBe(true);
  },
);
test("unsupported browser zone leaves a manual date and explicit help", () => {
  const draft = newDraft({ ...ledger, timezone: "Unavailable/Zone" }, new Date());
  expect(draft.fields.occurred_on === "" && draft.dateUnavailable).toBe(true);
  const spy = vi.spyOn(Intl, "DateTimeFormat").mockImplementation(() => {
    throw new Error("synthetic");
  });
  try {
    expect(newDraft(ledger, new Date()).dateUnavailable).toBe(true);
  } finally {
    spy.mockRestore();
  }
});
test("positive classification requires current successful Categories even for metadata-only edit", () => {
  const draft = editDraft(baseline);
  draft.fields.notes = "Changed";
  expect(ok(draft)).toBe(true);
  for (const tag of ["loading", "failed"] as const)
    expect(ok(draft, { ...refs, categories: { tag } })).toBe(false);
  expect(ok(draft)).toBe(true);
  expect(draft.fields.notes === "Changed" && draft.rows[0].category_id === id).toBe(true);
});
test("zero requires explicit empty set and no Category lookup", () => {
  const draft = valid();
  draft.fields.amount = "0";
  expect(ok(draft)).toBe(false);
  draft.rows = [];
  expect(ok(draft, { ...refs, categories: { tag: "failed" } })).toBe(true);
  const result = serializeCreate(draft, refs);
  expect(result.tag === "valid" && JSON.stringify(result.json.allocations) === "[]").toBe(true);
});
test.each(["0.9999", "1.0001", "0", "", "1.00000"])(
  "rejects incomplete or unequal positive allocation set (case %#)",
  (amount) => {
    const draft = valid();
    draft.rows[0].amount = amount;
    expect(ok(draft)).toBe(false);
  },
);
test("rejects duplicates and explicit 101 rows without dropping text", () => {
  const draft = valid();
  draft.rows.push({ key: "other", category_id: id, amount: "0.1" });
  expect(ok(draft)).toBe(false);
  draft.rows = Array.from({ length: 101 }, (_, n) => ({
    key: String(n),
    category_id: id,
    amount: "0.01",
  }));
  expect(ok(draft)).toBe(false);
  expect(draft.rows.length === 101).toBe(true);
});
test("inactive equal pair may remain, change is rejected and restoration permitted", () => {
  const references: ReferenceState = {
    ...refs,
    categories: { tag: "ready", data: [{ ...category, is_active: false }] },
  };
  const draft = editDraft(baseline);
  expect(ok(draft, references)).toBe(true);
  draft.rows[0].amount = "1.0001";
  draft.fields.amount = "1.0001";
  expect(ok(draft, references)).toBe(false);
  draft.rows[0].amount = "1";
  draft.fields.amount = "1";
  expect(ok(draft, references)).toBe(true);
  expect(
    ok(draft, {
      ...refs,
      categories: { tag: "ready", data: [{ ...category, direction_scope: "inflow" }] },
    }),
  ).toBe(false);
});
test("complete ordinary set needs no fallback; missing classifications never become Unclassified", () => {
  expect(ok(valid())).toBe(true);
  expect(ok(valid(), { ...refs, categories: { tag: "ready", data: [] } })).toBe(false);
});
test("normalized equality and reordered sets create no PATCH", () => {
  const draft = editDraft({
    ...baseline,
    allocations: [
      { category_id: id, amount: "0.1000" },
      { category_id: other, amount: "0.9000" },
    ],
  });
  draft.rows.reverse();
  draft.fields.amount = "01.0";
  expect(serializePatch(draft, refs).tag === "unchanged" && !isDirty(draft)).toBe(true);
  draft.fields.notes = "Changed";
  expect(isDirty(draft)).toBe(true);
  draft.fields.notes = "Notes";
  expect(serializePatch(draft, refs).tag === "unchanged").toBe(true);
});
test("metadata and kind PATCH omit allocations while financial changes send full set", () => {
  for (const [key, value] of [
    ["notes", "Changed"],
    ["transaction_kind", "adjustment"],
  ] as const) {
    const draft = editDraft(baseline);
    if (key === "notes") draft.fields.notes = value;
    else draft.fields.transaction_kind = "adjustment";
    const result = serializePatch(draft, refs);
    expect(
      result.tag === "valid" && Object.keys(result.json).length === 1 && result.json[key] === value,
    ).toBe(true);
  }
  for (const key of ["amount", "currency", "direction"] as const) {
    const draft = editDraft(baseline);
    if (key === "amount") draft.fields.amount = "2";
    else if (key === "currency") draft.fields.currency = "EUR";
    else draft.fields.direction = "inflow";
    if (key === "amount") draft.rows[0].amount = "2";
    if (key === "direction") draft.fields.transaction_kind = "adjustment";
    const result = serializePatch(draft, refs);
    expect(result.tag === "valid" && Array.isArray(result.json.allocations)).toBe(true);
  }
});
test("five nullable clears send null; legacy untouched text and currency are omitted", () => {
  const draft = editDraft({
    ...baseline,
    payment_method_id: other,
    currency: "legacy",
    merchant_display_name: "x".repeat(300),
  });
  draft.fields.notes = "Changed";
  const legacy = serializePatch(draft, { ...refs, methods: { tag: "failed" } });
  expect(legacy.tag === "valid" && Object.keys(legacy.json).join() === "notes").toBe(true);
  for (const key of [
    "occurred_at",
    "merchant_display_name",
    "source_name",
    "payment_method_id",
    "notes",
  ] as const) {
    const cleared = editDraft({ ...baseline, payment_method_id: other });
    cleared.fields[key] = "";
    const result = serializePatch(cleared, refs);
    expect(result.tag === "valid" && result.json[key] === null).toBe(true);
  }
});
test.each(["purchase", "income", "refund", "reimbursement", "transfer", "adjustment"] as const)(
  "enforces explicit direction-kind matrix (case %#)",
  (kind) => {
    for (const direction of ["inflow", "outflow"] as const) {
      const draft = valid();
      draft.fields.direction = direction;
      draft.fields.transaction_kind = kind;
      const expected =
        kind === "purchase"
          ? direction === "outflow"
          : ["income", "refund", "reimbursement"].includes(kind)
            ? direction === "inflow"
            : true;
      expect(ok(draft) === expected).toBe(true);
    }
  },
);
test.each([
  "2026-02-30T00:00:00Z",
  "2026-10-08T24:00:00Z",
  "2026-10-08T00:00:60Z",
  "2026-10-08T00:00:00-00:00",
  "2026-10-08T00:00:00.1234567Z",
  "0001-01-01T00:00:00+01:00",
  "9999-12-31T23:59:59-01:00",
  "2026-10-08T00:00:00",
  "2026-10-08T00:00:00+24:00",
])("rejects invalid exact instant (case %#)", (instant) => {
  const draft = valid();
  draft.fields.occurred_at = instant;
  expect(ok(draft)).toBe(false);
});
test("precise offset instant normalizes without truncation and stays independent of date", () => {
  const draft = valid();
  draft.fields.occurred_at = "2026-10-09T01:34:56.123456+13:00";
  const result = serializeCreate(draft, refs);
  expect(
    result.tag === "valid" &&
      result.json.occurred_at === time &&
      result.json.occurred_on === "2026-10-08",
  ).toBe(true);
  expect(editDraft(baseline).fields.occurred_at === time).toBe(true);
});
test("text normalization preserves internal spacing, Unicode codepoints and notes lines", () => {
  const draft = valid();
  draft.fields.merchant_display_name = `  ${"😀".repeat(255)}  `;
  draft.fields.source_name = " Both  labels ";
  draft.fields.notes = " a\r\nb\rc\t ";
  const result = serializeCreate(draft, refs);
  expect(
    result.tag === "valid" &&
      result.json.source_name === "Both  labels" &&
      result.json.notes === "a\nb\nc",
  ).toBe(true);
  for (const value of ["x\u0000", "x\n", "\ud800", "😀".repeat(256)]) {
    draft.fields.merchant_display_name = value;
    expect(ok(draft)).toBe(false);
  }
});
test("notes enforce control, codepoint and UTF-8 bounds before serialization", () => {
  const draft = valid();
  draft.fields.notes = "😀".repeat(4000);
  expect(ok(draft)).toBe(true);
  for (const value of ["😀".repeat(4001), "a\u007f", "\ud800", "x".repeat(70000)]) {
    draft.fields.notes = value;
    expect(ok(draft)).toBe(false);
  }
});
test("method selection supports null, current active and exact historical inactive retention", () => {
  const method = {
    id: other,
    type: "cash" as const,
    network: null,
    nickname: null,
    last_four: null,
    institution: null,
    active: false,
    created_at: time,
    updated_at: time,
  };
  const references: ReferenceState = { ...refs, methods: { tag: "ready", data: [method] } };
  const draft = valid();
  expect(ok(draft, { ...refs, methods: { tag: "failed" } })).toBe(true);
  draft.fields.payment_method_id = other;
  expect(ok(draft, references)).toBe(false);
  expect(
    ok(draft, { ...refs, methods: { tag: "ready", data: [{ ...method, active: true }] } }),
  ).toBe(true);
  expect(
    serializePatch(editDraft({ ...baseline, payment_method_id: other }), references).tag ===
      "unchanged",
  ).toBe(true);
});
test("larger valid legacy allocation set may be omitted but replacement must fit 100 rows", () => {
  const categories = Array.from({ length: 101 }, (_, n) => ({
    ...category,
    id: `00000000-0000-4000-8000-${String(n + 1).padStart(12, "0")}`,
  }));
  const references: ReferenceState = { ...refs, categories: { tag: "ready", data: categories } };
  const draft = editDraft({
    ...baseline,
    amount: "1.0100",
    allocations: categories.map((row) => ({ category_id: row.id, amount: "0.0100" })),
  });
  draft.fields.notes = "Changed";
  const result = serializePatch(draft, references);
  expect(result.tag === "valid" && !Object.hasOwn(result.json, "allocations")).toBe(true);
  draft.fields.currency = "EUR";
  expect(ok(draft, references)).toBe(false);
  expect(draft.rows.length === 101).toBe(true);
});

test("new draft changed defaults count as unsaved work", () => {
  const draft = newDraft(ledger, new Date("2026-10-08T12:00:00Z"));
  expect(isDirty(draft)).toBe(false);
  draft.fields.direction = "inflow";
  expect(isDirty(draft)).toBe(true);
});
test.each(["usd\n", "uſd", "USDX", " USD"])(
  "rejects non-ASCII or trailing currency input (case %#)",
  (currency) => {
    const draft = valid();
    draft.fields.currency = currency;
    expect(ok(draft)).toBe(false);
  },
);

test.each(["notes", "allocations", "ordinary"])(
  "metadata PATCH sizes only outgoing fields and preserves omitted history (case %#)",
  (legacy) => {
    const categories = Array.from({ length: legacy === "allocations" ? 1000 : 1 }, (_, n) => ({
      ...category,
      id: `00000000-0000-4000-8000-${String(n + 1).padStart(12, "0")}`,
    }));
    const loaded = {
      ...baseline,
      notes: legacy === "notes" ? "x".repeat(70000) : "Notes",
      amount: legacy === "allocations" ? "10.0000" : "0.0100",
      allocations: categories.map((row) => ({ category_id: row.id, amount: "0.0100" })),
    };
    const original = JSON.stringify(loaded);
    const references: ReferenceState = { ...refs, categories: { tag: "ready", data: categories } };
    const draft = editDraft(loaded);
    draft.fields.merchant_display_name = "  Updated  ";
    const result = serializePatch(draft, references);
    expect(
      result.tag === "valid" &&
        JSON.stringify(result.json) === '{"merchant_display_name":"Updated"}',
    ).toBe(true);
    expect(
      Object.keys(validateDraft(draft, references).errors).length === 0 &&
        JSON.stringify(loaded) === original,
    ).toBe(true);
    draft.fields.merchant_display_name = "Merchant";
    expect(serializePatch(draft, references).tag === "unchanged").toBe(true);
    draft.fields.notes = "x".repeat(4001);
    const invalidText = serializePatch(draft, references);
    expect(invalidText.tag === "invalid" && invalidText.errors.notes === "text").toBe(true);
    if (legacy === "allocations") {
      draft.fields.notes = "Notes";
      draft.fields.currency = "EUR";
      const replacement = serializePatch(draft, references);
      expect(replacement.tag === "invalid" && replacement.errors.allocations === "row_limit").toBe(
        true,
      );
    }
  },
);

test("omitted invalid historical allocations still fail classification validation", () => {
  const draft = editDraft({ ...baseline, allocations: [{ category_id: id, amount: "0.5000" }] });
  draft.fields.merchant_display_name = "Updated";
  const result = serializePatch(draft, refs);
  expect(result.tag === "invalid" && result.errors.allocations === "balance").toBe(true);
});

test("outgoing JSON byte guard accepts exactly 65536 UTF-8 bytes and rejects one byte more", () => {
  const atCap = { notes: "é".repeat(32762) };
  const aboveCap = { notes: atCap.notes + "a" };
  expect(
    Buffer.byteLength(JSON.stringify(atCap), "utf8") === 65536 && !exceedsRequestBodyLimit(atCap),
  ).toBe(true);
  expect(
    Buffer.byteLength(JSON.stringify(aboveCap), "utf8") === 65537 &&
      exceedsRequestBodyLimit(aboveCap),
  ).toBe(true);
  const draft = editDraft(baseline);
  draft.fields.notes = atCap.notes;
  const rejected = serializePatch(draft, refs);
  expect(rejected.tag === "invalid" && rejected.errors.notes === "text").toBe(true);
});

test("unknown proposal direction and kind fail existing validation while manual defaults stay intact", () => {
  const draft = valid();
  draft.fields.direction = "";
  draft.fields.transaction_kind = "";
  const result = serializeCreate(draft, refs);
  expect(result.tag).toBe("invalid");
  if (result.tag === "invalid") {
    expect(result.errors.direction).toBe("direction_kind");
    expect(result.errors.transaction_kind).toBe("direction_kind");
  }
  expect(valid().fields.direction).toBe("outflow");
  expect(valid().fields.transaction_kind).toBe("purchase");
});
