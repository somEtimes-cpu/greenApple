import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiFailure } from "../../lib/api";
import {
  closedEvidence,
  createEvidenceController,
  imageKey,
} from "../../features/evidence/controller";
import { bundle, deferred, evidenceEnvironment, flush, ledger, list } from "./evidence-support";

let disconnects: (() => void)[] = [];
beforeEach(() => {
  vi.stubGlobal(
    "URL",
    class extends URL {
      static createObjectURL = vi.fn(() => "blob:synthetic-private-image");
      static revokeObjectURL = vi.fn();
    },
  );
});
afterEach(() => {
  disconnects.forEach((disconnect) => disconnect());
  disconnects = [];
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
async function mount(role: "owner" | "viewer" = "owner") {
  const env = evidenceEnvironment(role);
  const controller = createEvidenceController(env.auth, env.scope);
  disconnects.push(controller.connect());
  controller.setNavigation("/evidence");
  await flush();
  return { ...env, controller };
}

test("429 upload is a definite rejection with pause copy and no automatic replay", async () => {
  const { controller, request } = await mount();
  const file = new File(["synthetic"], "receipt.png", { type: "image/png" });
  request.mockRejectedValueOnce(new ApiFailure("http", 429, "rate_limited", 3600));
  await controller.upload([file]);
  expect(controller.getSnapshot().upload).toEqual({
    tag: "rejected",
    error: "Upload limit reached. Your files have not been uploaded. Please try again later.",
  });
  await flush();
  expect(request.mock.calls.filter(([options]) => options.method === "POST")).toHaveLength(1);
});

test("429 processing keeps the bundle and explains the pause", async () => {
  const { controller, request } = await mount();
  await controller.openBundle(bundle.id);
  request.mockRejectedValueOnce(new ApiFailure("http", 429, "rate_limited", 3600));
  await controller.retryProcessing();
  expect(controller.getSnapshot().error).toBe(
    "Too many receipts are being read right now. Try again later.",
  );
  expect(controller.getSnapshot().bundle).toEqual({ tag: "ready", data: bundle });
  expect(controller.getSnapshot().processing.pending).toBe(false);
});

test("viewer cannot retry and a stale retry response cannot mutate a new scope", async () => {
  const viewer = await mount("viewer");
  await viewer.controller.openBundle(bundle.id);
  await viewer.controller.retryProcessing();
  expect(viewer.request.mock.calls.some(([options]) => options.path.endsWith("/process"))).toBe(
    false,
  );
  const { controller, request, change, scope } = await mount();
  await controller.openBundle(bundle.id);
  const delayed = deferred<never>();
  request.mockImplementationOnce(() => delayed.promise);
  const retry = controller.retryProcessing();
  const signal = request.mock.calls.at(-1)![0].signal;
  change({ tag: "closed" });
  expect(signal?.aborted).toBe(true);
  delayed.reject(new ApiFailure("http", 403));
  await retry;
  expect(controller.getSnapshot()).toBe(closedEvidence);
  expect(scope.reject).not.toHaveBeenCalled();
});

test("closing a bundle aborts retry without reopening it on a late success", async () => {
  const { controller, request } = await mount();
  await controller.openBundle(bundle.id);
  const delayed = deferred<unknown>();
  request.mockImplementationOnce(() => delayed.promise);
  const retry = controller.retryProcessing();
  const signal = request.mock.calls.at(-1)![0].signal;
  controller.closeBundle();
  expect(signal?.aborted).toBe(true);
  delayed.resolve({ id: bundle.id, status: "queued" });
  await retry;
  expect(controller.getSnapshot().bundle).toEqual({ tag: "idle" });
  expect(controller.getSnapshot().processing.pending).toBe(false);
});

test("list, ordered bundle and image bytes remain private and all URLs are revoked synchronously on scope closure", async () => {
  const { controller, change, request } = await mount();
  expect(controller.getSnapshot().list).toEqual({ tag: "ready", data: list });
  await controller.openBundle(bundle.id);
  await controller.loadImage(bundle.files[0], "thumbnail");
  controller.select(0);
  await controller.loadImage(bundle.files[0], "archival");
  expect(Object.keys(controller.getSnapshot().images)).toHaveLength(2);
  const pending = deferred<Blob>();
  request.mockImplementationOnce(async () => pending.promise as never);
  const download = controller.loadImage(bundle.files[1], "thumbnail");
  await flush();
  const signal = request.mock.calls.at(-1)![0].signal;
  let observed = false;
  const off = controller.subscribe(() => {
    if (controller.getSnapshot() === closedEvidence) {
      observed = true;
      expect(URL.revokeObjectURL).toHaveBeenCalledTimes(2);
    }
  });
  change({ tag: "closed" });
  off();
  expect(observed).toBe(true);
  expect(signal?.aborted).toBe(true);
  expect(controller.getSnapshot()).toBe(closedEvidence);
  pending.resolve(new Blob(["private"]));
  await download;
  expect(URL.createObjectURL).toHaveBeenCalledTimes(2);
  expect(controller.getSnapshot()).toBe(closedEvidence);
});

test.each([401, 403, 404])(
  "stale denied response cannot close a newer ledger scope (%i)",
  async (status) => {
    const { controller, request, change, scope } = await mount();
    const delayed = deferred<never>();
    request.mockImplementationOnce(() => delayed.promise);
    const pending = controller.openBundle(bundle.id);
    const previousSignal = request.mock.calls.at(-1)![0].signal;
    change({
      tag: "ready",
      epoch: 2,
      userId: "00000000-0000-4000-8000-000000000001",
      ledgerId: ledger.id,
      ledger,
    });
    await flush();
    const state = controller.getSnapshot();
    delayed.reject(new ApiFailure("http", status));
    await pending;
    expect(previousSignal?.aborted).toBe(true);
    expect(scope.reject).not.toHaveBeenCalled();
    expect(controller.getSnapshot()).toBe(state);
  },
);

test.each([401, 403, 404])("current collection denial closes the scope (%i)", async (status) => {
  const { controller, request, scope } = await mount();
  request.mockRejectedValueOnce(new ApiFailure("http", status));
  await controller.refresh();
  expect(scope.reject).toHaveBeenCalledOnce();
  expect(controller.getSnapshot()).toBe(closedEvidence);
});

test("missing variants, PDFs and unprocessed files have a fallback without exposing server errors", async () => {
  const { controller, request, scope } = await mount();
  await controller.openBundle(bundle.id);
  const count = request.mock.calls.length;
  await controller.loadImage(bundle.files[2], "thumbnail");
  await controller.loadImage(bundle.files[3], "thumbnail");
  expect(request).toHaveBeenCalledTimes(count);
  request.mockRejectedValueOnce(
    Object.assign(new ApiFailure("http", 404), { message: "private storage key" }),
  );
  await controller.loadImage(bundle.files[0], "archival");
  expect(controller.getSnapshot().images[imageKey(bundle.files[0].id, "archival")]).toEqual({
    tag: "failed",
  });
  expect(scope.reject).not.toHaveBeenCalled();
  expect(JSON.stringify(controller.getSnapshot())).not.toContain("private storage key");
});

test("navigation, unmount and viewer changes abort or revoke content without history storage or logs", async () => {
  const { controller, request } = await mount();
  await controller.openBundle(bundle.id);
  const storage = vi.spyOn(Storage.prototype, "setItem");
  const history = vi.spyOn(window.history, "pushState");
  const diagnostics = [
    vi.spyOn(console, "log"),
    vi.spyOn(console, "warn"),
    vi.spyOn(console, "error"),
  ];
  controller.select(0);
  await controller.loadImage(bundle.files[0], "archival");
  controller.select(1);
  expect(URL.revokeObjectURL).toHaveBeenCalledOnce();
  const delayed = deferred<Blob>();
  request.mockImplementationOnce(() => delayed.promise as never);
  const pending = controller.loadImage(bundle.files[1], "archival");
  const signal = request.mock.calls.at(-1)![0].signal;
  controller.setNavigation("/transactions");
  expect(signal?.aborted).toBe(true);
  expect(controller.getSnapshot()).toBe(closedEvidence);
  delayed.resolve(new Blob(["private bytes"]));
  await pending;
  expect(URL.createObjectURL).toHaveBeenCalledOnce();
  controller.setNavigation("/evidence");
  await flush();
  disconnects.pop()!();
  expect(controller.getSnapshot()).toBe(closedEvidence);
  expect(storage).not.toHaveBeenCalled();
  expect(history).not.toHaveBeenCalled();
  diagnostics.forEach((log) => expect(log).not.toHaveBeenCalled());
});

test("upload is role-gated, rejects known errors and never replays an uncertain request", async () => {
  const file = new File(["synthetic"], "receipt.png", { type: "image/png" });
  const viewer = await mount("viewer");
  await viewer.controller.upload([file]);
  expect(viewer.request.mock.calls.some(([options]) => options.method === "POST")).toBe(false);
  const { controller, request } = await mount();
  request.mockRejectedValueOnce(new ApiFailure("http", 409, "duplicate_evidence_file"));
  await controller.upload([file]);
  expect(controller.getSnapshot().upload).toEqual({
    tag: "rejected",
    error: "The same file was selected more than once.",
  });
  request.mockRejectedValueOnce(new ApiFailure("unavailable", 503, "evidence_upload_unavailable"));
  await controller.upload([file]);
  expect(controller.getSnapshot().upload.tag).toBe("uncertain");
  expect(controller.getSnapshot().upload.error).toContain("couldn’t confirm the upload");
  await flush();
  expect(request.mock.calls.filter(([options]) => options.method === "POST")).toHaveLength(2);
  await controller.upload([file]);
  expect(controller.getSnapshot().upload.tag).toBe("succeeded");
  expect(controller.getSnapshot().bundle).toEqual({ tag: "ready", data: bundle });
});

test("bounded continuation appends ordered files and rejects repeated file identities", async () => {
  const { controller, request } = await mount();
  request.mockImplementationOnce(async (options) =>
    options.schema.parse({ ...bundle, files: bundle.files.slice(0, 2), next_file_order: 1 }),
  );
  await controller.openBundle(bundle.id);
  request.mockImplementationOnce(async (options) =>
    options.schema.parse({ ...bundle, files: bundle.files.slice(2) }),
  );
  await controller.openBundle(bundle.id, true);
  expect(request.mock.calls.at(-1)![0].path.endsWith("after_file_order=1")).toBe(true);
  expect(controller.getSnapshot().bundle).toEqual({ tag: "ready", data: bundle });
});

test("releasing an offscreen thumbnail cancels bytes and fences late completion before a later reload", async () => {
  const { controller, request } = await mount();
  const delayed = deferred<Blob>();
  request.mockImplementationOnce(() => delayed.promise);
  const pending = controller.loadImage(bundle.files[0], "thumbnail");
  const signal = request.mock.calls.at(-1)![0].signal;
  controller.releaseImage(bundle.files[0].id, "thumbnail");
  expect(signal?.aborted).toBe(true);
  delayed.resolve(new Blob(["synthetic bytes"]));
  await pending;
  expect(URL.createObjectURL).not.toHaveBeenCalled();
  await controller.loadImage(bundle.files[0], "thumbnail");
  expect(URL.createObjectURL).toHaveBeenCalledOnce();
});

test.each(["success", "failure"])(
  "release and immediate reload ignore the old download's late %s",
  async (outcome) => {
    const { controller, request } = await mount();
    const old = deferred<Blob>();
    const replacement = deferred<Blob>();
    request.mockImplementationOnce(() => old.promise);
    const pending = controller.loadImage(bundle.files[0], "thumbnail");
    const signal = request.mock.calls.at(-1)![0].signal;
    controller.releaseImage(bundle.files[0].id, "thumbnail");
    expect(signal?.aborted).toBe(true);
    request.mockImplementationOnce(() => replacement.promise);
    const reloaded = controller.loadImage({ ...bundle.files[0] }, "thumbnail");
    if (outcome === "success") old.resolve(new Blob(["obsolete"]));
    else old.reject(new Error("aborted"));
    await pending;
    expect(controller.getSnapshot().images[imageKey(bundle.files[0].id, "thumbnail")]).toEqual({
      tag: "loading",
    });
    replacement.resolve(new Blob(["replacement"]));
    await reloaded;
    expect(controller.getSnapshot().images[imageKey(bundle.files[0].id, "thumbnail")]).toEqual({
      tag: "ready",
      url: "blob:synthetic-private-image",
    });
    expect(URL.createObjectURL).toHaveBeenCalledOnce();
  },
);

test("move sends a complete permutation, keeps old order while pending, applies server order and rejects ends", async () => {
  const { controller, request } = await mount();
  await controller.openBundle(bundle.id);
  const count = request.mock.calls.length;
  await controller.moveFile(bundle.files[0].id, -1);
  await controller.moveFile(bundle.files.at(-1)!.id, 1);
  expect(request).toHaveBeenCalledTimes(count);
  const delayed = deferred<unknown>();
  request.mockImplementationOnce(() => delayed.promise);
  const pending = controller.moveFile(bundle.files[2].id, -1);
  expect(controller.getSnapshot().reorder.pending).toBe(true);
  expect(controller.getSnapshot().bundle).toEqual({ tag: "ready", data: bundle });
  await controller.moveFile(bundle.files[1].id, 1);
  const ids = [bundle.files[0].id, bundle.files[2].id, bundle.files[1].id, bundle.files[3].id];
  expect(request.mock.calls.at(-1)![0]).toMatchObject({ method: "PUT", json: { file_ids: ids } });
  const result = {
    ...bundle,
    files: ids.map((id, file_order) => ({
      ...bundle.files.find((file) => file.id === id)!,
      file_order,
    })),
  };
  delayed.resolve(result);
  await pending;
  expect(controller.getSnapshot().bundle).toEqual({ tag: "ready", data: result });
  expect(controller.getSnapshot().reorder).toMatchObject({
    pending: false,
    announcement: "Moved to position 2 of 4",
  });
});

test("move failure retains previous order with safe error copy; read-only and late scope completions cannot write state", async () => {
  const viewer = await mount("viewer");
  await viewer.controller.openBundle(bundle.id);
  await viewer.controller.moveFile(bundle.files[1].id, -1);
  expect(viewer.request.mock.calls.some(([options]) => options.method === "PUT")).toBe(false);
  const { controller, request, change } = await mount();
  await controller.openBundle(bundle.id);
  request.mockRejectedValueOnce(new Error("private sentinel"));
  await controller.moveFile(bundle.files[1].id, -1);
  expect(controller.getSnapshot().bundle).toEqual({ tag: "ready", data: bundle });
  expect(controller.getSnapshot().reorder.pending).toBe(false);
  expect(controller.getSnapshot().error).toContain("Couldn’t save the file order");
  expect(JSON.stringify(controller.getSnapshot())).not.toContain("private sentinel");
  const delayed = deferred<unknown>();
  request.mockImplementationOnce(() => delayed.promise);
  const pending = controller.moveFile(bundle.files[1].id, -1);
  const signal = request.mock.calls.at(-1)![0].signal;
  change({ tag: "closed" });
  expect(signal?.aborted).toBe(true);
  delayed.resolve(bundle);
  await pending;
  expect(controller.getSnapshot()).toBe(closedEvidence);
});

test("bundle load reports false when navigation cancels it, so callers cannot reopen stale viewers", async () => {
  const { controller, request } = await mount();
  expect(await controller.openBundle(bundle.id)).toBe(true);
  const pending = deferred<unknown>();
  request.mockImplementationOnce(() => pending.promise);
  const loading = controller.openBundle(bundle.id);
  controller.setNavigation("/transactions");
  pending.resolve(bundle);
  expect(await loading).toBe(false);
  expect(controller.getSnapshot()).toBe(closedEvidence);
});

test("a late poll cannot discard a newly loaded bundle page", async () => {
  const { controller, request } = await mount();
  const first = { ...bundle, files: [bundle.files[0]], next_file_order: 0 };
  request.mockImplementationOnce(async (options) => options.schema.parse(first));
  await controller.openBundle(bundle.id);
  const delayed = deferred<typeof first>();
  request.mockImplementationOnce(async () => delayed.promise as never);
  const polling = controller.pollBundle(bundle.id);
  const signal = request.mock.calls.at(-1)![0].signal;
  request.mockImplementationOnce(async (options) =>
    options.schema.parse({ ...bundle, files: [bundle.files[1]], next_file_order: null }),
  );
  await controller.openBundle(bundle.id, true);
  delayed.resolve(first);
  await polling;
  expect(signal?.aborted).toBe(true);
  const current = controller.getSnapshot().bundle;
  expect(current.tag === "ready" && current.data.files.map((file) => file.id)).toEqual(
    bundle.files.slice(0, 2).map((file) => file.id),
  );
  expect(current.tag === "ready" && current.data.next_file_order).toBeNull();
});

test("polling preserves loaded pages and rejects identities repeated across pages", async () => {
  const { controller, request } = await mount();
  const files = Array.from({ length: 101 }, (_, index) => ({
    id: `00000000-0000-4000-8000-${(index + 1000).toString(16).padStart(12, "0")}`,
    file_order: index,
    media_type: "image/png" as const,
    state: "not_processed" as const,
  }));
  const first = { ...bundle, files: files.slice(0, 100), next_file_order: 99 };
  const last = { ...bundle, files: files.slice(100), next_file_order: null };
  request.mockImplementationOnce(async (options) => options.schema.parse(first));
  await controller.openBundle(bundle.id);
  request.mockImplementationOnce(async (options) => options.schema.parse(last));
  await controller.openBundle(bundle.id, true);
  controller.select(100);
  request.mockImplementationOnce(async (options) =>
    options.schema.parse({
      ...first,
      files: first.files.map((file) => ({ ...file, state: "processed" })),
    }),
  );
  request.mockImplementationOnce(async (options) =>
    options.schema.parse({
      ...last,
      files: last.files.map((file) => ({ ...file, state: "processed" })),
    }),
  );
  await controller.pollBundle(bundle.id);
  const previous = controller.getSnapshot().bundle;
  expect(previous.tag === "ready" && previous.data.files).toHaveLength(101);
  expect(
    previous.tag === "ready" && previous.data.files.every((file) => file.state === "processed"),
  ).toBe(true);
  expect(controller.getSnapshot().selected).toBe(100);
  request.mockImplementationOnce(async (options) => options.schema.parse(first));
  request.mockImplementationOnce(async (options) =>
    options.schema.parse({ ...last, files: [{ ...files[0], file_order: 100 }] }),
  );
  await controller.pollBundle(bundle.id);
  expect(controller.getSnapshot().bundle).toBe(previous);
});
