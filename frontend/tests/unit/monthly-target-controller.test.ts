import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import type { AuthState } from "../../lib/auth/session";
import type { WorkspaceScope, WorkspaceScopeSource } from "../../features/transactions/workspace";
import {
  closedTargetState,
  createMonthlyTargetController,
} from "../../features/targets/controller";
import type { MonthlyTarget } from "../../features/targets/contracts";

const userId = "00000000-0000-4000-8000-000000000001";
const ledgerId = "00000000-0000-4000-8000-000000000002";
const target: MonthlyTarget = {
  id: "00000000-0000-4000-8000-000000000003",
  month: "2026-09",
  currency: "USD",
  target_amount: "0.0000",
  notes: null,
  created_at: "2026-09-01T00:00:00.000000Z",
  updated_at: "2026-09-01T00:00:00.000000Z",
};
const ledger = {
  id: ledgerId,
  name: "Synthetic ledger",
  role: "owner" as const,
  timezone: "UTC",
  base_currency: "USD",
};
const disposers: (() => void)[] = [];
beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-09-12T12:00:00Z"));
});
afterEach(() => {
  for (const dispose of disposers.splice(0)) dispose();
  vi.useRealTimers();
});
const flush = async () => {
  for (let i = 0; i < 10; i += 1) await Promise.resolve();
};
function deferred() {
  let resolve!: (value: unknown) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<unknown>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}
