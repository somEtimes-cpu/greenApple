import { z } from "zod";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import {
  CategoryListSchema,
  ItemCategoryPatchSchema,
  CursorSchema,
  PaymentMethodListSchema,
  TransactionDetailSchema,
  TransactionListSchema,
  UUIDSchema,
} from "./contracts";
import {
  HistoryFiltersSchema,
  historyFilterParams,
  MerchantQuerySchema,
  type HistoryFilters,
} from "./history-filters";

export type ResourceRequest = <T>(options: ApiRequest<T>) => Promise<T>;
function ledgerPath(ledgerId: string, transactionId?: string) {
  if (
    !UUIDSchema.safeParse(ledgerId).success ||
    (transactionId !== undefined && !UUIDSchema.safeParse(transactionId).success)
  )
    throw new ApiFailure("contract");
  return `/api/v1/ledgers/${ledgerId}${transactionId === undefined ? "" : `/transactions/${transactionId}`}`;
}
export async function listTransactions(
  request: ResourceRequest,
  ledgerId: string,
  signal?: AbortSignal,
  cursor?: string,
  filters: HistoryFilters = {},
) {
  if (cursor !== undefined && !CursorSchema.safeParse(cursor).success)
    throw new ApiFailure("contract");
  const parsed = HistoryFiltersSchema.safeParse(filters);
  if (!parsed.success) throw new ApiFailure("contract");
  // Voided transactions stay on record but leave History unless a filter asks for them.
  const query = new URLSearchParams({ status: "confirmed", limit: "50" });
  for (const [key, value] of historyFilterParams(parsed.data)) {
    if (key === "status") query.delete("status");
    query.append(key, value);
  }
  if (cursor !== undefined) query.set("cursor", cursor);
  const path = `${ledgerPath(ledgerId)}/transactions?${query}`;
  return request({ path, method: "GET", schema: TransactionListSchema, signal, cache: "no-store" });
}
export async function getTransaction(
  request: ResourceRequest,
  ledgerId: string,
  transactionId: string,
  signal?: AbortSignal,
) {
  return request({
    path: ledgerPath(ledgerId, transactionId),
    method: "GET",
    schema: TransactionDetailSchema,
    signal,
    cache: "no-store",
  });
}
export async function createTransaction(
  request: ResourceRequest,
  ledgerId: string,
  json: Record<string, unknown>,
  signal?: AbortSignal,
) {
  return request({
    path: `${ledgerPath(ledgerId)}/transactions`,
    method: "POST",
    json,
    schema: TransactionDetailSchema,
    signal,
    cache: "no-store",
  });
}
export async function patchTransaction(
  request: ResourceRequest,
  ledgerId: string,
  transactionId: string,
  json: Record<string, unknown>,
  signal?: AbortSignal,
) {
  return request({
    path: ledgerPath(ledgerId, transactionId),
    method: "PATCH",
    json,
    schema: TransactionDetailSchema,
    signal,
    cache: "no-store",
  });
}
export async function voidTransaction(
  request: ResourceRequest,
  ledgerId: string,
  transactionId: string,
  signal?: AbortSignal,
) {
  return request({
    path: `${ledgerPath(ledgerId, transactionId)}/void`,
    method: "POST",
    schema: TransactionDetailSchema,
    signal,
    cache: "no-store",
  });
}
export async function patchTransactionItem(
  request: ResourceRequest,
  ledgerId: string,
  transactionId: string,
  itemId: string,
  categoryId: string | null,
  signal?: AbortSignal,
) {
  const input = ItemCategoryPatchSchema.safeParse({ category_id: categoryId });
  if (!UUIDSchema.safeParse(itemId).success || !input.success) throw new ApiFailure("contract");
  const result = await request({
    path: `${ledgerPath(ledgerId, transactionId)}/items/${itemId}`,
    method: "PATCH",
    json: input.data,
    schema: TransactionDetailSchema,
    signal,
    cache: "no-store",
  });
  if (result.id !== transactionId || !result.items.some((item) => item.id === itemId))
    throw new ApiFailure("contract");
  return result;
}
export async function deleteTransactionItem(
  request: ResourceRequest,
  ledgerId: string,
  transactionId: string,
  itemId: string,
  signal?: AbortSignal,
) {
  if (!UUIDSchema.safeParse(itemId).success) throw new ApiFailure("contract");
  const result = await request({
    path: `${ledgerPath(ledgerId, transactionId)}/items/${itemId}`,
    method: "DELETE",
    schema: TransactionDetailSchema,
    signal,
    cache: "no-store",
  });
  if (result.id !== transactionId || result.items.some((item) => item.id === itemId))
    throw new ApiFailure("contract");
  return result;
}
export async function listCategories(
  request: ResourceRequest,
  ledgerId: string,
  signal?: AbortSignal,
) {
  return request({
    path: `${ledgerPath(ledgerId)}/categories?status=all`,
    method: "GET",
    schema: CategoryListSchema,
    signal,
    cache: "no-store",
  });
}
export async function listPaymentMethods(
  request: ResourceRequest,
  ledgerId: string,
  signal?: AbortSignal,
) {
  return request({
    path: `${ledgerPath(ledgerId)}/payment-methods?status=all`,
    method: "GET",
    schema: PaymentMethodListSchema,
    signal,
    cache: "no-store",
  });
}

