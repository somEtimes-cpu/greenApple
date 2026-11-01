import { z } from "zod";
import { BusinessDateSchema, UUIDSchema } from "../transactions/contracts";
import {
  AggregateMagnitudeSchema as magnitude,
  AggregateSignedMoneySchema as signed,
  MonthStringSchema,
  CurrencyReportSchema,
} from "./contracts";

const currency = CurrencyReportSchema.shape.currency;
const dates = { date_from: BusinessDateSchema, date_to: BusinessDateSchema };
const cash = {
  inflows: magnitude,
  outflows: magnitude,
  net: signed,
  transfers_in: magnitude,
  transfers_out: magnitude,
};
const spending = {
  gross: magnitude,
  refunds: magnitude,
  reimbursements: magnitude,
  net: signed,
  over_adjusted: z.boolean(),
};
export const CashFlowSchema = z.strictObject({
  ...dates,
  currencies: z.array(
    z.strictObject({
      ...cash,
      currency,
      months: z.array(z.strictObject({ ...cash, month: MonthStringSchema })).max(24),
    }),
  ),
});
export const PersonalSpendingSchema = z.strictObject({
  ...dates,
  currencies: z.array(
    z.strictObject({
      ...spending,
      currency,
      unattributed_reimbursement: magnitude,
      categories: z.array(
        z.strictObject({
          ...spending,
          category_id: UUIDSchema,
          name: z.string().min(1).max(100),
          is_unclassified: z.boolean(),
        }),
      ),
    }),
  ),
  adjustments: z
    .array(
      z
        .strictObject({
          original_transaction_id: UUIDSchema,
          original_date: BusinessDateSchema,
          currency,
          amount: magnitude,
          relation_id: UUIDSchema.nullable(),
          group_id: UUIDSchema.nullable(),
          counterpart_transaction_id: UUIDSchema.nullable(),
          counterpart_date: BusinessDateSchema,
        })
        .refine((a) =>
          a.relation_id !== null
            ? a.group_id === null && a.counterpart_transaction_id !== null
            : a.group_id !== null && a.counterpart_transaction_id === null,
        ),
    )
    .max(200),
  truncated: z.boolean(),
});
export const MerchantSpendingSchema = z.strictObject({
  ...dates,
  currencies: z.array(
    z.strictObject({
      currency,
      truncated: z.boolean(),
      merchants: z
        .array(
          z.strictObject({
            ...spending,
            merchant_id: UUIDSchema.nullable(),
            name: z.string().min(1).max(255),
          }),
        )
        .max(20),
    }),
  ),
});
export type CashFlow = z.infer<typeof CashFlowSchema>;
export type PersonalSpending = z.infer<typeof PersonalSpendingSchema>;
export type MerchantSpending = z.infer<typeof MerchantSpendingSchema>;
export type ReportView = "cash-flow" | "personal-spending";
export type ReportPeriod = "month" | "3" | "6" | "12";
export type ReportSelection = { view: ReportView; period: ReportPeriod; month: string };

export function parseReportSelection(
  query: URLSearchParams,
  fallbackMonth: string,
): ReportSelection {
  const month = query.get("month");
  const period = query.get("period");
  return {
    view: query.get("view") === "personal-spending" ? "personal-spending" : "cash-flow",
    period: period === "3" || period === "6" || period === "12" ? period : "month",
    month: MonthStringSchema.safeParse(month).success ? month! : fallbackMonth,
  };
}
export function reportUrl(selection: ReportSelection) {
  return `/reports?${new URLSearchParams(selection)}`;
}
export function reportDates(month: string, period: ReportPeriod) {
  MonthStringSchema.parse(month);
  const [year, number] = month.split("-").map(Number);
  const first = Math.max(12, year * 12 + number - (period === "month" ? 1 : Number(period)));
  const days = new Date(`${month}-01T12:00:00Z`);
  days.setUTCMonth(days.getUTCMonth() + 1, 0);
  return {
    date_from: `${String(Math.floor(first / 12)).padStart(4, "0")}-${String((first % 12) + 1).padStart(2, "0")}-01`,
    date_to: `${month}-${String(days.getUTCDate()).padStart(2, "0")}`,
  };
}
