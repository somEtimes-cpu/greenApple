import { z } from "zod";
import { ApiFailure } from "../../lib/api";
import type { ResourceRequest } from "../transactions/api";
import { UUIDSchema } from "../transactions/contracts";
import {
  GroupDetailSchema,
  GroupInputSchema,
  GroupPageSchema,
  GroupStatusSchema,
  StatusInputSchema,
  ExpenseInputSchema,
  PaymentInputSchema,
  PaymentResultSchema,
  type GroupInput,
  type GroupStatus,
  type MemberKind,
  type StatusInput,
} from "./contracts";

function checked<T>(schema: z.ZodType<T>, value: unknown): T {
  const parsed = schema.safeParse(value);
  if (!parsed.success) throw new ApiFailure("contract");
  return parsed.data;
}
function path(ledgerId: string, groupId?: string) {
  checked(UUIDSchema, ledgerId);
  if (groupId) checked(UUIDSchema, groupId);
  return `/api/v1/ledgers/${ledgerId}/reimbursements${groupId ? `/${groupId}` : ""}`;
}
function owned<T extends { ledger_id: string; id: string }>(
  result: T,
  ledgerId: string,
  groupId?: string,
): T {
  if (result.ledger_id !== ledgerId || (groupId && result.id !== groupId))
    throw new ApiFailure("contract");
  return result;
}
export async function listClaims(
  request: ResourceRequest,
  ledgerId: string,
  status: GroupStatus,
  cursor?: string,
) {
  const query = new URLSearchParams({ status: checked(GroupStatusSchema, status), limit: "20" });
  if (cursor) query.set("cursor", checked(UUIDSchema, cursor));
  const page = checked(
    GroupPageSchema,
    await request({
      path: `${path(ledgerId)}?${query}`,
      schema: GroupPageSchema,
      cache: "no-store",
    }),
  );
  for (const item of page.items) {
    owned(item, ledgerId);
    if (item.status !== status) throw new ApiFailure("contract");
  }
  return page;
}
export async function getClaim(
  request: ResourceRequest,
  ledgerId: string,
  id: string,
  cursors: { expense_cursor?: string; payment_cursor?: string } = {},
) {
  const query = new URLSearchParams({ member_limit: "50" });
  for (const [key, value] of Object.entries(cursors))
    if (value) query.set(key, checked(UUIDSchema, value));
  return owned(
    checked(
      GroupDetailSchema,
      await request({
        path: `${path(ledgerId, id)}?${query}`,
        schema: GroupDetailSchema,
        cache: "no-store",
      }),
    ),
    ledgerId,
    id,
  );
}
export async function saveClaim(
  request: ResourceRequest,
  ledgerId: string,
  input: GroupInput,
  id?: string,
) {
  return owned(
    checked(
      GroupDetailSchema,
      await request({
        path: path(ledgerId, id),
        method: id ? "PATCH" : "POST",
        json: checked(GroupInputSchema, input),
        schema: GroupDetailSchema,
        cache: "no-store",
      }),
    ),
    ledgerId,
    id,
  );
}
export async function changeStatus(
  request: ResourceRequest,
  ledgerId: string,
  id: string,
  input: StatusInput,
) {
  return owned(
    checked(
      GroupDetailSchema,
      await request({
        path: `${path(ledgerId, id)}/status`,
        method: "POST",
        json: checked(StatusInputSchema, input),
        schema: GroupDetailSchema,
        cache: "no-store",
      }),
    ),
    ledgerId,
    id,
  );
}
export async function putMember(
  request: ResourceRequest,
  ledgerId: string,
  id: string,
  kind: MemberKind,
  transactionId: string,
  input: unknown,
) {
  checked(UUIDSchema, transactionId);
  const json =
    kind === "expenses" ? checked(ExpenseInputSchema, input) : checked(PaymentInputSchema, input);
  const schema = kind === "expenses" ? GroupDetailSchema : PaymentResultSchema;
  return owned(
    checked(
      schema,
      await request({
        path: `${path(ledgerId, id)}/${kind}/${transactionId}`,
        method: "PUT",
        json,
        schema,
        cache: "no-store",
      }),
    ),
    ledgerId,
    id,
  );
}
export async function removeMember(
  request: ResourceRequest,
  ledgerId: string,
  id: string,
  kind: MemberKind,
  transactionId: string,
) {
  checked(UUIDSchema, transactionId);
  return owned(
    checked(
      GroupDetailSchema,
      await request({
        path: `${path(ledgerId, id)}/${kind}/${transactionId}`,
        method: "DELETE",
        schema: GroupDetailSchema,
        cache: "no-store",
      }),
    ),
    ledgerId,
    id,
  );
}
export async function deleteClaim(request: ResourceRequest, ledgerId: string, id: string) {
  return request({
    path: path(ledgerId, id),
    method: "DELETE",
    schema: z.undefined(),
    cache: "no-store",
  });
}
const errorCopy: Record<string, string> = {
  validation_error: "Review the name, dates, currency and amounts before saving.",
  invalid_reimbursement: "Check the transaction direction, currency and claim amount.",
  reimbursement_limit_exceeded:
    "This amount exceeds what is available on the transaction. Review its other claims.",
  reimbursement_conflict:
    "This claim changed or the action is unavailable in its current state. Refresh the claim.",
  transaction_voided: "This transaction has been voided and cannot be added or updated.",
  insufficient_ledger_role: "You do not have permission to change claims in this ledger.",
  not_found: "This claim or transaction is unavailable, or access changed.",
};
export function claimError(error: unknown) {
  return (
    (error instanceof ApiFailure && error.code && errorCopy[error.code]) ||
    "The operation could not be confirmed. Review the saved claim before trying again."
  );
}
export function definiteRejection(error: unknown) {
  return (
    error instanceof ApiFailure &&
    error.kind === "http" &&
    [400, 403, 404, 409, 413, 415, 422].includes(error.status ?? 0)
  );
}
