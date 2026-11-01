import { z } from "zod";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import { UUIDSchema } from "../transactions/contracts";

export const ExportOptionsSchema = z
  .strictObject({
    format: z.enum(["csv", "json"]),
    date_from: z.iso.date(),
    date_to: z.iso.date(),
  })
  .refine((value) => value.date_from <= value.date_to);
export type ExportOptions = z.infer<typeof ExportOptionsSchema>;

export function exportTransactions(
  request: <T>(options: ApiRequest<T>) => Promise<T>,
  ledgerId: string,
  options: ExportOptions,
  signal: AbortSignal,
) {
  if (!UUIDSchema.safeParse(ledgerId).success || !ExportOptionsSchema.safeParse(options).success)
    throw new ApiFailure("contract");
  return request({
    path: `/api/v1/ledgers/${ledgerId}/exports/transactions?${new URLSearchParams({ ...options, include_voided: "false" })}`,
    responseType: options.format,
    schema: z.custom<Blob>((value) => value instanceof Blob),
    signal,
    cache: "no-store",
  });
}

export function exportFilename(options: ExportOptions) {
  return `transactions-${options.date_from}-${options.date_to}.${options.format}`;
}
