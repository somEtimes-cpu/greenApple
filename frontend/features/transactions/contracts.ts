import { z } from "zod";
import { parseWireMoney } from "./money";

// Direct feature imports must also respect the production nonce CSP.
z.config({ jitless: true });
export const UUIDSchema = z
  .string()
  .refine(
    (value) =>
      /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}/.exec(
        value,
      )?.[0] === value,
  );
export const BusinessDateSchema = z.iso.date().refine((value) => !value.startsWith("0000"));
const timestamp = z.iso
  .datetime()
  .refine(
    (value) =>
      /T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z/.exec(value)?.[0] === value.slice(10) &&
      !value.startsWith("0000"),
  );
const money = z.string().refine((value) => parseWireMoney(value) !== null);
const nullableText = z.string().nullable();
export const DirectionSchema = z.enum(["inflow", "outflow"]);
export const KindSchema = z.enum([
  "purchase",
  "income",
  "refund",
  "reimbursement",
  "transfer",
  "adjustment",
]);
export const CursorSchema = z
  .string()
  .min(1)
  .max(1024)
  .refine((value) => /^[A-Za-z0-9_-]+/.exec(value)?.[0] === value);
export const TransactionSummarySchema = z.strictObject({
  id: UUIDSchema,
  direction: DirectionSchema,
  transaction_kind: KindSchema,
  amount: money,
  currency: z.string(),
  occurred_on: BusinessDateSchema,
  occurred_at: timestamp.nullable(),
  merchant_display_name: nullableText,
  source_name: nullableText,
  payment_method_id: UUIDSchema.nullable(),
  status: z.enum(["confirmed", "voided"]),
  created_at: timestamp,
  updated_at: timestamp,
});
export const TransactionDetailSchema = TransactionSummarySchema.extend({
  notes: nullableText,
  allocations: z.array(z.strictObject({ category_id: UUIDSchema, amount: money })),
  items: z
    .array(
      z.strictObject({
        id: UUIDSchema,
        item_order: z.number().int().nonnegative(),
        raw_description: z.string().min(1).max(1024),
        display_name: z.string().min(1).max(120).nullable().optional(),
        quantity: money.nullable(),
        unit_price: money.nullable(),
        total_amount: money.nullable(),
        category_id: UUIDSchema.nullable(),
        user_confirmed: z.boolean(),
      }),
    )
    .max(500)
    .default([]),
});
export const ItemCategoryPatchSchema = z.strictObject({ category_id: UUIDSchema.nullable() });
export const ItemConfirmationsSchema = z
  .array(
    ItemCategoryPatchSchema.extend({
      item_order: z.number().int().nonnegative(),
    }),
  )
  .max(500)
  .refine((items) => new Set(items.map((item) => item.item_order)).size === items.length);
export type ItemConfirmation = z.infer<typeof ItemConfirmationsSchema>[number];
export const TransactionListSchema = z.strictObject({
  transactions: z.array(TransactionSummarySchema),
  next_cursor: CursorSchema.nullable(),
});
export const CategoryListSchema = z.strictObject({
  categories: z.array(
    z.strictObject({
      id: UUIDSchema,
      name: z.string(),
      direction_scope: z.enum(["inflow", "outflow", "both"]),
      is_active: z.boolean(),
      is_system: z.boolean(),
      sort_order: z.number().int(),
      created_at: timestamp,
      updated_at: timestamp,
    }),
  ),
});
export const PaymentMethodListSchema = z.strictObject({
  payment_methods: z.array(
    z
      .strictObject({
        id: UUIDSchema,
        type: z.enum(["cash", "card"]),
        network: nullableText,
        nickname: nullableText,
        last_four: z
          .string()
          .refine((value) => /^[0-9]{4}/.exec(value)?.[0] === value)
          .nullable(),
        institution: nullableText,
        active: z.boolean(),
        created_at: timestamp,
        updated_at: timestamp,
      })
      .refine((value) =>
        value.type === "card"
          ? value.last_four !== null
          : value.last_four === null && value.network === null && value.institution === null,
      ),
  ),
});
export type TransactionSummary = z.infer<typeof TransactionSummarySchema>;
export type TransactionDetail = z.infer<typeof TransactionDetailSchema>;
export type TransactionList = z.infer<typeof TransactionListSchema>;
export type CategoryList = z.infer<typeof CategoryListSchema>;
export type PaymentMethodList = z.infer<typeof PaymentMethodListSchema>;
