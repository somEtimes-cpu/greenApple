import { z } from "zod";
import {
  BusinessDateSchema,
  DirectionSchema,
  UUIDSchema,
  type TransactionSummary,
} from "./contracts";

const rangeError = "End date must be on or after start date.";
export const HistoryFiltersSchema = z
  .strictObject({
    date_from: BusinessDateSchema.optional(),
    date_to: BusinessDateSchema.optional(),
    direction: DirectionSchema.optional(),
    category_id: UUIDSchema.transform((value) => value.toLowerCase()).optional(),
  })
  .refine(
    (filters) => !filters.date_from || !filters.date_to || filters.date_from <= filters.date_to,
    { path: ["date_to"], message: rangeError },
  );
export type HistoryFilters = Readonly<z.infer<typeof HistoryFiltersSchema>>;
export type HistoryFilterDraft = {
  date_from: string;
  date_to: string;
  direction: TransactionSummary["direction"] | "";
  category_id: string;
};
export type HistoryFilterErrors = Partial<Record<keyof HistoryFilterDraft, string>>;

export function validateHistoryFilters(
  draft: HistoryFilterDraft,
): { tag: "valid"; filters: HistoryFilters } | { tag: "invalid"; errors: HistoryFilterErrors } {
  const result = HistoryFiltersSchema.safeParse(
    Object.fromEntries(Object.entries(draft).filter(([, value]) => value !== "")),
  );
  if (result.success) return { tag: "valid", filters: Object.freeze(result.data) };
  const errors: HistoryFilterErrors = {};
  const messages = {
    date_from: "Enter a valid date (YYYY-MM-DD).",
    date_to: "Enter a valid date (YYYY-MM-DD).",
    direction: "Choose Money in, Money out or All directions.",
    category_id: "Choose an available category or All categories.",
  };
  for (const field of ["date_from", "date_to", "direction", "category_id"] as const) {
    const issue = result.error.issues.find((item) => item.path[0] === field);
    if (issue) errors[field] = issue.message === rangeError ? rangeError : messages[field];
  }
  return { tag: "invalid", errors };
}
