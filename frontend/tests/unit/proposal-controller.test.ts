import { expect, test, vi } from "vitest";
import { createProposalReviewController } from "../../features/proposals/controller";
import { ApiFailure } from "../../lib/api";
import { evidenceEnvironment, deferred, ledger, flush } from "./evidence-support";
import { proposalFixture, fallback } from "../e2e/proposal-support";
import type { ReferenceState } from "../../features/transactions/draft";
const refs: ReferenceState = {
  categories: { tag: "ready", data: [fallback] },
  methods: { tag: "ready", data: [] },
};
function environment(role: "owner" | "viewer" = "owner") {
  const env = evidenceEnvironment(role);
  const p = proposalFixture();
  env.request.mockResolvedValue(p);
  const c = createProposalReviewController(env.auth, env.scope);
  const disconnect = c.connect();
  return { ...env, p, c, disconnect };
}
const detail = {
  id: "00000000-0000-4000-8000-000000000401",
  direction: "outflow",
  transaction_kind: "purchase",
  amount: "54.7525",
  currency: "USD",
  occurred_on: "2026-10-18",
  occurred_at: null,
  merchant_display_name: "Winner",
  source_name: null,
  payment_method_id: null,
  notes: null,
  status: "confirmed",
  created_at: "2026-10-18T12:00:00Z",
  updated_at: "2026-10-18T12:00:00Z",
  allocations: [{ category_id: fallback.id, amount: "54.7525" }],
};
test("initialize once, keep edits across refresh, validate current exact body and single in-flight acceptance", async () => {
  const e = environment();
  await e.c.open(e.p.evidence_bundle_id, e.p.id);
  e.c.initializeDraft([fallback]);
  const d = e.c.getSnapshot().draft!;
  e.c.updateDraft({
    ...d,
    fields: { ...d.fields, amount: "2.5000", notes: "correction" },
    rows: [{ ...d.rows[0], amount: "2.5000" }],
  });
  e.c.initializeDraft([]);
  await e.c.open(e.p.evidence_bundle_id, e.p.id);
  expect(e.c.getSnapshot().draft?.fields.notes).toBe("correction");
  const wait = deferred<unknown>();
  e.request.mockImplementationOnce(() => wait.promise);
  const result = e.c.accept(refs);
  await e.c.accept(refs);
  expect(e.request.mock.calls.filter(([r]) => r.method === "POST")).toHaveLength(1);
  expect(e.request.mock.lastCall![0].json).toMatchObject({
    amount: "2.5000",
    allocations: [{ category_id: fallback.id, amount: "2.5000" }],
    notes: "correction",
  });
  expect(e.c.close()).toBe(false);
  wait.resolve(detail);
  expect(await result).toMatchObject({ id: detail.id, merchant_display_name: "Winner" });
  expect(e.c.getSnapshot().draft).toBeNull();
  e.disconnect();
});
test("viewer reads but cannot write; foreign bundle and missing proposal share neutral unavailable state", async () => {
  const e = environment("viewer");
  await e.c.open(e.p.evidence_bundle_id, e.p.id);
  e.c.initializeDraft([fallback]);
  await e.c.accept(refs);
  await e.c.reject();
  expect(e.request).toHaveBeenCalledOnce();
  e.disconnect();
  for (const invalid of [false, true]) {
    const e = environment();
    if (invalid) e.request.mockResolvedValue({ ...e.p, evidence_bundle_id: ledger.id });
    else e.request.mockRejectedValue(new ApiFailure("http", 404));
    await e.c.open(e.p.evidence_bundle_id, e.p.id);
    expect(e.c.getSnapshot()).toMatchObject({ tag: "unavailable", draft: null, proposal: null });
    e.disconnect();
  }
});
test.each(["accept", "reject"] as const)(
  "uncertain %s freezes edits and deliberately replays identical action after cooldown",
  async (kind) => {
    const e = environment();
    await e.c.open(e.p.evidence_bundle_id, e.p.id);
    e.c.initializeDraft([fallback]);
    e.request.mockRejectedValueOnce(new ApiFailure("unavailable", 503, undefined, 2));
    await (kind === "accept" ? e.c.accept(refs) : e.c.reject());
    const submitted = e.c.getSnapshot().submitted;
    const draft = e.c.getSnapshot().draft!;
    e.c.updateDraft({ ...draft, fields: { ...draft.fields, notes: "must not change" } });
    expect(e.c.getSnapshot().draft).toBe(draft);
    expect(e.c.getSnapshot().action).toBe("uncertain");
    await e.c.retryAction();
    expect(e.request).toHaveBeenCalledTimes(2);
    const now = vi.spyOn(Date, "now").mockReturnValue(Date.now() + 3000);
    e.request.mockResolvedValue(kind === "accept" ? detail : { ...e.p, status: "rejected" });
    await e.c.retryAction();
    expect(e.request.mock.lastCall![0].json).toEqual(
      submitted?.body ? JSON.parse(submitted.body) : undefined,
    );
    expect(e.request.mock.lastCall![0].path).toContain(e.p.id);
    expect(e.c.getSnapshot().action).toBe("settled");
    now.mockRestore();
    e.disconnect();
  },
);
test("conflict retains corrections and requires explicit status read without resubmission", async () => {
  const e = environment();
  await e.c.open(e.p.evidence_bundle_id, e.p.id);
  e.c.initializeDraft([fallback]);
  const draft = e.c.getSnapshot().draft!;
  e.c.updateDraft({ ...draft, fields: { ...draft.fields, notes: "keep" } });
  e.request.mockRejectedValueOnce(new ApiFailure("http", 409, "proposal_state_conflict"));
  await e.c.accept(refs);
  expect(e.c.getSnapshot().action).toBe("conflict");
  await e.c.accept(refs);
  expect(e.request).toHaveBeenCalledTimes(2);
  e.request.mockResolvedValue({ ...e.p, status: "accepted" });
  await e.c.open(e.p.evidence_bundle_id, e.p.id);
  expect(e.c.getSnapshot().draft?.fields.notes).toBe("keep");
  expect(e.c.getSnapshot().proposal?.status).toBe("accepted");
  e.disconnect();
});
test.each(["read", "write"])(
  "scope loss purges private draft and ignores late %s even if abort ignored",
  async (stage) => {
    const e = environment();
    if (stage === "write") {
      await e.c.open(e.p.evidence_bundle_id, e.p.id);
      e.c.initializeDraft([fallback]);
    }
    const wait = deferred<unknown>();
    e.request.mockImplementationOnce(() => wait.promise);
    const pending = stage === "read" ? e.c.open(e.p.evidence_bundle_id, e.p.id) : e.c.accept(refs);
    e.change({ tag: "closed" });
    expect(e.request.mock.lastCall![0].signal?.aborted).toBe(true);
    wait.resolve(stage === "read" ? e.p : detail);
    await pending;
    await flush();
    expect(e.c.getSnapshot()).toMatchObject({
      tag: "closed",
      draft: null,
      submitted: null,
      proposal: null,
    });
    e.disconnect();
  },
);

