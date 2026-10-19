import { expect, test } from "vitest";
import {
  eligibleCategory,
  fallbackCategory,
  eligibleMethod,
  paymentLabel,
} from "../../features/transactions/references";
const id = "00000000-0000-4000-8000-000000000001";
const category = {
  id,
  name: "Unclassified",
  direction_scope: "both" as const,
  is_system: true,
  is_active: true,
  sort_order: 0,
  created_at: "2026-10-08T00:00:00Z",
  updated_at: "2026-10-08T00:00:00Z",
};
const method = {
  id,
  type: "cash" as const,
  nickname: null,
  network: null,
  last_four: null,
  institution: null,
  active: true,
  created_at: category.created_at,
  updated_at: category.updated_at,
};
test("fallback requires every protected property and one unambiguous actual row", () => {
  expect(fallbackCategory([category])?.id === id).toBe(true);
  for (const change of [
    { is_system: false },
    { is_active: false },
    { direction_scope: "inflow" as const },
    { name: "Other" },
  ])
    expect(fallbackCategory([{ ...category, ...change }]) === null).toBe(true);
  expect(fallbackCategory([]) === null && fallbackCategory([category, category]) === null).toBe(
    true,
  );
});
test("category eligibility respects scope, protected state and exact inactive retention", () => {
  const ordinary = { ...category, name: "Ordinary", is_system: false, is_active: false };
  const baseline = [{ category_id: id, amount: "1.0000" }];
  expect(eligibleCategory(ordinary, "outflow", "1", baseline)).toBe(true);
  expect(eligibleCategory(ordinary, "outflow", "1.0001", baseline)).toBe(false);
  expect(
    eligibleCategory({ ...ordinary, direction_scope: "inflow" }, "outflow", "1", baseline),
  ).toBe(false);
  expect(eligibleCategory({ ...category, is_system: false }, "outflow", "1", baseline)).toBe(false);
  expect(eligibleCategory({ ...ordinary, is_active: true }, "outflow", "1", [])).toBe(true);
});
test("methods retain only original inactive IDs and display safe explicit types", () => {
  expect(eligibleMethod({ ...method, active: false }, id)).toBe(true);
  expect(eligibleMethod({ ...method, active: false }, null)).toBe(false);
  expect(paymentLabel(method).startsWith("Cash")).toBe(true);
  expect(
    paymentLabel({ ...method, type: "card", nickname: "Cash", last_four: "1234" }).includes("Card"),
  ).toBe(true);
  expect(
    paymentLabel({ ...method, type: "card", nickname: "Cash", last_four: "1234" }).includes(
      "••1234",
    ),
  ).toBe(true);
});
