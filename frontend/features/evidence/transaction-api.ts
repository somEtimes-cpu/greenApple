import { ApiFailure } from "../../lib/api";
import { UUIDSchema } from "../transactions/contracts";
import type { EvidenceRequest } from "./api";
import { EvidenceListSchema, TransactionEvidenceLinkSchema } from "./contracts";

function root(ledgerId: string, transactionId: string) {
  if (![ledgerId, transactionId].every((id) => UUIDSchema.safeParse(id).success))
    throw new ApiFailure("contract");
  return `/api/v1/ledgers/${ledgerId}/transactions/${transactionId}/evidence`;
}
export async function listTransactionEvidence(
  request: EvidenceRequest,
  ledgerId: string,
  transactionId: string,
  signal: AbortSignal,
  options: { cursor?: string; bundleIds?: string[] } = {},
) {
  const { cursor, bundleIds } = options;
  if (
    (cursor && !UUIDSchema.safeParse(cursor).success) ||
    (bundleIds &&
      (cursor ||
        bundleIds.length < 1 ||
        bundleIds.length > 20 ||
        new Set(bundleIds).size !== bundleIds.length ||
        bundleIds.some((id) => !UUIDSchema.safeParse(id).success)))
  )
    throw new ApiFailure("contract");
  const query = new URLSearchParams({ limit: "20" });
  if (cursor) query.set("cursor", cursor);
  if (bundleIds) query.set("bundle_ids", bundleIds.join(","));
  const page = await request({
    path: `${root(ledgerId, transactionId)}?${query}`,
    schema: EvidenceListSchema,
    signal,
    cache: "no-store",
  });
  if (
    bundleIds &&
    (page.next_cursor !== null || page.items.some((item) => !bundleIds.includes(item.id)))
  )
    throw new ApiFailure("contract");
  return page;
}
async function change(
  request: EvidenceRequest,
  ledgerId: string,
  transactionId: string,
  bundleId: string,
  signal: AbortSignal,
  method: "PUT" | "DELETE",
) {
  if (!UUIDSchema.safeParse(bundleId).success) throw new ApiFailure("contract");
  const link = await request({
    path: `${root(ledgerId, transactionId)}/${bundleId}`,
    method,
    schema: TransactionEvidenceLinkSchema,
    signal,
    cache: "no-store",
  });
  if (link.transaction_id !== transactionId || link.evidence_bundle_id !== bundleId)
    throw new ApiFailure("contract");
  return link;
}
export function attachTransactionEvidence(
  request: EvidenceRequest,
  ledgerId: string,
  transactionId: string,
  bundleId: string,
  signal: AbortSignal,
) {
  return change(request, ledgerId, transactionId, bundleId, signal, "PUT");
}
export function detachTransactionEvidence(
  request: EvidenceRequest,
  ledgerId: string,
  transactionId: string,
  bundleId: string,
  signal: AbortSignal,
) {
  return change(request, ledgerId, transactionId, bundleId, signal, "DELETE");
}