async function harness(
  options: {
    saved?: MonthlyTarget | null;
    timezone?: string;
    currency?: string;
    role?: "owner" | "editor" | "viewer";
    connect?: boolean;
  } = {},
) {
  const selected = {
    ...ledger,
    timezone: options.timezone ?? ledger.timezone,
    base_currency: options.currency ?? ledger.base_currency,
    role: options.role ?? ledger.role,
  };
  let scopeState: WorkspaceScope = { tag: "ready", epoch: 1, userId, ledgerId, ledger: selected };
  let identity: AuthState = {
    tag: "authenticated",
    pending: false,
    me: { user: { id: userId, email: null, display_name: null }, ledgers: [selected] },
  };
  let stored = options.saved ?? null;
  const listeners = new Set<() => void>();
  const reject = vi.fn();
  const scope: WorkspaceScopeSource = {
    getSnapshot: () => scopeState,
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    reject,
  };
  const responses: (unknown | Promise<unknown>)[] = [];
  const calls: ApiRequest<unknown>[] = [];
  const request = async <T>(input: ApiRequest<T>): Promise<T> => {
    calls.push(input);
    let value: unknown;
    if (responses.length) {
      value = await responses.shift();
      if (value instanceof Error) throw value;
    } else if (input.method === "GET") {
      const query = new URL(input.path, "https://synthetic.invalid").searchParams;
      value = { month: query.get("month"), currency: query.get("currency"), target: stored };
    } else if (input.method === "DELETE") value = { cleared: true };
    else value = target;
    return input.schema.parse(value);
  };
  const controller = createMonthlyTargetController({ getSnapshot: () => identity, request }, scope);
  if (options.connect !== false) {
    disposers.push(controller.connect());
    controller.setNavigation("/targets");
    await flush();
  }
  return {
    controller,
    calls,
    responses,
    reject,
    listeners,
    writes: () => calls.filter((call) => call.method !== "GET"),
    setStored: (value: MonthlyTarget | null) => {
      stored = value;
    },
    close: () => {
      scopeState = { tag: "closed" };
      for (const listener of listeners) listener();
    },
    role: (role: "viewer" | "editor") => {
      const next = { ...selected, role };
      scopeState = { tag: "ready", epoch: 1, userId, ledgerId, ledger: next };
      identity = {
        tag: "authenticated",
        pending: false,
        me: { user: { id: userId, email: null, display_name: null }, ledgers: [next] },
      };
      for (const listener of listeners) listener();
    },
  };
}
test("construction is inert; connect and scope closure balance subscriptions and purge private drafts", async () => {
  const h = await harness({ connect: false });
  expect(h.controller.getSnapshot()).toEqual(closedTargetState);
  expect(h.calls).toHaveLength(0);
  expect(h.listeners.size).toBe(0);
  const stop = h.controller.connect();
  h.controller.setNavigation("/targets");
  await flush();
  expect(h.calls).toHaveLength(1);
  expect(h.listeners.size).toBe(1);
  h.controller.updateDraft("notes", "Synthetic note");
  h.close();
  expect(h.controller.getSnapshot()).toEqual(closedTargetState);
  stop();
  expect(h.listeners.size).toBe(0);
});
test("invalid metadata has no guessed fallback; selection edits wait for Apply and dirty changes require consent", async () => {
  const h = await harness({ timezone: "Invalid/Zone", currency: "usd" });
  expect(h.calls).toHaveLength(0);
  expect(h.controller.getSnapshot().applied).toBeNull();
  h.controller.updateSelectionDraft("month", "0000-09");
  h.controller.updateSelectionDraft("currency", "USD");
  expect(await h.controller.applySelection()).toBe("invalid");
  h.controller.updateSelectionDraft("month", "2026-09");
  expect(h.calls).toHaveLength(0);
  expect(await h.controller.applySelection()).toBe("applied");
  h.controller.updateDraft("amount", "12.34");
  const draft = h.controller.getSnapshot().draft;
  h.controller.updateSelectionDraft("month", "2026-10");
  expect(await h.controller.applySelection()).toBe("confirm_discard");
  expect(h.controller.getSnapshot().draft).toBe(draft);
  expect(h.calls).toHaveLength(1);
  expect(await h.controller.applySelection(true)).toBe("applied");
  expect(h.controller.getSnapshot().draft?.amount).toBe("");
  expect(h.calls).toHaveLength(2);
  expect(h.writes()).toHaveLength(0);
});
test("zero, absence and failed read are distinct; GET retries are explicit and bounded", async () => {
  const h = await harness();
  expect(h.controller.getSnapshot().resource).toMatchObject({
    tag: "ready",
    data: { target: null },
  });
  h.setStored(target);
  await h.controller.refresh();
  expect(h.controller.getSnapshot().draft?.amount).toBe("0.0000");
  h.responses.push(new ApiFailure("unavailable", 503, "monthly_target_unavailable", 2));
  await h.controller.refresh();
  expect(h.controller.getSnapshot().resource.tag).toBe("failed");
  const count = h.calls.length;
  await h.controller.refresh();
  expect(h.calls).toHaveLength(count);
  await vi.advanceTimersByTimeAsync(2000);
  expect(h.calls).toHaveLength(count);
  await h.controller.refresh();
  expect(h.controller.getSnapshot().resource.tag).toBe("ready");
});
test.each(["create", "update", "clear"] as const)(
  "uncertain %s freezes the draft and needs GET, review and a separate new action",
  async (intent) => {
    const h = await harness({ saved: intent === "create" ? null : target });
    h.controller.updateDraft("amount", "1.25");
    h.responses.push(new ApiFailure("unavailable"));
    await (intent === "clear" ? h.controller.clear() : h.controller.save());
    const submitted = h.controller.getSnapshot().submitted;
    expect(h.controller.getSnapshot().mutation.tag).toBe("uncertain");
    expect(h.writes()).toHaveLength(1);
    h.controller.updateDraft("amount", "9");
    expect(h.controller.getSnapshot().draft?.amount).toBe("1.25");
    await h.controller.save();
    await h.controller.clear();
    expect(h.writes()).toHaveLength(1);
    h.controller.setNavigation("/reports");
    h.controller.setNavigation("/targets");
    await flush();
    expect(h.controller.getSnapshot().submitted).toBe(submitted);
    expect(h.writes()).toHaveLength(1);
    expect(h.controller.resumeReviewedDraft()).toBe(false);
    h.responses.push(new ApiFailure("unavailable"));
    await h.controller.checkSaved();
    expect(h.controller.resumeReviewedDraft()).toBe(false);
    h.setStored({ ...target, id: ledgerId });
    await h.controller.checkSaved();
    expect(h.writes()).toHaveLength(1);
    expect(h.controller.getSnapshot().readbackReady).toBe(true);
    await h.controller.save();
    expect(h.writes()).toHaveLength(1);
    expect(h.controller.resumeReviewedDraft()).toBe(true);
    expect(h.writes()).toHaveLength(1);
    expect(h.controller.getSnapshot().draft?.baseline?.id).toBe(ledgerId);
    h.responses.push({ ...target, id: ledgerId, target_amount: "1.2500" });
    await h.controller.save();
    expect(h.writes()).toHaveLength(2);
    expect(h.writes()[1].path.endsWith(ledgerId)).toBe(true);
  },
);
test.each([
  new ApiFailure("contract"),
  new ApiFailure("http", 500, "internal_error"),
  new ApiFailure("http", 409, "unrecognized"),
])("malformed or unrecognized mutation outcomes stay uncertain", async (error) => {
  const h = await harness();
  h.controller.updateDraft("amount", "0");
  h.responses.push(error);
  await h.controller.save();
  expect(h.controller.getSnapshot().mutation.tag).toBe("uncertain");
});
test("item404 retains the ledger and requires explicit readback; duplicate create never upserts", async () => {
  const h = await harness({ saved: target });
  h.controller.updateDraft("amount", "1");
  h.responses.push(new ApiFailure("http", 404, "not_found"));
  await h.controller.save();
  expect(h.reject).not.toHaveBeenCalled();
  expect(h.controller.getSnapshot().mutation.tag).toBe("rejected");
  const reads = h.calls.length;
  await h.controller.save();
  expect(h.calls).toHaveLength(reads);
  h.setStored(null);
  await h.controller.checkSaved();
  expect(h.controller.resumeReviewedDraft()).toBe(true);
  h.responses.push(new ApiFailure("http", 409, "monthly_target_conflict"));
  await h.controller.save();
  expect(h.writes().at(-1)?.method).toBe("POST");
  const count = h.writes().length;
  await h.controller.save();
  expect(h.writes()).toHaveLength(count);
});
test("editing after a definite conflict survives review while the original submission stays separate", async () => {
  const h = await harness();
  h.controller.updateDraft("amount", "1");
  h.responses.push(new ApiFailure("http", 409, "monthly_target_conflict"));
  await h.controller.save();
  const submitted = h.controller.getSnapshot().submitted;
  h.controller.updateDraft("amount", "2");
  h.setStored(target);
  await h.controller.checkSaved();
  expect(h.controller.resumeReviewedDraft()).toBe(true);
  expect(h.controller.getSnapshot().draft?.amount).toBe("2");
  expect(h.controller.getSnapshot().submitted).toBe(submitted);
});
test("definite validation rejection stays editable; successful zero and clear use real acknowledgement", async () => {
  const h = await harness();
  h.controller.updateDraft("amount", "0");
  h.responses.push(new ApiFailure("http", 422, "validation_error"));
  await h.controller.save();
  expect(h.controller.getSnapshot().mutation.tag).toBe("rejected");
  h.controller.updateDraft("notes", "updated");
  h.responses.push(target);
  await h.controller.save();
  expect(h.controller.getSnapshot().resource).toMatchObject({ tag: "ready", data: { target } });
  expect(h.controller.getSnapshot().dirty).toBe(false);
  await h.controller.clear();
  expect(h.controller.getSnapshot().resource).toMatchObject({
    tag: "ready",
    data: { target: null },
  });
  expect(h.controller.getSnapshot().draft?.amount).toBe("");
});
test("pending navigation aborts ownership without assuming rollback and double activation dispatches once", async () => {
  const h = await harness();
  h.controller.updateDraft("amount", "0");
  const pending = deferred();
  h.responses.push(pending.promise);
  const save = h.controller.save();
  await h.controller.save();
  expect(h.writes()).toHaveLength(1);
  h.controller.setNavigation("/reports");
  expect(h.controller.getSnapshot().mutation.tag).toBe("uncertain");
  pending.resolve(target);
  await save;
  expect(h.controller.getSnapshot().resource.tag).toBe("idle");
  expect(h.controller.getSnapshot().mutation.tag).toBe("uncertain");
});
test.each([401, 403, 404])("old %s cannot reject a new selection or role owner", async (status) => {
  const h = await harness();
  const pending = deferred();
  h.responses.push(pending.promise);
  const old = h.controller.refresh();
  h.controller.updateSelectionDraft("month", "2026-10");
  await h.controller.applySelection();
  pending.reject(new ApiFailure("http", status, "not_found"));
  await old;
  expect(h.reject).not.toHaveBeenCalled();
  expect(h.controller.getSnapshot().applied?.month).toBe("2026-10");
  h.controller.updateDraft("notes", "private target draft");
  h.role("viewer");
  expect(h.controller.getSnapshot().draft).toBeNull();
  expect(h.controller.getSnapshot().submitted).toBeNull();
  expect(h.controller.getSnapshot().readOnly).toBe(true);
  await flush();
  const count = h.writes().length;
  await h.controller.save();
  await h.controller.clear();
  expect(h.writes()).toHaveLength(count);
});
test.each([401, 403, 404])(
  "current collection denial %s closes private target state",
  async (status) => {
    const h = await harness();
    h.controller.updateDraft("notes", "private");
    h.responses.push(new ApiFailure("http", status, "not_found"));
    await h.controller.refresh();
    expect(h.reject).toHaveBeenCalledOnce();
    expect(h.controller.getSnapshot()).toEqual(closedTargetState);
  },
);