test.each([401, 403])(
  "%s rejects the current scope and purges drafts and submitted values",
  async (status) => {
    const e = environment();
    await e.c.open(e.p.evidence_bundle_id, e.p.id);
    e.c.initializeDraft([fallback]);
    e.request.mockRejectedValueOnce(new ApiFailure("http", status));
    await e.c.accept(refs);
    expect(e.scope.reject).toHaveBeenCalled();
    expect(e.c.getSnapshot()).toMatchObject({
      tag: "closed",
      draft: null,
      initial: null,
      submitted: null,
    });
    e.disconnect();
  },
);
test("editor accepts zero with no allocations; invalid sums and references send no write", async () => {
  const e = environment();
  const scope = e.scope.getSnapshot();
  if (scope.tag !== "ready") throw new Error("setup");
  e.change({ ...scope, ledger: { ...scope.ledger, role: "editor" } });
  await e.c.open(e.p.evidence_bundle_id, e.p.id);
  e.c.initializeDraft([fallback]);
  const initial = e.c.getSnapshot().draft!;
  e.c.updateDraft({ ...initial, rows: [{ ...initial.rows[0], amount: "1.0000" }] });
  await e.c.accept(refs);
  expect(e.request).toHaveBeenCalledOnce();
  e.c.updateDraft(initial);
  await e.c.accept({ ...refs, categories: { tag: "failed" } });
  expect(e.request).toHaveBeenCalledOnce();
  e.c.updateDraft({ ...initial, fields: { ...initial.fields, amount: "0.0000" }, rows: [] });
  e.request.mockResolvedValueOnce({ ...detail, amount: "0.0000", allocations: [] });
  await e.c.accept(refs);
  expect(e.request.mock.lastCall![0].json).toMatchObject({ amount: "0.0000", allocations: [] });
  e.disconnect();
});
test("failed read honours cooldown and a different proposal never replaces current corrections", async () => {
  const e = environment();
  e.request.mockRejectedValueOnce(new ApiFailure("unavailable", 503, undefined, 3));
  await e.c.open(e.p.evidence_bundle_id, e.p.id);
  await e.c.open(e.p.evidence_bundle_id, e.p.id);
  expect(e.request).toHaveBeenCalledOnce();
  const clock = vi.spyOn(Date, "now").mockReturnValue(Date.now() + 4000);
  await e.c.open(e.p.evidence_bundle_id, e.p.id);
  e.c.initializeDraft([fallback]);
  const draft = e.c.getSnapshot().draft;
  await e.c.open(e.p.evidence_bundle_id, ledger.id);
  expect(e.request).toHaveBeenCalledTimes(2);
  expect(e.c.getSnapshot().draft).toBe(draft);
  clock.mockRestore();
  e.disconnect();
});

