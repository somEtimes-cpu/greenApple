import { afterEach, expect, test } from "vitest";
import { ApiFailure } from "../../lib/api";
import { createEvidenceController, closedEvidence } from "../../features/evidence/controller";
import { listEvidence, getEvidenceCounts } from "../../features/evidence/api";
import { EvidenceCountsSchema } from "../../features/evidence/contracts";
import { bundle, list, ledger, evidenceEnvironment, deferred, flush } from "./evidence-support";

const disconnects: (() => void)[] = [];
afterEach(() => disconnects.splice(0).forEach((disconnect) => disconnect()));
async function mount(role: "owner" | "viewer" = "owner") {
  const env = evidenceEnvironment(role);
  const controller = createEvidenceController(env.auth, env.scope);
  disconnects.push(controller.connect());
  controller.setNavigation("/evidence");
  await flush();
  return { ...env, controller };
}

test("filters preserve pagination and validate counts at the API boundary", async () => {
  const e = await mount();
  e.controller.setFilter("review");
  await flush();
  expect(e.request.mock.calls.at(-1)![0].path).toContain("&state=review");
  await listEvidence(e.auth.request, ledger.id, new AbortController().signal, bundle.id, "failed");
  expect(e.request.mock.calls.at(-1)![0].path).toContain(`&cursor=${bundle.id}&state=failed`);
  await e.controller.refreshCounts();
  expect(e.controller.getSnapshot().counts).toEqual({
    all: 1,
    review: 0,
    processing: 0,
    failed: 0,
    saved: 0,
  });
  expect(
    EvidenceCountsSchema.safeParse({ all: -1, review: 0, processing: 0, failed: 0, saved: 0 })
      .success,
  ).toBe(false);
  e.request.mockRejectedValueOnce(new ApiFailure("unavailable"));
  await e.controller.refreshCounts();
  expect(e.controller.getSnapshot().list.tag).toBe("ready");
  expect(e.controller.getSnapshot().counts).toBeNull();
  expect(() =>
    getEvidenceCounts(e.auth.request, "../foreign", new AbortController().signal),
  ).toThrow(ApiFailure);
});

test("retry all walks failed pages sequentially and refreshes the active filter", async () => {
  const e = await mount();
  const second = "00000000-0000-4000-8000-000000000004";
  const writes: string[] = [];
  const original = e.request.getMockImplementation()!;
  e.request.mockImplementation(async (options) => {
    if (options.method === "POST") {
      const id = options.path.split("/").at(-2)!;
      writes.push(id);
      return { id, status: "queued" };
    }
    if (options.path.includes("state=failed")) {
      const after = options.path.includes("cursor=");
      if (after) expect(writes).toEqual([bundle.id]);
      return {
        items: [{ ...list.items[0], id: after ? second : bundle.id, status: "failed" }],
        next_cursor: after ? null : bundle.id,
      };
    }
    return original(options);
  });
  await e.controller.retryAllFailed();
  expect(writes).toEqual([bundle.id, second]);
  expect(e.controller.getSnapshot().retryAll).toEqual({
    pending: false,
    completed: 2,
    message: "2 receipts queued for retry.",
  });
  expect(e.controller.getSnapshot().list.tag).toBe("ready");
});

test("first 429 stops retry immediately, with progress and no automatic replay", async () => {
  const e = await mount();
  const second = "00000000-0000-4000-8000-000000000004";
  let writes = 0;
  const original = e.request.getMockImplementation()!;
  e.request.mockImplementation(async (options) => {
    if (options.method === "POST") {
      writes++;
      if (writes === 2) throw new ApiFailure("http", 429, "rate_limited");
      return { id: bundle.id, status: "queued" };
    }
    if (options.path.includes("state=failed"))
      return {
        items: [bundle.id, second, "00000000-0000-4000-8000-000000000005"].map((id) => ({
          ...list.items[0],
          id,
          status: "failed",
        })),
        next_cursor: null,
      };
    return original(options);
  });
  await e.controller.retryAllFailed();
  expect(writes).toBe(2);
  expect(e.controller.getSnapshot().retryAll).toMatchObject({ pending: false, completed: 1 });
  expect(e.controller.getSnapshot().retryAll.message).toContain(
    "Too many receipts are being read right now",
  );
});

test("viewers cannot bulk retry and scope replacement aborts stale progress", async () => {
  const viewer = await mount("viewer");
  const before = viewer.request.mock.calls.length;
  await viewer.controller.retryAllFailed();
  expect(viewer.request.mock.calls).toHaveLength(before);
  const e = await mount();
  const gate = deferred<unknown>();
  e.request.mockImplementationOnce(() => gate.promise);
  const retry = e.controller.retryAllFailed();
  const signal = e.request.mock.calls.at(-1)![0].signal;
  e.change({ tag: "closed" });
  expect(signal?.aborted).toBe(true);
  gate.resolve({ items: [{ ...list.items[0], status: "failed" }], next_cursor: null });
  await retry;
  expect(e.controller.getSnapshot()).toBe(closedEvidence);
  expect(e.request.mock.calls.some(([options]) => options.method === "POST")).toBe(false);
});

test.each([
  ["failed", "failed", "queued", null],
  ["review", "review_required", "saved", null],
  ["review", "review_required", "review_required", null],
  ["processing", "interpreting", "review_required", bundle.id],
] as const)(
  "a receipt leaving %s is removed from that filter while detail remains available",
  async (filter, before, after, proposal) => {
    const e = await mount();
    e.request.mockResolvedValueOnce({
      items: [
        {
          ...list.items[0],
          status: before,
          pending_proposal_id: before === "review_required" ? bundle.id : null,
        },
      ],
      next_cursor: null,
    });
    e.controller.setFilter(filter);
    await flush();
    e.request.mockResolvedValueOnce({ ...bundle, status: after, pending_proposal_id: proposal });
    await e.controller.openBundle(bundle.id);
    expect(e.controller.getSnapshot().list).toEqual({
      tag: "ready",
      data: { items: [], next_cursor: null },
    });
    expect(e.controller.getSnapshot().bundle).toMatchObject({
      tag: "ready",
      data: { id: bundle.id, status: after },
    });
  },
);
