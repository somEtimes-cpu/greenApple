import type { Suggestions } from "../features/transactions/suggestions-api";
import {
  claimId,
  expenseId,
  memberTransaction,
  payment,
  timestamp,
} from "./reimbursement-fixtures";
export { expenseId, timestamp };
export function incoming() {
  return memberTransaction(payment().counterpart);
}
export function suggestionData(): Suggestions {
  return {
    refund: [
      {
        candidate_id: expenseId,
        score: "0.65",
        reasons: ["same_merchant", "exact_amount", "recent_purchase"],
        counterpart: {
          id: expenseId,
          occurred_on: "2026-10-08",
          merchant_display_name: "Synthetic hotel",
          amount: "50.0000",
          currency: "USD",
          direction: "outflow",
        },
      },
    ],
    reimbursement_groups: [],
    forgotten_expenses: [],
  };
}
export function groupSuggestion(): Suggestions["reimbursement_groups"][number] {
  return {
    candidate_id: claimId,
    score: "0.70",
    reasons: ["exact_difference", "after_submission"],
    counterpart: { id: claimId, name: "Chicago trip", currency: "USD", remaining: "50.0000" },
  };
}
