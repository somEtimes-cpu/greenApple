import { expect, test } from "vitest";
import { ProposalViewSchema, reviewReasons } from "../../features/proposals/contracts";
import { proposalFixture } from "../e2e/proposal-support";

test("complete backend candidate, nullable unknowns and all review codes", () => {
  const p = proposalFixture();
  expect(ProposalViewSchema.parse(p).candidate.transaction.amount).toBe("54.7525");
  const transaction = Object.fromEntries(
    Object.keys(p.candidate.transaction).map((k) => [k, null]),
  );
  expect(
    ProposalViewSchema.safeParse({
      ...p,
      candidate: { ...p.candidate, transaction, review_reasons: reviewReasons },
    }).success,
  ).toBe(true);
  expect(
    ProposalViewSchema.safeParse({
      ...p,
      candidate: { ...p.candidate, transaction, needs_review: false },
    }).success,
  ).toBe(false);
});

test("natural-language candidates accept only a UUID or null payment selection", () => {
  const raw = proposalFixture();
  for (const payment_method_id of [undefined, null, raw.id, "invented payment"])
    expect(
      ProposalViewSchema.safeParse({
        ...raw,
        origin: "natural_language",
        evidence_bundle_id: null,
        candidate: {
          ...raw.candidate,
          transaction: { ...raw.candidate.transaction, payment_method_id },
          review_reasons: ["ambiguous_amount", "ambiguous_currency"],
        },
      }).success,
    ).toBe(payment_method_id !== "invented payment");
});
test.each([1, -1, "-1", "1e2", ".1", "1.", "0.00001", "1000000000000000", "NaN"])(
  "rejects non-wire money %s",
  (amount) => {
    const p = proposalFixture();
    expect(
      ProposalViewSchema.safeParse({
        ...p,
        candidate: { ...p.candidate, transaction: { ...p.candidate.transaction, amount } },
      }).success,
    ).toBe(false);
  },
);
test("bounds and private/unknown fields fail closed", () => {
  const p = proposalFixture();
  for (const candidate of [
    { ...p.candidate, allocations: Array(101).fill(p.candidate.allocations[0]) },
    { ...p.candidate, items: Array(501).fill({}) },
    { ...p.candidate, review_reasons: Array(21).fill("unclassified") },
    { ...p.candidate, candidate_reimbursement_group_ids: Array(101).fill(p.id) },
    { ...p.candidate, review_reasons: ["raw provider reason"] },
    {
      ...p.candidate,
      transaction: { ...p.candidate.transaction, merchant_display_name: "x".repeat(256) },
    },
    { ...p.candidate, allocations: [{ ...p.candidate.allocations[0], confidence: "1.0001" }] },
  ])
    expect(ProposalViewSchema.safeParse({ ...p, candidate }).success).toBe(false);
  for (const extra of [{ raw_model_output: {} }, { id: "bad" }, { overall_confidence: 0.5 }])
    expect(ProposalViewSchema.safeParse({ ...p, ...extra }).success).toBe(false);
});
test("optional item sources are strict bounded structured data", () => {
  const p = proposalFixture();
  const source = {
    evidence_file_id: p.id,
    line_index: 0,
    bounding_box: ["0", "0", "1", "1"],
    raw_text: null,
    confidence: "1",
  };
  const item = {
    description: "Synthetic item",
    quantity: null,
    unit_price: null,
    total_amount: "1",
    category_id: null,
    confidence: "0",
    sources: [source],
  };
  const parse = (i: unknown) =>
    ProposalViewSchema.safeParse({ ...p, candidate: { ...p.candidate, items: [i] } }).success;
  expect(parse(item)).toBe(true);
  expect(parse({ ...item, sources: Array(21).fill(source) })).toBe(false);
  expect(parse({ ...item, sources: [{ ...source, raw_text: "x".repeat(4097) }] })).toBe(false);
  expect(parse({ ...item, sources: [{ ...source, bounding_box: ["0.5", "0", "1", "1"] }] })).toBe(
    false,
  );
});

test("malformed decimal confidences and bounding boxes fail validation without throwing", () => {
  const p = proposalFixture();
  for (const confidence of ["bad", "1e-2", "-1", "", "9".repeat(1000)]) {
    expect(ProposalViewSchema.safeParse({ ...p, overall_confidence: confidence }).success).toBe(
      false,
    );
    expect(
      ProposalViewSchema.safeParse({
        ...p,
        candidate: {
          ...p.candidate,
          items: [
            {
              description: "Synthetic",
              confidence: "1",
              sources: [
                {
                  evidence_file_id: p.id,
                  line_index: 0,
                  confidence: "1",
                  bounding_box: [confidence, "0", "1", "1"],
                },
              ],
            },
          ],
        },
      }).success,
    ).toBe(false);
  }
});
