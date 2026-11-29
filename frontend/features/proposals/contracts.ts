import { z } from "zod";
import {
  BusinessDateSchema,
  DirectionSchema,
  KindSchema,
  UUIDSchema,
} from "../transactions/contracts";
import { parseDraftMoney } from "../transactions/money";

export const reviewReasons = [
  "missing_total",
  "missing_date",
  "missing_currency",
  "missing_direction",
  "missing_transaction_kind",
  "unclassified",
  "unknown_category",
  "category_direction_mismatch",
  "allocation_mismatch",
  "unallocated_remainder",
  "amount_differs_from_receipt",
  "currency_differs_from_receipt",
  "item_sum_mismatch",
  "future_date",
  "direction_kind_conflict",
  "unsupported_reimbursement",
  "unknown_payment_method",
  "ambiguous_amount",
  "ambiguous_currency",
] as const;
const money = z
  .string()
  .max(32)
  .regex(/^[0-9]+(?:\.[0-9]{1,4})?$/)
  .transform((value, ctx) => {
    const parsed = parseDraftMoney(value);
    if (parsed.tag !== "valid") {
      ctx.addIssue({ code: "custom", message: "Invalid amount" });
      return z.NEVER;
    }
    return parsed.canonical;
  });
function confidenceUnits(value: string) {
  const [whole, fraction = ""] = value.split(".");
  return BigInt(whole + fraction.padEnd(64, "0"));
}
const confidenceScale = () => BigInt(10) ** BigInt(64);
const confidence = z
  .string()
  .max(64)
  .regex(/^[0-9]+(?:\.[0-9]+)?$/)
  .refine(
    (v) =>
      typeof BigInt === "function" &&
      /^[0-9]+(?:\.[0-9]+)?$/.test(v) &&
      v.length <= 64 &&
      confidenceUnits(v) <= confidenceScale(),
  );
const label = z.string().min(1).max(255);
const source = z.strictObject({
  evidence_file_id: UUIDSchema,
  line_index: z.number().int().nonnegative(),
  bounding_box: z
    .tuple([confidence, confidence, confidence, confidence])
    .refine(
      ([x, y, w, h]) =>
        [x, y, w, h].every((value) => confidence.safeParse(value).success) &&
        confidenceUnits(w) > BigInt(0) &&
        confidenceUnits(h) > BigInt(0) &&
        confidenceUnits(x) + confidenceUnits(w) <= confidenceScale() &&
        confidenceUnits(y) + confidenceUnits(h) <= confidenceScale(),
    )
    .nullable()
    .optional(),
  raw_text: z.string().max(4096).nullable().optional(),
  confidence,
});
const candidate = z
  .strictObject({
    transaction: z.strictObject({
      direction: DirectionSchema.nullable(),
      transaction_kind: KindSchema.nullable(),
      amount: money.nullable(),
      currency: z
        .string()
        .regex(/^[A-Z]{3}$/)
        .nullable(),
      occurred_on: BusinessDateSchema.nullable(),
      merchant_display_name: label.nullable().optional(),
      source_name: label.nullable().optional(),
      payment_method_hint: label.nullable().optional(),
      payment_method_id: UUIDSchema.nullable().optional(),
      notes: z.string().max(4000).nullable().optional(),
    }),
    allocations: z
      .array(
        z.strictObject({
          category_id: UUIDSchema.nullable(),
          category_name: label,
          amount: money,
          confidence,
          rationale_code: z.literal("unclassified").nullable().optional(),
        }),
      )
      .max(100),
    items: z
      .array(
        z.strictObject({
          description: z.string().min(1).max(1024),
          display_name: z.string().min(1).max(120).nullable().optional(),
          quantity: money.nullable().optional(),
          unit_price: money.nullable().optional(),
          total_amount: money.nullable().optional(),
          category_id: UUIDSchema.nullable().optional(),
          confidence,
          sources: z.array(source).max(20).default([]),
        }),
      )
      .max(500)
      .default([]),
    candidate_reimbursement_group_ids: z.array(UUIDSchema).max(100).default([]),
    overall_confidence: confidence.nullable().optional(),
    needs_review: z.boolean(),
    review_reasons: z.array(z.enum(reviewReasons)).max(20).default([]),
  })
  .refine(
    (p) =>
      p.needs_review ||
      [
        p.transaction.amount,
        p.transaction.direction,
        p.transaction.transaction_kind,
        p.transaction.currency,
        p.transaction.occurred_on,
      ].every((v) => v !== null),
  );
export const ProposalViewSchema = z.strictObject({
  id: UUIDSchema,
  evidence_bundle_id: UUIDSchema.nullable(),
  origin: z.enum(["evidence", "natural_language", "manual_assist"]),
  status: z.enum(["pending", "accepted", "rejected", "superseded"]),
  requires_review: z.boolean(),
  overall_confidence: confidence.nullable(),
  created_at: z.iso.datetime(),
  candidate,
});
export type ProposalView = z.infer<typeof ProposalViewSchema>;
export const TextProposalInputSchema = z.strictObject({
  text: z
    .string()
    .min(1)
    .max(4000)
    .refine((value) => value.trim().length > 0),
});