test("accept omits untouched items; explicit confirmations alone enter the immutable acceptance body", async () => {
  for (const explicit of [false, true]) {
    const e = environment();
    e.p.candidate.items = [0, 1].map((index) => ({
      description: `Item ${index}`,
      category_id: fallback.id,
      confidence: "0.5",
      sources: [],
    }));
    await e.c.open(e.p.evidence_bundle_id, e.p.id);
    e.c.initializeDraft([fallback]);
    if (explicit) e.c.confirmItems([{ item_order: 1, category_id: null }]);
    e.request.mockRejectedValueOnce(new ApiFailure("unavailable"));
    await e.c.accept(refs);
    const body = e.request.mock.lastCall![0].json;
    if (explicit) expect(body).toMatchObject({ items: [{ item_order: 1, category_id: null }] });
    else expect(body).not.toHaveProperty("items");
    e.c.confirmItems([{ item_order: 0, category_id: fallback.id }]);
    e.request.mockResolvedValueOnce(detail);
    await e.c.retryAction();
    expect(e.request.mock.lastCall![0].json).toEqual(body);
    e.disconnect();
    expect(e.c.getSnapshot().confirmedItems).toEqual([]);
  }
});

test("unknown item orders and inactive confirmation categories do not produce acceptance writes", async () => {
  const e = environment();
  e.p.candidate.items = [
    { description: "Synthetic item", category_id: fallback.id, confidence: "0.5", sources: [] },
  ];
  await e.c.open(e.p.evidence_bundle_id, e.p.id);
  e.c.initializeDraft([fallback]);
  e.c.confirmItems([{ item_order: 5, category_id: null }]);
  expect(e.c.getSnapshot().confirmedItems).toEqual([]);
  e.c.confirmItems([{ item_order: 0, category_id: ledger.id }]);
  await e.c.accept(refs);
  expect(e.request).toHaveBeenCalledOnce();
  expect(e.c.getSnapshot().error).toContain("active category");
  e.disconnect();
});