const rejectionCopy: Record<number, Record<string, string>> = {
  400: { invalid_request: "The request could not be processed. Review this transaction." },
  401: {
    authentication_required:
      "Session verification is required. Signing out clears this tab's draft.",
    invalid_token: "Session verification is required. Signing out clears this tab's draft.",
  },
  403: { insufficient_ledger_role: "You do not have permission to save changes in this ledger." },
  404: { not_found: "This transaction or a selected reference is unavailable, or access changed." },
  409: {
    transaction_relations_conflict:
      "This transaction has financial links. Remove its claim or refund links before changing the amount, direction or currency.",
    transaction_voided: "This transaction is voided. Load its current read-only detail.",
    transaction_state_conflict:
      "Stored allocations or transaction state need review. Load the latest saved version.",
    allocation_state_conflict:
      "Selected classifications cannot be used. Refresh Categories and review the allocations.",
  },
  413: {
    request_body_too_large:
      "The transaction is too large to save. Review its notes and allocations.",
  },
  415: { unsupported_media_type: "The request format could not be processed." },
  422: {
    validation_error: "Review the fields, references and latest saved version before saving again.",
    allocation_total_mismatch: "Allocations must equal the transaction amount exactly.",
    allocation_category_ineligible: "Review the allocations after refreshing Categories.",
    payment_method_ineligible:
      "The selected payment method cannot be used. Choose an active method or no method.",
  },
};
export function isDefiniteRejection(error: unknown): boolean {
  return (
    error instanceof ApiFailure &&
    error.kind === "http" &&
    !!rejectionCopy[error.status ?? 0]?.[error.code ?? ""]
  );
}
export function transactionError(error: unknown): string {
  if (error instanceof ApiFailure) {
    const copy = rejectionCopy[error.status ?? 0]?.[error.code ?? ""];
    if (copy) return copy;
  }
  return "The operation could not be confirmed. Review the current saved state before another attempt.";
}

export const MerchantListSchema = z.strictObject({
  items: z
    .array(
      z.strictObject({
        id: UUIDSchema,
        name: z.string(),
        transaction_count: z.number().int().nonnegative(),
      }),
    )
    .max(20),
  next_cursor: UUIDSchema.nullable(),
});
export type MerchantList = z.infer<typeof MerchantListSchema>;
export async function listMerchants(
  request: ResourceRequest,
  ledgerId: string,
  q: string,
  signal?: AbortSignal,
) {
  if (!MerchantQuerySchema.safeParse(q).success) throw new ApiFailure("contract");
  const query = new URLSearchParams({ limit: "20" });
  if (q) query.set("query", q);
  return request({
    path: `${ledgerPath(ledgerId)}/merchants?${query}`,
    method: "GET",
    schema: MerchantListSchema,
    signal,
    cache: "no-store",
  });
}
