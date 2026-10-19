import { z } from "zod";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import { MonthStringSchema } from "../reports/contracts";
import { UUIDSchema } from "../transactions/contracts";
import {
  MonthlyTargetSchema,
  TargetAmountInputSchema,
  TargetClearedSchema,
  TargetCurrencySchema,
  TargetNotesSchema,
  TargetSelectionSchema,
  type MonthlyTarget,
  type TargetKey,
} from "./contracts";

export type TargetRequest = <T>(options: ApiRequest<T>) => Promise<T>;
const selectionInput = z.strictObject({ month: MonthStringSchema, currency: TargetCurrencySchema });
const createInput = selectionInput.extend({
  target_amount: TargetAmountInputSchema,
  notes: TargetNotesSchema,
});
const patchInput = z
  .strictObject({
    target_amount: TargetAmountInputSchema.optional(),
    notes: TargetNotesSchema.optional(),
  })
  .refine((value) => value.target_amount !== undefined || value.notes !== undefined);
function path(ledgerId: string, targetId?: string) {
  if (
    !UUIDSchema.safeParse(ledgerId).success ||
    (targetId !== undefined && !UUIDSchema.safeParse(targetId).success)
  )
    throw new ApiFailure("contract");
  return `/api/v1/ledgers/${ledgerId}/monthly-targets${targetId === undefined ? "" : `/${targetId}`}`;
}
function checked<T>(result: z.ZodSafeParseResult<T>): T {
  if (!result.success) throw new ApiFailure("contract");
  return result.data;
}
function sameKey(left: TargetKey, right: TargetKey) {
  return left.month === right.month && left.currency === right.currency;
}

export async function loadMonthlyTarget(
  request: TargetRequest,
  ledgerId: string,
  key: TargetKey,
  signal?: AbortSignal,
) {
  const input = checked(selectionInput.safeParse(key));
  const result = checked(
    TargetSelectionSchema.safeParse(
      await request({
        path: `${path(ledgerId)}?month=${input.month}&currency=${input.currency}`,
        method: "GET",
        schema: TargetSelectionSchema,
        cache: "no-store",
        signal,
      }),
    ),
  );
  if (!sameKey(result, input)) throw new ApiFailure("contract");
  return result;
}
export async function createMonthlyTarget(
  request: TargetRequest,
  ledgerId: string,
  json: { month: string; currency: string; target_amount: string; notes: string | null },
  signal?: AbortSignal,
) {
  const input = checked(createInput.safeParse(json));
  const result = checked(
    MonthlyTargetSchema.safeParse(
      await request({
        path: path(ledgerId),
        method: "POST",
        json: input,
        schema: MonthlyTargetSchema,
        cache: "no-store",
        signal,
      }),
    ),
  );
  if (!sameKey(result, input)) throw new ApiFailure("contract");
  return result;
}
export async function patchMonthlyTarget(
  request: TargetRequest,
  ledgerId: string,
  baseline: MonthlyTarget,
  json: { target_amount?: string; notes?: string | null },
  signal?: AbortSignal,
) {
  const original = checked(MonthlyTargetSchema.safeParse(baseline));
  const input = checked(patchInput.safeParse(json));
  const result = checked(
    MonthlyTargetSchema.safeParse(
      await request({
        path: path(ledgerId, original.id),
        method: "PATCH",
        json: input,
        schema: MonthlyTargetSchema,
        cache: "no-store",
        signal,
      }),
    ),
  );
  if (result.id !== original.id || !sameKey(result, original)) throw new ApiFailure("contract");
  return result;
}
export async function clearMonthlyTarget(
  request: TargetRequest,
  ledgerId: string,
  targetId: string,
  signal?: AbortSignal,
) {
  return checked(
    TargetClearedSchema.safeParse(
      await request({
        path: path(ledgerId, targetId),
        method: "DELETE",
        schema: TargetClearedSchema,
        cache: "no-store",
        signal,
      }),
    ),
  );
}
export function isDefiniteTargetRejection(error: unknown): boolean {
  if (!(error instanceof ApiFailure) || error.kind !== "http") return false;
  const codes: Record<number, readonly string[]> = {
    400: ["invalid_request"],
    403: ["insufficient_ledger_role", "forbidden"],
    404: ["not_found"],
    409: ["monthly_target_conflict", "monthly_target_state_conflict"],
    413: ["request_body_too_large"],
    415: ["unsupported_media_type"],
    422: ["validation_error"],
  };
  return error.code !== undefined && codes[error.status ?? 0]?.includes(error.code) === true;
}
export function targetError(error: unknown): string {
  if (error instanceof ApiFailure) {
    if (error.status === 409 && error.code === "monthly_target_conflict")
      return "A reference already exists. Check the saved reference before deciding on another action.";
    if (error.status === 409 && error.code === "monthly_target_state_conflict")
      return "The stored reference requires correction.";
    if (error.status === 404)
      return "This reference may have been cleared. Check the saved reference.";
    if (error.status === 422 || error.status === 413)
      return "Review the amount, currency, month and note before saving.";
    if (error.status === 503) return "Reference service is temporarily unavailable.";
  }
  return "The reference operation could not be completed.";
}
