import { expect, test, vi } from "vitest";
import { createTextEntryController } from "../../features/proposals/text-entry-controller";
import { ApiFailure } from "../../lib/api";
import { evidenceEnvironment, deferred } from "./evidence-support";
import { proposalFixture } from "../e2e/proposal-support";

const proposal = () => ({
  ...proposalFixture(),
  evidence_bundle_id: null,
  origin: "natural_language",
});
function environment(role: "owner" | "viewer" = "owner") {
  const env = evidenceEnvironment(role);
  env.request.mockResolvedValue(proposal());
  const controller = createTextEntryController(env.auth, env.scope);
  const disconnect = controller.connect();
  return { ...env, controller, disconnect };
}

test("bounded text creates one proposal, retains input, and never calls manual transactions", async () => {
  const e = environment();
  for (const value of ["", "  ", "x".repeat(4001)]) {
    e.controller.updateText(value);
    await e.controller.submit();
    expect(e.request).not.toHaveBeenCalled();
  }
  e.controller.updateText("paid 18 cash for lunch at Panera yesterday");
  const wait = deferred<unknown>();
  e.request.mockImplementationOnce(() => wait.promise);
  const pending = e.controller.submit();
  await e.controller.submit();
  expect(e.request).toHaveBeenCalledOnce();
  expect(e.request.mock.lastCall![0]).toMatchObject({
    method: "POST",
    json: { text: "paid 18 cash for lunch at Panera yesterday" },
    cache: "no-store",
  });
  expect(e.request.mock.lastCall![0].path).toMatch(/\/proposals$/);
  wait.resolve(proposal());
  await pending;
  expect(e.controller.getSnapshot()).toMatchObject({
    busy: false,
    text: "paid 18 cash for lunch at Panera yesterday",
    proposal: { origin: "natural_language" },
  });
  e.controller.closeReview();
  expect(e.controller.getSnapshot().text).toContain("Panera");
  e.disconnect();
  expect(e.controller.getSnapshot().text).toBe("");
});

test("503 observes Retry-After, sanitizes errors and only retries by an explicit submission", async () => {
  const e = environment();
  e.controller.updateText("private description");
  e.request.mockRejectedValueOnce(
    new ApiFailure("unavailable", 503, "private-provider-sentinel", 3),
  );
  await e.controller.submit();
  expect(e.controller.getSnapshot()).toMatchObject({
    text: "private description",
    proposal: null,
    busy: false,
  });
  expect(e.controller.getSnapshot().error).not.toContain("private-provider-sentinel");
  await e.controller.submit();
  expect(e.request).toHaveBeenCalledOnce();
  const clock = vi.spyOn(Date, "now").mockReturnValue(Date.now() + 4000);
  expect(e.request).toHaveBeenCalledOnce();
  await e.controller.submit();
  expect(e.request).toHaveBeenCalledTimes(2);
  clock.mockRestore();
  e.disconnect();
});

test("429 retains description, explains the pause and blocks early resubmission", async () => {
  const e = environment();
  e.controller.updateText("paid 18 cash for lunch");
  e.request.mockRejectedValueOnce(new ApiFailure("http", 429, "rate_limited", 3600));
  const now = Date.now();
  await e.controller.submit();
  expect(e.controller.getSnapshot()).toMatchObject({
    text: "paid 18 cash for lunch",
    proposal: null,
    busy: false,
    error: "Draft limit reached. Your description is still here. Please try again after the pause.",
  });
  expect(e.controller.getSnapshot().retryAt).toBeGreaterThanOrEqual(now + 3600_000);
  await e.controller.submit();
  expect(e.request).toHaveBeenCalledOnce();
  const clock = vi.spyOn(Date, "now").mockReturnValue(now + 3601_000);
  await e.controller.submit();
  expect(e.request).toHaveBeenCalledTimes(2);
  clock.mockRestore();
  e.disconnect();
});

test.each(["unavailable", "http", "contract"] as const)(
  "%s errors keep the text and return only fixed recovery copy",
  async (kind) => {
    const e = environment();
    e.controller.updateText("private input");
    e.request.mockRejectedValueOnce(
      new ApiFailure(kind, kind === "http" ? 422 : undefined, "private-provider-sentinel"),
    );
    await e.controller.submit();
    expect(e.controller.getSnapshot().text).toBe("private input");
    expect(e.controller.getSnapshot().error).toBeTruthy();
    expect(e.controller.getSnapshot().error).not.toContain("private-provider-sentinel");
    e.disconnect();
  },
);

test("viewer cannot create; role/session/ledger loss aborts and fences late responses", async () => {
  const viewer = environment("viewer");
  viewer.controller.updateText("salary 3200 from Acme");
  await viewer.controller.submit();
  expect(viewer.request).not.toHaveBeenCalled();
  viewer.disconnect();
  const e = environment();
  const wait = deferred<unknown>();
  e.request.mockImplementationOnce(() => wait.promise);
  e.controller.updateText("private input");
  const pending = e.controller.submit();
  e.change({ tag: "closed" });
  expect(e.request.mock.lastCall![0].signal?.aborted).toBe(true);
  wait.resolve(proposal());
  await pending;
  expect(e.controller.getSnapshot()).toMatchObject({
    text: "",
    proposal: null,
    busy: false,
    writable: false,
  });
  e.disconnect();
});

test.each([401, 403, 404])("%s rejects scope and purges private text", async (status) => {
  const e = environment();
  e.controller.updateText("private input");
  e.request.mockRejectedValueOnce(new ApiFailure("http", status));
  await e.controller.submit();
  expect(e.scope.reject).toHaveBeenCalledOnce();
  expect(e.controller.getSnapshot()).toMatchObject({ text: "", proposal: null });
  e.disconnect();
});

test("editor can create while a new ledger scope cannot inherit the old text or response", async () => {
  const e = environment();
  const original = e.scope.getSnapshot();
  if (original.tag !== "ready") throw new Error("setup");
  e.change({ ...original, ledger: { ...original.ledger, role: "editor" } });
  e.controller.updateText("salary 3200 from Acme");
  await e.controller.submit();
  expect(e.controller.getSnapshot().proposal).not.toBeNull();
  e.controller.closeReview();
  const wait = deferred<unknown>();
  e.request.mockImplementationOnce(() => wait.promise);
  const pending = e.controller.submit();
  e.change({ ...original, epoch: 2, ledgerId: "00000000-0000-4000-8000-000000000099" });
  wait.resolve(proposal());
  await pending;
  expect(e.controller.getSnapshot()).toMatchObject({ text: "", proposal: null, busy: false });
  e.disconnect();
});
