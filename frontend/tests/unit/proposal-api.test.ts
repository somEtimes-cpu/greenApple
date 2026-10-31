import { expect, test } from "vitest";
import {
  getProposal,
  acceptProposal,
  rejectProposal,
  createTextProposal,
} from "../../features/proposals/api";
import { proposalFixture } from "../e2e/proposal-support";
import { evidenceEnvironment, ledger } from "./evidence-support";
test("proposal reads and rejection have bounded identities, no-store, cancellation and no reject body", async () => {
  const { auth, request } = evidenceEnvironment();
  const p = proposalFixture();
  request.mockResolvedValue(p);
  const signal = new AbortController().signal;
  await getProposal(auth.request, ledger.id, p.id, signal);
  await rejectProposal(auth.request, ledger.id, p.id, signal);
  expect(request.mock.calls[0][0]).toMatchObject({
    path: `/api/v1/ledgers/${ledger.id}/proposals/${p.id}`,
    cache: "no-store",
    signal,
  });
  expect(request.mock.calls[1][0].method).toBe("POST");
  expect(request.mock.calls[1][0].json).toBeUndefined();
  request.mockResolvedValue({ ...p, id: ledger.id });
  await expect(getProposal(auth.request, ledger.id, p.id, signal)).rejects.toMatchObject({
    kind: "contract",
  });
  await expect(rejectProposal(auth.request, ledger.id, p.id, signal)).rejects.toMatchObject({
    kind: "contract",
  });
  for (const id of ["bad", "../private"]) {
    await expect(getProposal(auth.request, ledger.id, id, signal)).rejects.toMatchObject({
      kind: "contract",
    });
  }
});

test("text create preserves the bounded input and only accepts a pending natural-language response", async () => {
  const { auth, request } = evidenceEnvironment();
  const proposal = { ...proposalFixture(), evidence_bundle_id: null, origin: "natural_language" };
  request.mockResolvedValue(proposal);
  const signal = new AbortController().signal;
  await createTextProposal(auth.request, ledger.id, " paid 18 cash ", signal);
  expect(request.mock.lastCall![0]).toMatchObject({
    path: `/api/v1/ledgers/${ledger.id}/proposals`,
    method: "POST",
    json: { text: " paid 18 cash " },
    cache: "no-store",
    signal,
  });
  for (const text of ["", " ", "x".repeat(4001)])
    await expect(createTextProposal(auth.request, ledger.id, text, signal)).rejects.toMatchObject({
      kind: "contract",
    });
  expect(request).toHaveBeenCalledOnce();
  for (const response of [
    proposalFixture(),
    { ...proposal, status: "accepted" },
    { ...proposal, raw_user_input: "private" },
  ]) {
    request.mockResolvedValue(response);
    await expect(
      createTextProposal(auth.request, ledger.id, "salary 3200", signal),
    ).rejects.toThrow();
  }
});
test("accept validates returned transaction for either successful HTTP outcome and sends reviewed JSON", async () => {
  const { auth, request } = evidenceEnvironment();
  const p = proposalFixture();
  const json = { amount: "0.0000" };
  const detail = {
    id: ledger.id,
    direction: "outflow",
    transaction_kind: "purchase",
    amount: "0.0000",
    currency: "USD",
    occurred_on: "2026-10-18",
    occurred_at: null,
    merchant_display_name: null,
    source_name: null,
    payment_method_id: null,
    notes: null,
    status: "confirmed",
    created_at: p.created_at,
    updated_at: p.created_at,
    allocations: [],
  };
  request.mockResolvedValue(detail);
  expect(
    await acceptProposal(auth.request, ledger.id, p.id, json, new AbortController().signal),
  ).toEqual({ ...detail, items: [] });
  expect(request.mock.calls[0][0]).toMatchObject({ method: "POST", json, cache: "no-store" });
  request.mockResolvedValue({ ...detail, amount: 1 });
  await expect(
    acceptProposal(auth.request, ledger.id, p.id, json, new AbortController().signal),
  ).rejects.toThrow();
});

test("accept refuses malformed confirmation fields before transport", async () => {
  const { auth, request } = evidenceEnvironment();
  for (const items of [
    null,
    [{ item_order: 0 }],
    [{ item_order: 0, category_id: "bad" }],
    [
      { item_order: 0, category_id: null },
      { item_order: 0, category_id: null },
    ],
  ])
    await expect(
      acceptProposal(
        auth.request,
        ledger.id,
        proposalFixture().id,
        { items },
        new AbortController().signal,
      ),
    ).rejects.toMatchObject({ kind: "contract" });
  expect(request).not.toHaveBeenCalled();
});
