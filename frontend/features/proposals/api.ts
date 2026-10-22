import { ApiFailure } from "../../lib/api";
import type { EvidenceRequest } from "../evidence/api";
import { TransactionDetailSchema, UUIDSchema } from "../transactions/contracts";
import { ProposalViewSchema } from "./contracts";
function path(ledgerId: string, proposalId: string) {
  if (!UUIDSchema.safeParse(ledgerId).success || !UUIDSchema.safeParse(proposalId).success)
    throw new ApiFailure("contract");
  return `/api/v1/ledgers/${ledgerId}/proposals/${proposalId}`;
}
export async function getProposal(
  request: EvidenceRequest,
  ledgerId: string,
  proposalId: string,
  signal: AbortSignal,
) {
  const result = await request({
    path: path(ledgerId, proposalId),
    schema: ProposalViewSchema,
    cache: "no-store",
    signal,
  });
  if (result.id !== proposalId) throw new ApiFailure("contract");
  return result;
}
export async function acceptProposal(
  request: EvidenceRequest,
  ledgerId: string,
  proposalId: string,
  json: Record<string, unknown>,
  signal: AbortSignal,
) {
  return request({
    path: `${path(ledgerId, proposalId)}/accept`,
    method: "POST",
    json,
    schema: TransactionDetailSchema,
    cache: "no-store",
    signal,
  });
}
export async function rejectProposal(
  request: EvidenceRequest,
  ledgerId: string,
  proposalId: string,
  signal: AbortSignal,
) {
  const result = await request({
    path: `${path(ledgerId, proposalId)}/reject`,
    method: "POST",
    schema: ProposalViewSchema,
    cache: "no-store",
    signal,
  });
  if (result.id !== proposalId) throw new ApiFailure("contract");
  return result;
}
