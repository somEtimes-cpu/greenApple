import { z } from "zod";
import { ApiFailure } from "../../lib/api";
import type { ResourceRequest } from "./api";
import { BusinessDateSchema, UUIDSchema } from "./contracts";
import { parseWireMoney } from "./money";

export const reasonLabels = {
  same_merchant: "Same merchant",
  similar_merchant: "Similar merchant name",
  same_payment_method: "Same payment method",
  exact_amount: "Amount matches",
  exact_item_total: "An item amount matches",
  recent_purchase: "Purchased within 30 days",
  exact_difference: "Matches the claim’s remaining amount",
  similar_payer: "Payer resembles the claim name or description",
  after_submission: "Payment dated on or after submission",
  open_claim: "Claim is open",
  usual_reimbursable_merchant: "Merchant appears in your previous claims",
  usual_reimbursable_category: "Category appears in your previous claims",
  expenses_total: "These expenses together match this payment",
} as const;
const reason = z.enum(
  Object.keys(reasonLabels) as [keyof typeof reasonLabels, ...(keyof typeof reasonLabels)[]],
);
const money = z.string().refine((value) => parseWireMoney(value) !== null);
const rank = {
  candidate_id: UUIDSchema,
  score: z.string().regex(/^(?:0(?:\.\d{1,4})?|1(?:\.0{1,4})?)$/),
  reasons: z.array(reason).min(1).max(14),
};
const transaction = z
  .strictObject({
    ...rank,
    counterpart: z.strictObject({
      id: UUIDSchema,
      occurred_on: BusinessDateSchema,
      merchant_display_name: z.string().nullable(),
      amount: money,
      currency: z.string().regex(/^[A-Z]{3}$/),
      direction: z.literal("outflow"),
    }),
  })
  .refine((row) => row.candidate_id === row.counterpart.id);
const group = z
  .strictObject({
    ...rank,
    counterpart: z.strictObject({
      id: UUIDSchema,
      name: z.string(),
      currency: z.string().regex(/^[A-Z]{3}$/),
      remaining: money,
    }),
  })
  .refine((row) => row.candidate_id === row.counterpart.id);
export const SuggestionsSchema = z.strictObject({
  refund: z.array(transaction).max(3),
  reimbursement_groups: z.array(group).max(3),
  forgotten_expenses: z.array(transaction).max(5),
});
export type Suggestions = z.infer<typeof SuggestionsSchema>;
export type TransactionSuggestion = Suggestions["refund"][number];
export type GroupSuggestion = Suggestions["reimbursement_groups"][number];
export type SuggestionKind = "refund" | "reimbursement_group" | "forgotten_expense";
function path(ledgerId: string, id: string) {
  if (!UUIDSchema.safeParse(ledgerId).success || !UUIDSchema.safeParse(id).success)
    throw new ApiFailure("contract");
  return `/api/v1/ledgers/${ledgerId}/transactions/${id}`;
}
export async function getSuggestions(
  request: ResourceRequest,
  ledgerId: string,
  id: string,
  currency: string,
) {
  const data = SuggestionsSchema.parse(
    await request({
      path: `${path(ledgerId, id)}/suggestions`,
      schema: SuggestionsSchema,
      cache: "no-store",
    }),
  );
  if (
    [...data.refund, ...data.reimbursement_groups, ...data.forgotten_expenses].some(
      (row) => row.counterpart.currency !== currency,
    )
  )
    throw new ApiFailure("contract");
  return data;
}
export async function dismissSuggestion(
  request: ResourceRequest,
  ledgerId: string,
  id: string,
  kind: SuggestionKind,
  candidateId: string,
) {
  UUIDSchema.parse(candidateId);
  return request({
    path: `${path(ledgerId, id)}/suggestions/dismiss`,
    method: "POST",
    json: { kind, candidate_id: candidateId },
    schema: z.undefined(),
    cache: "no-store",
  });
}
const relation = z.strictObject({
  id: UUIDSchema,
  from_transaction_id: UUIDSchema,
  to_transaction_id: UUIDSchema,
  relation_type: z.literal("refund_of"),
  amount: money,
  user_confirmed: z.literal(true),
  created_at: z.iso.datetime(),
});
export async function linkSuggestedRefund(
  request: ResourceRequest,
  ledgerId: string,
  id: string,
  candidateId: string,
  amount: string,
) {
  UUIDSchema.parse(candidateId);
  if (parseWireMoney(amount) === null || parseWireMoney(amount) === BigInt(0))
    throw new ApiFailure("contract");
  const result = relation.parse(
    await request({
      path: `${path(ledgerId, id)}/relations`,
      method: "POST",
      json: { to_transaction_id: candidateId, relation_type: "refund_of", amount },
      schema: relation,
      cache: "no-store",
    }),
  );
  if (
    result.from_transaction_id !== id ||
    result.to_transaction_id !== candidateId ||
    result.amount !== amount
  )
    throw new ApiFailure("contract");
  return result;
}
