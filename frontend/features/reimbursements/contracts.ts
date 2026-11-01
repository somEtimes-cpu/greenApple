import { z } from "zod";
import {
  BusinessDateSchema,
  DirectionSchema,
  KindSchema,
  UUIDSchema,
} from "../transactions/contracts";
import { TargetAmountInputSchema, TargetCurrencySchema } from "../targets/contracts";

export const GroupStatusSchema = z.enum([
  "open",
  "submitted",
  "partially_reimbursed",
  "reimbursed",
  "closed",
  "cancelled",
]);
export const ClaimStatusSchema = z.enum([
  "planned",
  "submitted",
  "approved",
  "partially_approved",
  "rejected",
  "personal",
  "unresolved",
]);
export const amountInput = TargetAmountInputSchema;
const positiveAmount = amountInput.refine((value) => /[1-9]/.test(value));
const money = amountInput;
const aggregateMoney = z
  .string()
  .refine((value) => /^(?:0|[1-9][0-9]*)(?:\.[0-9]{1,4})?$/.exec(value)?.[0] === value);
const difference = z
  .string()
  .refine((value) => /^-?(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,4})?$/.exec(value)?.[0] === value);
const timestamp = z.iso.datetime({ offset: true });
const name = z
  .string()
  .trim()
  .refine(
    (value) =>
      Array.from(value).length >= 1 &&
      Array.from(value).length <= 255 &&
      !/[\p{Cc}\p{Cs}]/u.test(value),
  );
const description = z
  .string()
  .transform((value) => value.replace(/\r\n?/g, "\n").trim())
  .refine(
    (value) =>
      Array.from(value).length <= 4000 && !/[\p{Cs}\p{Cc}]/u.test(value.replace(/[\n\t]/g, "")),
  )
  .nullable()
  .transform((value) => value || null);
const metadata = z.strictObject({
  name,
  description,
  start_date: BusinessDateSchema.nullable(),
  end_date: BusinessDateSchema.nullable(),
  currency: TargetCurrencySchema,
});
export const GroupInputSchema = metadata.refine(
  (value) => !value.start_date || !value.end_date || value.start_date <= value.end_date,
);
export type GroupInput = z.infer<typeof GroupInputSchema>;
export const GroupSummarySchema = z.strictObject({
  id: UUIDSchema,
  ledger_id: UUIDSchema,
  name: z.string(),
  description: z.string().nullable(),
  group_type: z.string().nullable(),
  start_date: BusinessDateSchema.nullable(),
  end_date: BusinessDateSchema.nullable(),
  status: GroupStatusSchema,
  currency: TargetCurrencySchema,
  submitted_amount: money.nullable(),
  approved_amount: money.nullable(),
  reimbursed_amount: money,
  created_by_user_id: UUIDSchema.nullable(),
  created_at: timestamp,
  updated_at: timestamp,
  closed_at: timestamp.nullable(),
  difference: difference.nullable(),
});
const counterpart = z.strictObject({
  id: UUIDSchema,
  occurred_on: BusinessDateSchema,
  merchant_display_name: z.string().nullable(),
  amount: money,
  currency: TargetCurrencySchema,
  direction: DirectionSchema,
  transaction_kind: KindSchema,
  status: z.enum(["confirmed", "voided"]),
});
export const ExpenseSchema = z.strictObject({
  transaction_id: UUIDSchema,
  reimbursable_amount: money,
  claim_status: ClaimStatusSchema,
  created_at: timestamp,
  active: z.boolean(),
  counterpart,
});
export const PaymentSchema = z.strictObject({
  transaction_id: UUIDSchema,
  applied_amount: positiveAmount,
  created_at: timestamp,
  active: z.boolean(),
  kind_warning: z.boolean(),
  counterpart,
});
export const GroupDetailSchema = GroupSummarySchema.extend({
  expense_total: aggregateMoney,
  expenses: z.array(ExpenseSchema).max(100),
  payments: z.array(PaymentSchema).max(100),
  next_expense_cursor: UUIDSchema.nullable(),
  next_payment_cursor: UUIDSchema.nullable(),
});
export const PaymentResultSchema = GroupDetailSchema.extend({ kind_warning: z.boolean() });
export const GroupPageSchema = z.strictObject({
  items: z.array(GroupSummarySchema).max(100),
  next_cursor: UUIDSchema.nullable(),
});
export const StatusInputSchema = z
  .strictObject({
    status: z.enum(["submitted", "closed", "cancelled"]),
    submitted_amount: amountInput.optional(),
    approved_amount: amountInput.nullable().optional(),
  })
  .refine(
    (value) =>
      value.status === "submitted" ||
      (value.submitted_amount === undefined && value.approved_amount === undefined),
  );
export const ExpenseInputSchema = z.strictObject({
  reimbursable_amount: amountInput.optional(),
  claim_status: ClaimStatusSchema.optional(),
});
export const PaymentInputSchema = z.strictObject({ applied_amount: positiveAmount });
export type GroupStatus = z.infer<typeof GroupStatusSchema>;
export type GroupSummary = z.infer<typeof GroupSummarySchema>;
export type GroupDetail = z.infer<typeof GroupDetailSchema>;
export type Expense = z.infer<typeof ExpenseSchema>;
export type Payment = z.infer<typeof PaymentSchema>;
export type GroupPage = z.infer<typeof GroupPageSchema>;
export type StatusInput = z.infer<typeof StatusInputSchema>;
export type MemberKind = "expenses" | "payments";
export const activeStatuses: GroupStatus[] = [
  "open",
  "submitted",
  "partially_reimbursed",
  "reimbursed",
];
export const statusLabel = (status: string) =>
  status.charAt(0).toUpperCase() + status.slice(1).replaceAll("_", " ");
export function isEmpty(group: GroupDetail) {
  return (
    !group.expenses.length &&
    !group.payments.length &&
    !group.next_expense_cursor &&
    !group.next_payment_cursor
  );
}
export function lifecycle(status: GroupStatus) {
  return {
    submit: activeStatuses.includes(status),
    approve: activeStatuses.includes(status) && status !== "open",
    close: activeStatuses.includes(status),
    cancel: activeStatuses.includes(status),
    putMember: status !== "cancelled",
  };
}
