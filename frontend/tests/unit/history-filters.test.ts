import { expect, test } from "vitest";
import {
  HistoryFiltersSchema,
  validateHistoryFilters,
  type HistoryFilterDraft,
} from "../../features/transactions/history-filters";

const categoryId = "abcdef01-2345-4678-9abc-def012345678";
const blank: HistoryFilterDraft = { date_from: "", date_to: "", direction: "", category_id: "" };

test.each([
  [blank, {}],
  [{ ...blank, date_from: "2024-02-29" }, { date_from: "2024-02-29" }],
  [{ ...blank, date_to: "2024-02-29" }, { date_to: "2024-02-29" }],
  [
    { ...blank, date_from: "2024-02-29", date_to: "2024-02-29" },
    { date_from: "2024-02-29", date_to: "2024-02-29" },
  ],
  [{ ...blank, direction: "inflow" }, { direction: "inflow" }],
  [{ ...blank, direction: "outflow" }, { direction: "outflow" }],
  [{ ...blank, category_id: categoryId.toUpperCase() }, { category_id: categoryId }],
] satisfies [HistoryFilterDraft, Record<string, string>][])(
  "validates a complete filter draft and omits blank fields (case %#)",
  (draft, filters) => {
    expect(validateHistoryFilters(draft)).toEqual({ tag: "valid", filters });
    expect(HistoryFiltersSchema.parse(filters)).toEqual(filters);
  },
);

test.each(["2023-02-29", "2024-04-31", "0000-01-01", "2024-2-09", "2024-02-29T00:00:00Z"])(
  "rejects a non-business date in either bound (%s)",
  (date) => {
    for (const field of ["date_from", "date_to"] as const) {
      const result = validateHistoryFilters({ ...blank, [field]: date });
      expect(result.tag).toBe("invalid");
      if (result.tag === "invalid") expect(result.errors[field]).toBeTruthy();
      expect(HistoryFiltersSchema.safeParse({ [field]: date }).success).toBe(false);
    }
  },
);

test("rejects a reversed range without changing the draft", () => {
  const draft = { ...blank, date_from: "2026-10-16", date_to: "2026-10-15" };
  const result = validateHistoryFilters(draft);
  expect(result.tag).toBe("invalid");
  if (result.tag === "invalid")
    expect(result.errors.date_from || result.errors.date_to).toBeTruthy();
  expect(draft).toEqual({ ...blank, date_from: "2026-10-16", date_to: "2026-10-15" });
  expect(
    HistoryFiltersSchema.safeParse({ date_from: draft.date_from, date_to: draft.date_to }).success,
  ).toBe(false);
});

test.each(["out", "income", "OUTFLOW", "outflow ", "", null])(
  "accepts only the exact direction enum at the query boundary (case %#)",
  (direction) => {
    expect(HistoryFiltersSchema.safeParse({ direction }).success).toBe(false);
  },
);

test.each(["not-a-uuid", `${categoryId}extra`, `${categoryId}\n`])(
  "rejects an invalid category UUID (case %#)",
  (category_id) => {
    const result = validateHistoryFilters({ ...blank, category_id });
    expect(result.tag).toBe("invalid");
    if (result.tag === "invalid") expect(result.errors.category_id).toBeTruthy();
    expect(HistoryFiltersSchema.safeParse({ category_id }).success).toBe(false);
  },
);

test("canonicalizes a category UUID at the query boundary", () => {
  expect(HistoryFiltersSchema.parse({ category_id: categoryId.toUpperCase() })).toEqual({
    category_id: categoryId,
  });
});
