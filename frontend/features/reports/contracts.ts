import { z } from "zod";
import { UUIDSchema } from "../transactions/contracts";

z.config({ jitless: true });
const exact = (pattern: RegExp, value: string) => pattern.exec(value)?.[0] === value;
export const MonthStringSchema = z
  .string()
  .refine((value) => exact(/[0-9]{4}-(?:0[1-9]|1[0-2])/, value) && !value.startsWith("0000"));
export const CountStringSchema = z
  .string()
  .refine(
    (value) =>
      exact(/(?:0|[1-9][0-9]{0,18})/, value) &&
      (value.length < 19 || value <= "9223372036854775807"),
  );
export const AggregateMagnitudeSchema = z
  .string()
  .refine((value) => exact(/(?:0|[1-9][0-9]{0,33})\.[0-9]{4}/, value));
export const AggregateSignedMoneySchema = z
  .string()
  .refine((value) => exact(/-?(?:0|[1-9][0-9]{0,33})\.[0-9]{4}/, value) && value !== "-0.0000");
export const CategoryReportSchema = z.strictObject({
  category_id: UUIDSchema.refine((value) => value === value.toLowerCase()),
  name: z.string().min(1).max(100),
  direction_scope: z.enum(["inflow", "outflow", "both"]),
  is_active: z.boolean(),
  is_unclassified: z.boolean(),
  inflows: AggregateMagnitudeSchema,
  outflows: AggregateMagnitudeSchema,
  net: AggregateSignedMoneySchema,
});
export const CurrencyReportSchema = z.strictObject({
  currency: z.string().refine((value) => exact(/[A-Z]{3}/, value)),
  transaction_count: CountStringSchema,
  inflows: AggregateMagnitudeSchema,
  outflows: AggregateMagnitudeSchema,
  net: AggregateSignedMoneySchema,
  categories: z.array(CategoryReportSchema),
});
export const MonthlyReportSchema = z.strictObject({
  month: MonthStringSchema,
  transaction_count: CountStringSchema,
  currencies: z.array(CurrencyReportSchema),
});
export type MonthString = z.infer<typeof MonthStringSchema>;
export type CountString = z.infer<typeof CountStringSchema>;
export type AggregateMagnitude = z.infer<typeof AggregateMagnitudeSchema>;
export type AggregateSignedMoney = z.infer<typeof AggregateSignedMoneySchema>;
export type CategoryReport = z.infer<typeof CategoryReportSchema>;
export type CurrencyReport = z.infer<typeof CurrencyReportSchema>;
export type MonthlyReport = z.infer<typeof MonthlyReportSchema>;

export function monthForLedger(now: Date, timezone: string): MonthString {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: timezone,
    calendar: "gregory",
    numberingSystem: "latn",
    year: "numeric",
    month: "2-digit",
  }).formatToParts(now);
  const year = parts.find((part) => part.type === "year")?.value.padStart(4, "0");
  const month = parts.find((part) => part.type === "month")?.value;
  return MonthStringSchema.parse(`${year}-${month}`);
}
