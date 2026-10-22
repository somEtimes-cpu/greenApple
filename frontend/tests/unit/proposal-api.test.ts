import { expect, test } from "vitest";
import { getProposal, acceptProposal, rejectProposal } from "../../features/proposals/api";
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
  ).toEqual(detail);
  expect(request.mock.calls[0][0]).toMatchObject({ method: "POST", json, cache: "no-store" });
  request.mockResolvedValue({ ...detail, amount: 1 });
  await expect(
    acceptProposal(auth.request, ledger.id, p.id, json, new AbortController().signal),
  ).rejects.toThrow();
});
