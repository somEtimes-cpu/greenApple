import { afterEach, expect, test } from "vitest";
import { closedEvidence, createEvidenceController } from "../../features/evidence/controller";
import { ApiFailure } from "../../lib/api";
import {
  bundle,
  deferred,
  evidenceEnvironment,
  flush,
  ledger,
  list,
  user,
} from "./evidence-support";

const disconnects: (() => void)[] = [];
afterEach(() => {
  disconnects.splice(0).forEach((off) => off());
});
async function mount(role: "owner" | "viewer" = "owner") {
  const env = evidenceEnvironment(role);
  let linked = false;
  env.request.mockImplementation(async (options) => {
    if (options.method === "PUT" || options.method === "DELETE") {
      linked = options.method === "PUT";
      return options.schema.parse({
        transaction_id: user.id,
        evidence_bundle_id: bundle.id,
        relation_type: "supports",
        created_at: bundle.created_at,
      });
    }
    return options.schema.parse(
      options.path.includes("/transactions/") ? { ...list, items: linked ? list.items : [] } : list,
    );
  });
  const controller = createEvidenceController(env.auth, env.scope, user.id);
  disconnects.push(controller.connect());
  controller.setNavigation("/evidence");
  await flush();
  return { ...env, controller };
}
test("attach/detach updates section without financial requests; viewer cannot write", async () => {
  const { controller, request } = await mount();
  await controller.refresh();
  expect(controller.getSnapshot().attachedIds).toEqual([]);
  expect(await controller.attachBundle(list.items[0])).toBe(true);
  expect(controller.getSnapshot().attachments).toEqual({ tag: "ready", data: list });
  await controller.refresh();
  expect(controller.getSnapshot().attachedIds).toEqual([bundle.id]);
  expect(await controller.detachBundle(list.items[0])).toBe(true);
  expect(controller.getSnapshot().attachments).toEqual({
    tag: "ready",
    data: { items: [], next_cursor: null },
  });
  expect(
    request.mock.calls
      .filter(([options]) => options.method)
      .every(([options]) => options.path.endsWith(`/evidence/${bundle.id}`)),
  ).toBe(true);
  const viewer = await mount("viewer");
  expect(await viewer.controller.attachBundle(list.items[0])).toBe(false);
  expect(await viewer.controller.detachBundle(list.items[0])).toBe(false);
  expect(viewer.request.mock.calls.some(([options]) => options.method)).toBe(false);
});
test("pending links latch double clicks; scope closure aborts and suppresses late success", async () => {
  const { controller, request, change } = await mount();
  const pending = deferred<unknown>();
  request.mockImplementationOnce(() => pending.promise);
  const attempt = controller.attachBundle(list.items[0]);
  const signal = request.mock.calls.at(-1)![0].signal;
  expect(await controller.attachBundle(list.items[0])).toBe(false);
  change({ tag: "closed" });
  expect(signal?.aborted).toBe(true);
  expect(controller.getSnapshot()).toBe(closedEvidence);
  pending.resolve({
    transaction_id: user.id,
    evidence_bundle_id: bundle.id,
    relation_type: "supports",
    created_at: bundle.created_at,
  });
  expect(await attempt).toBe(false);
  expect(controller.getSnapshot()).toBe(closedEvidence);
});
test.each([401, 403])("current write denial purges private state (%i)", async (status) => {
  const { controller, request, scope } = await mount();
  request.mockRejectedValueOnce(new ApiFailure("http", status));
  await controller.attachBundle(list.items[0]);
  expect(scope.reject).toHaveBeenCalledOnce();
  expect(controller.getSnapshot()).toBe(closedEvidence);
});
test("stale denial cannot close replacement scope; voided failure is fixed and is never replayed", async () => {
  const { controller, request, scope, change } = await mount();
  const pending = deferred<never>();
  request.mockImplementationOnce(() => pending.promise);
  const attempt = controller.attachBundle(list.items[0]);
  change({ tag: "ready", epoch: 2, userId: user.id, ledgerId: ledger.id, ledger });
  await flush();
  pending.reject(new ApiFailure("http", 403));
  await attempt;
  expect(scope.reject).not.toHaveBeenCalled();
  request.mockRejectedValueOnce(new ApiFailure("http", 409, "transaction_voided"));
  expect(await controller.attachBundle(list.items[0])).toBe(false);
  expect(controller.getSnapshot().error).toBe("A voided transaction can’t be changed.");
  const calls = request.mock.calls.length;
  await flush();
  expect(request.mock.calls.length).toBe(calls);
});
test("picker checks each bounded library page, so off-page attachments are disabled", async () => {
  const { controller, request } = await mount();
  request.mockImplementationOnce(async (options) => options.schema.parse(list));
  request.mockImplementationOnce(async (options) => options.schema.parse(list));
  await controller.refresh();
  expect(controller.getSnapshot().attachedIds).toEqual([bundle.id]);
  expect(request.mock.calls.at(-1)![0].path).toContain(`bundle_ids=${bundle.id}`);
});

test("newly attached bundle stays visible after partial pages without changing attach order", async () => {
  const { controller, request } = await mount();
  const first = list.items[0];
  const second = { ...first, id: "00000000-0000-4000-8000-000000000004" };
  const latest = { ...first, id: "00000000-0000-4000-8000-000000000005" };
  request.mockImplementationOnce(async (options) =>
    options.schema.parse({ items: [first], next_cursor: first.id }),
  );
  await controller.refreshAttachments();
  request.mockImplementationOnce(async (options) =>
    options.schema.parse({
      transaction_id: user.id,
      evidence_bundle_id: latest.id,
      relation_type: "supports",
      created_at: bundle.created_at,
    }),
  );
  expect(await controller.attachBundle(latest)).toBe(true);
  const ids = () => {
    const resource = controller.getSnapshot().attachments;
    return resource.tag === "ready" ? resource.data.items.map((row) => row.id) : [];
  };
  expect(ids()).toEqual([first.id, latest.id]);
  request.mockImplementationOnce(async (options) =>
    options.schema.parse({ items: [second], next_cursor: second.id }),
  );
  await controller.refreshAttachments(true);
  expect(ids()).toEqual([first.id, second.id, latest.id]);
  expect(request.mock.calls.at(-1)![0].path).toContain(`cursor=${first.id}`);
  request.mockImplementationOnce(async (options) =>
    options.schema.parse({ items: [latest], next_cursor: null }),
  );
  await controller.refreshAttachments(true);
  expect(ids()).toEqual([first.id, second.id, latest.id]);
  expect(request.mock.calls.at(-1)![0].path).toContain(`cursor=${second.id}`);
});
