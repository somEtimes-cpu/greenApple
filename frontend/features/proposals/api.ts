import { ApiFailure } from "../../lib/api";
import type { EvidenceRequest } from "../evidence/api";
import {
  ItemConfirmationsSchema,
  TransactionDetailSchema,
  UUIDSchema,
} from "../transactions/contracts";
import { ProposalViewSchema, TextProposalInputSchema } from "./contracts";
export async function createTextProposal(
  request: EvidenceRequest,
  ledgerId: string,
  text: string,
  signal: AbortSignal,
) {
  const input = TextProposalInputSchema.safeParse({ text });
  if (!UUIDSchema.safeParse(ledgerId).success || !input.success) throw new ApiFailure("contract");
  const result = await request({
    path: `/api/v1/ledgers/${ledgerId}/proposals`,
    method: "POST",
    json: input.data,
    schema: ProposalViewSchema,
    cache: "no-store",
    signal,
  });
  if (
    result.origin !== "natural_language" ||
    result.evidence_bundle_id !== null ||
    result.status !== "pending"
  )
    throw new ApiFailure("contract");
  return result;
}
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
  if (Object.hasOwn(json, "items") && !ItemConfirmationsSchema.safeParse(json.items).success)
    throw new ApiFailure("contract");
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
