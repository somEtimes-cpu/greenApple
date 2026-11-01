import {
  GroupSummarySchema,
  type GroupDetail,
  type GroupSummary,
} from "../features/reimbursements/contracts";
import type { TransactionDetail } from "../features/transactions/contracts";
export const ledgerId = "00000000-0000-4000-8000-000000000002";
export const claimId = "00000000-0000-4000-8000-000000000101";
export const expenseId = "00000000-0000-4000-8000-000000000102";
export const secondExpenseId = "00000000-0000-4000-8000-000000000103";
export const paymentId = "00000000-0000-4000-8000-000000000104";
export const timestamp = "2026-10-08T12:00:00.123456Z";
export function claim(overrides: Partial<GroupDetail> = {}): GroupDetail {
  return {
    id: claimId,
    ledger_id: ledgerId,
    name: "Chicago trip",
    description: null,
    group_type: null,
    start_date: "2026-10-08",
    end_date: "2026-10-10",
    status: "open",
    currency: "USD",
    submitted_amount: null,
    approved_amount: null,
    reimbursed_amount: "0.0000",
    created_by_user_id: "00000000-0000-4000-8000-000000000001",
    created_at: timestamp,
    updated_at: timestamp,
    closed_at: null,
    expense_total: "0.0000",
    difference: null,
    expenses: [],
    payments: [],
    next_expense_cursor: null,
    next_payment_cursor: null,
    ...overrides,
  };
}
export function claimSummary(group: GroupDetail): GroupSummary {
  const summary: Partial<GroupDetail> = { ...group };
  delete summary.expense_total;
  delete summary.expenses;
  delete summary.payments;
  delete summary.next_expense_cursor;
  delete summary.next_payment_cursor;
  return GroupSummarySchema.parse(summary);
}
export function expense(
  overrides: Partial<GroupDetail["expenses"][number]> = {},
): GroupDetail["expenses"][number] {
  return {
    transaction_id: expenseId,
    reimbursable_amount: "75.0001",
    claim_status: "planned",
    active: true,
    created_at: timestamp,
    counterpart: {
      id: expenseId,
      amount: "100.0000",
      currency: "USD",
      direction: "outflow",
      transaction_kind: "purchase",
      status: "confirmed",
      occurred_on: "2026-10-08",
      merchant_display_name: "Synthetic hotel",
    },
    ...overrides,
  };
}
export function payment(): GroupDetail["payments"][number] {
  return {
    transaction_id: paymentId,
    applied_amount: "50.0000",
    active: true,
    created_at: timestamp,
    kind_warning: true,
    counterpart: {
      id: paymentId,
      amount: "50.0000",
      currency: "USD",
      direction: "inflow",
      transaction_kind: "income",
      status: "confirmed",
      occurred_on: "2026-10-10",
      merchant_display_name: "Synthetic employer",
    },
  };
}
export function memberTransaction(member = expense().counterpart): TransactionDetail {
  return {
    ...member,
    source_name: null,
    occurred_at: null,
    payment_method_id: null,
    created_at: timestamp,
    updated_at: timestamp,
    notes: null,
    allocations: [],
    items: [],
  };
}
