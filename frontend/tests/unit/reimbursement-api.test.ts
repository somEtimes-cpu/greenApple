import { expect, test, vi } from "vitest";
import type { ResourceRequest } from "../../features/transactions/api";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import {
  changeStatus,
  claimError,
  deleteClaim,
  getClaim,
  listClaims,
  putMember,
  removeMember,
  saveClaim,
} from "../../features/reimbursements/api";
import {
  GroupDetailSchema,
  GroupInputSchema,
  GroupPageSchema,
  GroupStatusSchema,
  PaymentInputSchema,
  lifecycle,
} from "../../features/reimbursements/contracts";
import { claim, claimId, claimSummary, expenseId, ledgerId } from "../reimbursement-fixtures";
const input = {
  name: "Trip",
  description: null,
  start_date: null,
  end_date: null,
  currency: "USD",
};
function mockRequest(value: unknown = claim()) {
  const request = vi.fn(async <T>(options: ApiRequest<T>): Promise<T> =>
    options.schema.parse(value),
  );
  return request as typeof request & ResourceRequest;
}
test("all claim operations use ledger paths and validated decimal text", async () => {
  const request = mockRequest();
  await saveClaim(request, ledgerId, input);
  await saveClaim(request, ledgerId, input, claimId);
  await getClaim(request, ledgerId, claimId, { expense_cursor: expenseId });
  await changeStatus(request, ledgerId, claimId, {
    status: "submitted",
    submitted_amount: "75.0001",
  });
  await putMember(request, ledgerId, claimId, "expenses", expenseId, {
    reimbursable_amount: "75.0001",
    claim_status: "planned",
  });
  await removeMember(request, ledgerId, claimId, "expenses", expenseId);
  expect(request.mock.calls.map(([value]) => value.method ?? "GET")).toEqual([
    "POST",
    "PATCH",
    "GET",
    "POST",
    "PUT",
    "DELETE",
  ]);
  expect(
    request.mock.calls.every(
      ([value]) =>
        value.path.startsWith(`/api/v1/ledgers/${ledgerId}/reimbursements`) &&
        value.cache === "no-store",
    ),
  ).toBe(true);
  expect(request.mock.calls[2][0].path).toContain(`expense_cursor=${expenseId}`);
  expect(request.mock.calls[4][0].json).toEqual({
    reimbursable_amount: "75.0001",
    claim_status: "planned",
  });
  await deleteClaim(async (options) => options.schema.parse(undefined), ledgerId, claimId);
});
test("payment responses require warning and never coerce money", async () => {
  const request = mockRequest({ ...claim(), kind_warning: true });
  expect(
    await putMember(request, ledgerId, claimId, "payments", expenseId, {
      applied_amount: "0.0001",
    }),
  ).toMatchObject({ kind_warning: true });
  for (const amount of [0, "0", "-1", "1e2", "0.00001", "01", "1\n", "1000000000000000"]) {
    expect(PaymentInputSchema.safeParse({ applied_amount: amount }).success).toBe(false);
  }
});
test("responses validate nulls, signed difference, currencies, fields and page limits", () => {
  expect(
    GroupDetailSchema.parse({ ...claim(), created_by_user_id: null }).created_by_user_id,
  ).toBeNull();
  expect(
    GroupDetailSchema.parse(claim({ difference: "-0.0001", approved_amount: "0.0000" })).difference,
  ).toBe("-0.0001");
  expect(GroupDetailSchema.safeParse({ ...claim(), reimbursed_amount: 50 }).success).toBe(false);
  expect(GroupDetailSchema.safeParse({ ...claim(), status: "partial" }).success).toBe(false);
  expect(GroupDetailSchema.safeParse({ ...claim(), unexpected: true }).success).toBe(false);
  expect(GroupDetailSchema.safeParse({ ...claim(), currency: "XXX" }).success).toBe(false);
  expect(
    GroupPageSchema.safeParse({
      items: Array.from({ length: 101 }, () => claimSummary(claim())),
      next_cursor: null,
    }).success,
  ).toBe(false);
  const withoutDifference: Record<string, unknown> = claimSummary(claim());
  delete withoutDifference.difference;
  expect(GroupPageSchema.safeParse({ items: [withoutDifference], next_cursor: null }).success).toBe(
    false,
  );
  expect(
    GroupPageSchema.parse({ items: [claimSummary(claim())], next_cursor: null }).items[0]
      .difference,
  ).toBeNull();
  expect(
    GroupPageSchema.parse({
      items: [claimSummary(claim({ difference: "-0.0001" }))],
      next_cursor: null,
    }).items[0].difference,
  ).toBe("-0.0001");
});
test.each([
  { ...input, name: " " },
  { ...input, name: "bad\u0000" },
  { ...input, currency: "usd" },
  { ...input, start_date: "2026-02-30" },
  { ...input, start_date: "2026-10-10", end_date: "2026-10-01" },
  { ...input, description: "x".repeat(4001) },
  { ...input, reimbursed_amount: "1" },
])("invalid creation never reaches transport %#", async (invalid) => {
  const request = mockRequest();
  expect(GroupInputSchema.safeParse(invalid).success).toBe(false);
  await expect(saveClaim(request, ledgerId, invalid)).rejects.toMatchObject({ kind: "contract" });
  expect(request).not.toHaveBeenCalled();
});
test("identity and status mismatch fail closed even with a custom transport", async () => {
  const unchecked =
    (value: unknown) =>
    async <T>() =>
      value as T;
  await expect(
    getClaim(unchecked(claim({ ledger_id: expenseId })), ledgerId, claimId),
  ).rejects.toMatchObject({ kind: "contract" });
  await expect(
    getClaim(unchecked(claim({ id: expenseId })), ledgerId, claimId),
  ).rejects.toMatchObject({ kind: "contract" });
  await expect(
    listClaims(
      unchecked({ items: [claimSummary(claim({ status: "closed" }))], next_cursor: null }),
      ledgerId,
      "open",
    ),
  ).rejects.toMatchObject({ kind: "contract" });
  const request = mockRequest();
  await expect(getClaim(request, "../foreign", claimId)).rejects.toMatchObject({
    kind: "contract",
  });
  expect(request).not.toHaveBeenCalled();
});
test.each(GroupStatusSchema.options)("lifecycle actions for %s mirror the server", (status) => {
  const active = ["open", "submitted", "partially_reimbursed", "reimbursed"].includes(status);
  expect(lifecycle(status)).toEqual({
    submit: active,
    approve: active && status !== "open",
    close: active,
    cancel: active,
    putMember: status !== "cancelled",
  });
});
test.each([
  [409, "reimbursement_conflict", "Refresh the claim"],
  [409, "transaction_voided", "voided"],
  [422, "validation_error", "Review the name"],
  [422, "invalid_reimbursement", "direction, currency"],
  [422, "reimbursement_limit_exceeded", "other claims"],
  [403, "insufficient_ledger_role", "permission"],
  [404, "not_found", "unavailable"],
] as const)("stable private copy for %s %s", (status, code, copy) => {
  expect(claimError(new ApiFailure("http", status, code))).toContain(copy);
  expect(claimError(new Error("private-server-message"))).not.toContain("private-server-message");
});

test("expense aggregates may exceed storage precision while member money remains bounded", () => {
  expect(
    GroupDetailSchema.parse(claim({ expense_total: "1000000000000000.0000" })).expense_total,
  ).toBe("1000000000000000.0000");
  expect(
    GroupDetailSchema.safeParse(claim({ submitted_amount: "1000000000000000.0000" })).success,
  ).toBe(false);
});
