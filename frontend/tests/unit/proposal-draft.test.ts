import { expect, test } from "vitest";
import { ProposalViewSchema, reviewReasons } from "../../features/proposals/contracts";
import { proposalDraft, proposalHints, isProposalDirty } from "../../features/proposals/draft";
import { serializeCreate, type ReferenceState } from "../../features/transactions/draft";
import { fallback, proposalFixture } from "../e2e/proposal-support";
const refs: ReferenceState = {
  categories: { tag: "ready", data: [fallback] },
  methods: { tag: "ready", data: [] },
};
const proposal = () => ProposalViewSchema.parse(proposalFixture());
test("exact prefill retains unknown method, maps protected fallback, and compares to proposal baseline", () => {
  const p = proposal();
  const d = proposalDraft(p, [fallback]);
  expect(d.fields).toMatchObject({
    amount: "54.7525",
    occurred_on: "2026-10-18",
    direction: "outflow",
    transaction_kind: "purchase",
    payment_method_id: "",
    occurred_at: "",
  });
  expect(d.rows[0]).toMatchObject({ category_id: fallback.id, amount: "54.7525" });
  expect(d.baseline).toBeNull();
  expect(d.mode).toBe("single");
  expect(isProposalDirty(d, d)).toBe(false);
  expect(isProposalDirty({ ...d, fields: { ...d.fields, notes: "Corrected" } }, d)).toBe(true);
  expect(serializeCreate(d, refs).tag).toBe("valid");
});
test("missing facts stay blank, unavailable references preserve all money", () => {
  const p = proposal();
  p.candidate.transaction = {
    ...p.candidate.transaction,
    amount: null,
    direction: null,
    transaction_kind: null,
    currency: null,
    occurred_on: null,
  };
  const d = proposalDraft(p, []);
  for (const k of ["amount", "direction", "transaction_kind", "currency", "occurred_on"] as const)
    expect(d.fields[k]).toBe("");
  expect(d.rows[0]).toMatchObject({ category_id: "", amount: "54.7525" });
  expect(serializeCreate(d, refs).tag).toBe("invalid");
  p.candidate.allocations[0].category_id = p.id;
  expect(proposalDraft(p, [fallback]).rows[0].category_id).toBe(p.id);
});
test.each(["0", "0.0001", "999999999999999.9999"])(
  "exact amount %s, optional items never gate acceptance",
  (amount) => {
    const raw = proposalFixture();
    raw.candidate.transaction.amount = amount;
    raw.candidate.allocations = amount === "0" ? [] : [{ ...raw.candidate.allocations[0], amount }];
    const p = ProposalViewSchema.parse(raw);
    const d = proposalDraft(p, [fallback]);
    expect(serializeCreate(d, refs).tag).toBe("valid");
    if (amount !== "0")
      expect(serializeCreate({ ...d, rows: [{ ...d.rows[0], amount: "2" }] }, refs).tag).toBe(
        "invalid",
      );
  },
);
test.each(["refund", "reimbursement"] as const)(
  "zero and partial %s retain inflow semantics",
  (kind) => {
    for (const amount of ["0.0000", "2.5000"]) {
      const p = proposal();
      p.candidate.transaction = {
        ...p.candidate.transaction,
        transaction_kind: kind,
        direction: "inflow",
        amount,
      };
      p.candidate.allocations =
        amount === "0.0000" ? [] : [{ ...p.candidate.allocations[0], amount }];
      const d = proposalDraft(p, [fallback]);
      expect(d.fields.transaction_kind).toBe(kind);
      expect(serializeCreate(d, refs).tag).toBe("valid");
    }
  },
);
test("every reason has the prescribed advisory field and deduplicates", () => {
  const p = proposal();
  p.candidate.review_reasons = [...reviewReasons, "unclassified"];
  const hints = proposalHints(p);
  expect(Object.values(hints).flat()).toHaveLength(21);
  expect(hints.allocations).toContain("Unclassified is allowed; you can accept this allocation.");
  expect(hints.body).toContain("Item totals differ; item cleanup is not required.");
  expect(hints.direction).toContain("Check that kind and direction agree.");
  expect(hints.payment_method_id).toContain("Synthetic card");
});

test("text proposal prefills a grounded payment ID and keeps missing dates unknown", () => {
  const p = proposal();
  p.origin = "natural_language";
  p.evidence_bundle_id = null;
  p.candidate.transaction.payment_method_id = fallback.id;
  p.candidate.transaction.occurred_on = null;
  p.candidate.review_reasons = ["missing_date", "ambiguous_amount", "ambiguous_currency"];
  const draft = proposalDraft(p, [fallback]);
  expect(draft.fields.payment_method_id).toBe(fallback.id);
  expect(draft.fields.occurred_on).toBe("");
  expect(proposalHints(p)).toMatchObject({
    occurred_on: ["Enter the transaction date."],
    amount: ["More than one amount was mentioned. Check the total."],
    currency: ["The currency is unclear. Check the transaction currency."],
  });
  expect(serializeCreate(draft, refs).tag).toBe("invalid");
});
