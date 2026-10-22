import type { Draft, DraftErrors, DraftFields } from "../transactions/draft";
import { parseDraftMoney } from "../transactions/money";
import { fallbackCategory, type Category } from "../transactions/references";
import type { ProposalView } from "./contracts";
export function proposalDraft(proposal: ProposalView, categories: Category[]): Draft {
  const t = proposal.candidate.transaction;
  const fields: DraftFields = {
    direction: t.direction ?? "",
    transaction_kind: t.transaction_kind ?? "",
    amount: t.amount ?? "",
    currency: t.currency ?? "",
    occurred_on: t.occurred_on ?? "",
    occurred_at: "",
    merchant_display_name: t.merchant_display_name ?? "",
    source_name: t.source_name ?? "",
    payment_method_id: t.payment_method_id ?? "",
    notes: t.notes ?? "",
  };
  const fallback = fallbackCategory(categories);
  const rows = proposal.candidate.allocations.map((row) => ({
    key: crypto.randomUUID(),
    category_id: row.category_id ?? fallback?.id ?? "",
    amount: row.amount,
  }));
  const total = parseDraftMoney(fields.amount);
  const first = rows.length === 1 ? parseDraftMoney(rows[0].amount) : null;
  return {
    fields,
    initialFields: { ...fields },
    baseline: null,
    rows,
    mode:
      total.tag === "valid" &&
      total.units > BigInt(0) &&
      first?.tag === "valid" &&
      total.units === first.units
        ? "single"
        : "split",
    dateUnavailable: false,
  };
}
export function isProposalDirty(draft: Draft, initial: Draft) {
  return (
    (Object.keys(draft.fields) as (keyof DraftFields)[]).some(
      (key) => draft.fields[key] !== initial.fields[key],
    ) ||
    draft.mode !== initial.mode ||
    draft.rows.length !== initial.rows.length ||
    draft.rows.some(
      (row, i) =>
        row.category_id !== initial.rows[i].category_id || row.amount !== initial.rows[i].amount,
    )
  );
}
export type ProposalHints = Partial<Record<keyof DraftErrors, string[]>>;
const hints: Record<
  ProposalView["candidate"]["review_reasons"][number],
  [keyof DraftErrors, string]
> = {
  missing_total: ["amount", "Enter the receipt total."],
  missing_date: ["occurred_on", "Enter the transaction date."],
  missing_currency: ["currency", "Choose the transaction currency."],
  missing_direction: ["direction", "Choose money in or money out."],
  missing_transaction_kind: ["transaction_kind", "Choose the transaction kind."],
  unclassified: ["allocations", "Unclassified is allowed; you can accept this allocation."],
  unknown_category: ["allocations", "A suggested category was unavailable; review the allocation."],
  category_direction_mismatch: ["allocations", "Check that the category matches the direction."],
  allocation_mismatch: ["allocations", "Review the allocations against the total."],
  unallocated_remainder: ["allocations", "Unmatched money was kept as Unclassified."],
  amount_differs_from_receipt: ["amount", "Check the amount against the receipt."],
  currency_differs_from_receipt: ["currency", "Check the currency against the receipt."],
  item_sum_mismatch: ["body", "Item totals differ; item cleanup is not required."],
  future_date: ["occurred_on", "Check this future transaction date."],
  direction_kind_conflict: ["transaction_kind", "Check that kind and direction agree."],
  unsupported_reimbursement: [
    "body",
    "Reimbursement matching is not supported here; review the kind.",
  ],
  unknown_payment_method: ["payment_method_id", "Choose an available method or leave it blank."],
  ambiguous_amount: ["amount", "More than one amount was mentioned. Check the total."],
  ambiguous_currency: ["currency", "The currency is unclear. Check the transaction currency."],
};
export function proposalHints(proposal: ProposalView): ProposalHints {
  const result: ProposalHints = {};
  for (const reason of new Set(proposal.candidate.review_reasons)) {
    const [field, hint] = hints[reason];
    const text =
      reason === "missing_total" && proposal.origin === "natural_language"
        ? "Enter the transaction total."
        : hint;
    (result[field] ??= []).push(text);
    if (reason === "direction_kind_conflict") (result.direction ??= []).push(text);
  }
  const payment = proposal.candidate.transaction.payment_method_hint;
  if (payment) (result.payment_method_id ??= []).push(payment);
  return result;
}
