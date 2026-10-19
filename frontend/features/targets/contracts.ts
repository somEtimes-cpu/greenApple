import { z } from "zod";
import { MonthStringSchema, type MonthString } from "../reports/contracts";
import { UUIDSchema } from "../transactions/contracts";

z.config({ jitless: true });
const exact = (pattern: RegExp, value: string) => pattern.exec(value)?.[0] === value;
export const TargetAmountInputSchema = z
  .string()
  .refine((value) => exact(/(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,4})?/, value));
export const TargetMoneySchema = z
  .string()
  .refine((value) => exact(/(?:0|[1-9][0-9]{0,14})\.[0-9]{4}/, value));
export const TargetCurrencySchema = z
  .string()
  .refine((value) => exact(/[A-Z]{3}/, value) && !["XTS", "XXX"].includes(value));
const notesText = z
  .string()
  .trim()
  .refine((value) => Array.from(value).length <= 500 && !/[\p{Cc}\p{Cs}]/u.test(value));
export const TargetNotesSchema = notesText.nullable().transform((value) => value || null);
const storedNotes = z.union([
  z.null(),
  z
    .string()
    .refine((value) => value !== "" && value === value.trim())
    .pipe(notesText),
]);
const timestamp = z.iso
  .datetime({ precision: 6, offset: false })
  .refine((value) => !value.startsWith("0000"));
export const MonthlyTargetSchema = z.strictObject({
  id: UUIDSchema.refine((value) => value === value.toLowerCase()),
  month: MonthStringSchema,
  currency: TargetCurrencySchema,
  target_amount: TargetMoneySchema,
  notes: storedNotes,
  created_at: timestamp,
  updated_at: timestamp,
});
export const TargetSelectionSchema = z
  .strictObject({
    month: MonthStringSchema,
    currency: TargetCurrencySchema,
    target: MonthlyTargetSchema.nullable(),
  })
  .refine(
    (value) =>
      value.target === null ||
      (value.target.month === value.month && value.target.currency === value.currency),
  );
export const TargetClearedSchema = z.strictObject({ cleared: z.literal(true) });
export type MonthlyTarget = z.infer<typeof MonthlyTargetSchema>;
export type TargetSelection = z.infer<typeof TargetSelectionSchema>;
export type TargetCleared = z.infer<typeof TargetClearedSchema>;
export type TargetKey = { month: MonthString; currency: string };
