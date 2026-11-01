import type { Mapping, Profile, Rule } from "../features/learned/contracts";
import type { CategoryList } from "../features/transactions/contracts";

export const ledgerId = "00000000-0000-4000-8000-000000000002";
export const categoryId = "00000000-0000-4000-8000-000000000011";
export const secondCategoryId = "00000000-0000-4000-8000-000000000012";
export const ruleId = "00000000-0000-4000-8000-000000000201";
export const mappingId = "00000000-0000-4000-8000-000000000202";
export const merchantId = "00000000-0000-4000-8000-000000000203";
export const newRuleId = "00000000-0000-4000-8000-000000000204";
const timestamp = "2026-11-01T12:00:00.123456Z";
export const categories: CategoryList["categories"] = [
  {
    id: categoryId,
    name: "Ordinary",
    direction_scope: "both",
    is_active: true,
    is_system: false,
    sort_order: 1,
    created_at: timestamp,
    updated_at: timestamp,
  },
];
categories.push({ ...categories[0], id: secondCategoryId, name: "Unclassified", is_system: true });
export function rule(overrides: Partial<Rule> = {}): Rule {
  return {
    id: ruleId,
    concept_key: "skincare",
    preferred_category_id: categoryId,
    source: "learned",
    confidence: "0.7500",
    observation_count: 3,
    created_by_user_id: null,
    created_at: timestamp,
    updated_at: timestamp,
    ...overrides,
  };
}
export function mapping(): Mapping {
  return {
    id: mappingId,
    merchant_id: merchantId,
    merchant_name: "Synthetic pharmacy",
    descriptor_example: "Face cream",
    preferred_category_id: categoryId,
    category_name: "Ordinary",
    observation_count: 3,
    correction_count: 0,
    confidence: "0.7500",
    last_seen_at: timestamp,
  };
}
export function profile(): Profile {
  return {
    merchant_id: merchantId,
    merchant_name: "Synthetic pharmacy",
    as_of: "2026-11-01",
    categories: [
      {
        category_id: categoryId,
        category_name: "Ordinary",
        transaction_count: 3,
        share: "0.66666667",
      },
    ],
  };
}
