import { z } from "zod";
import { BusinessDateSchema, DirectionSchema, KindSchema, UUIDSchema } from "./contracts";

const rangeError = "End date must be on or after start date.";
const id = UUIDSchema.transform((value) => value.toLowerCase());
const ids = z.union([id, z.array(id).min(1).max(20)]).transform((value) => {
  if (typeof value === "string") return value;
  const unique = [...new Set(value)].sort();
  return unique.length === 1 ? unique[0] : Object.freeze(unique);
});
const amount = z
  .string()
  .refine((value) => /^(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,4})?$/.exec(value)?.[0] === value);
export const reimbursementStatuses = [
  "open",
  "submitted",
  "partially_reimbursed",
  "reimbursed",
  "closed",
  "cancelled",
] as const;
const reimbursement = z
  .string()
  .refine(
    (value) =>
      value === "any" ||
      value === "none" ||
      (value.startsWith("group:") && UUIDSchema.safeParse(value.slice(6)).success) ||
      reimbursementStatuses.some((status) => value === `status:${status}`),
  )
  .transform((value) => value.toLowerCase());
export const MerchantQuerySchema = z
  .string()
  .max(255)
  .refine((value) => !/[\p{Cc}\p{Cs}]/u.test(value));
export const HistoryFiltersSchema = z
  .strictObject({
    date_from: BusinessDateSchema.optional(),
    date_to: BusinessDateSchema.optional(),
    direction: DirectionSchema.optional(),
    category_id: ids.optional(),
    merchant_id: ids.optional(),
    payment_method_id: ids.optional(),
    merchant_q: MerchantQuerySchema.refine((value) => value.length > 0).optional(),
    kind: KindSchema.optional(),
    status: z.enum(["all", "confirmed", "voided"]).optional(),
    amount_min: amount.optional(),
    amount_max: amount.optional(),
    has_evidence: z.enum(["true", "false"]).optional(),
    reimbursement: reimbursement.optional(),
    refund_linked: z.enum(["true", "false"]).optional(),
  })
  .refine(
    (filters) => !filters.date_from || !filters.date_to || filters.date_from <= filters.date_to,
    { path: ["date_to"], message: rangeError },
  );
export type HistoryFilters = Readonly<z.infer<typeof HistoryFiltersSchema>>;
export type HistoryFilterField = keyof HistoryFilters;
export type HistoryFilterDraft = {
  date_from: string;
  date_to: string;
  direction: "inflow" | "outflow" | "";
  category_id: string | readonly string[];
} & Partial<
  Record<
    Exclude<
      HistoryFilterField,
      "date_from" | "date_to" | "direction" | "category_id" | "merchant_id" | "payment_method_id"
    >,
    string
  >
> & {
    merchant_id?: string | readonly string[];
    payment_method_id?: string | readonly string[];
  };
export type HistoryFilterErrors = Partial<Record<HistoryFilterField, string>>;
export const historyFilterFields = Object.keys(HistoryFiltersSchema.shape) as HistoryFilterField[];
export const repeatedHistoryFields = new Set<HistoryFilterField>([
  "category_id",
  "merchant_id",
  "payment_method_id",
]);
export function selectedHistoryIds(
  value: string | readonly string[] | undefined,
): readonly string[] {
  return typeof value === "string" ? (value ? [value] : []) : (value ?? []);
}
export function historyFilterDraft(filters: HistoryFilters = {}): HistoryFilterDraft {
  return { date_from: "", date_to: "", direction: "", category_id: "", ...filters };
}
export function historyFilterParams(filters: HistoryFilters): URLSearchParams {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined)
      for (const entry of Array.isArray(value) ? value : [value]) query.append(key, entry);
  }
  return query;
}
export function parseHistoryQuery(query: URLSearchParams) {
  const input: Record<string, unknown> = {};
  for (const key of query.keys()) {
    if (key === "filter_ledger") continue;
    if (!historyFilterFields.includes(key as HistoryFilterField)) return null;
    const values = query.getAll(key);
    if (!repeatedHistoryFields.has(key as HistoryFilterField) && values.length !== 1) return null;
    input[key] = values.length === 1 ? values[0] : values;
  }
  const result = HistoryFiltersSchema.safeParse(input);
  return result.success ? Object.freeze(result.data) : null;
}
export function validateHistoryFilters(
  draft: HistoryFilterDraft,
): { tag: "valid"; filters: HistoryFilters } | { tag: "invalid"; errors: HistoryFilterErrors } {
  const result = HistoryFiltersSchema.safeParse(
    Object.fromEntries(
      Object.entries(draft).filter(
        ([, value]) => value !== "" && (!Array.isArray(value) || value.length),
      ),
    ),
  );
  if (result.success) return { tag: "valid", filters: Object.freeze(result.data) };
  const errors: HistoryFilterErrors = {};
  for (const field of historyFilterFields) {
    const issue = result.error.issues.find((item) => item.path[0] === field);
    if (!issue) continue;
    const messages: Partial<Record<HistoryFilterField, string>> = {
      date_from: "Enter a valid date (YYYY-MM-DD).",
      date_to: "Enter a valid date (YYYY-MM-DD).",
      amount_min: "Enter a non-negative amount with up to 15 integer and 4 decimal digits.",
      amount_max: "Enter a non-negative amount with up to 15 integer and 4 decimal digits.",
      merchant_q: "Enter up to 255 characters without control characters.",
    };
    errors[field] =
      issue.message === rangeError
        ? rangeError
        : (messages[field] ??
          (repeatedHistoryFields.has(field)
            ? "Choose up to 20 valid selections."
            : "Choose an available filter value."));
  }
  return { tag: "invalid", errors };
}
