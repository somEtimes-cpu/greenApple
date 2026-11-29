import { act, cleanup, render } from "@testing-library/react";
import { StrictMode, useLayoutEffect } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
  TransactionWorkspaceProvider,
  useTransactionWorkspace,
} from "../../features/transactions/workspace";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import type { AuthState } from "../../lib/auth/session";
const control = vi.hoisted(() => ({
  state: { tag: "initializing", pending: false } as AuthState,
  observers: new Set<(state: AuthState) => void>(),
  request: vi.fn(),
  signOut: vi.fn(),
}));
vi.mock("../../app/auth-provider", () => ({
  useAuth: () => ({
    getSnapshot: () => control.state,
    observeState: (observer: (state: AuthState) => void) => {
      control.observers.add(observer);
      observer(control.state);
      return () => control.observers.delete(observer);
    },
    request: control.request,
    signOut: control.signOut,
  }),
}));
const id = "00000000-0000-4000-8000-000000000001";
const other = "00000000-0000-4000-8000-000000000002";
const time = "2026-10-08T00:00:00.123456Z";
const ledger = {
  id,
  name: "Ledger",
  role: "owner" as const,
  base_currency: "USD",
  timezone: "UTC",
};
const me = { user: { id, email: null, display_name: null }, ledgers: [ledger] };
const category = {
  id,
  name: "Ordinary",
  direction_scope: "both",
  is_system: false,
  is_active: true,
  sort_order: 0,
  created_at: time,
  updated_at: time,
};
const detail = {
  id,
  direction: "outflow",
  transaction_kind: "purchase",
  amount: "1.0000",
  currency: "USD",
  occurred_on: "2026-10-08",
  occurred_at: null,
  merchant_display_name: null,
  source_name: null,
  payment_method_id: null,
  status: "confirmed",
  notes: null,
  allocations: [{ category_id: id, amount: "1.0000" }],
  items: [
    {
      id,
      item_order: 0,
      raw_description: "Synthetic eggs",
      quantity: null,
      unit_price: null,
      total_amount: "1.0000",
      category_id: id,
      user_confirmed: false,
    },
  ],
  created_at: time,
  updated_at: time,
};
function gate<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}
let workspace!: ReturnType<typeof useTransactionWorkspace>;
function Probe() {
  const current = useTransactionWorkspace();
  useLayoutEffect(() => {
    workspace = current;
  });
  return null;
}
function mount(strict = false) {
  const content = (
    <TransactionWorkspaceProvider>
      <Probe />
    </TransactionWorkspaceProvider>
  );
  return render(strict ? <StrictMode>{content}</StrictMode> : content);
}
function emit(state: AuthState) {
  act(() => {
    control.state = state;
    for (const observer of control.observers) observer(state);
  });
}
async function ready() {
  emit({ tag: "authenticated", pending: false, me });
  await act(async () => {});
}
function fill() {
  act(() => {
    workspace.beginCreate();
  });
  const draft = workspace.state.draft!;
  act(() => {
    workspace.updateDraft({
      ...draft,
      fields: { ...draft.fields, amount: "1" },
      rows: [{ key: "row", category_id: id, amount: "1" }],
    });
  });
}
beforeEach(() => {
  control.state = { tag: "initializing", pending: false };
  control.observers.clear();
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("categories?")
      ? { categories: [category] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
        : options.path.includes("transactions?")
          ? { transactions: [], next_cursor: null }
          : detail,
  );
});
afterEach(cleanup);

test("one membership selects; token rotation preserves draft and temporary verification hides then restores it", async () => {
  mount();
  await ready();
  fill();
  const draft = workspace.state.draft;
  emit({ tag: "authenticated", pending: false, me: { ...me } });
  expect(workspace.state.draft === draft).toBe(true);
  emit({ tag: "bootstrapping", pending: false });
  expect(
    workspace.state.tag === "locked" &&
      workspace.state.draft === null &&
      workspace.state.ledger === null,
  ).toBe(true);
  await ready();
  expect(workspace.state.draft === draft && workspace.state.ledger?.id === id).toBe(true);
});
test.each(["unauthenticated", "authenticating", "auth_error", "provisioning_conflict"] as const)(
  "terminal transition purges synchronously (case %#)",
  async (tag) => {
    mount();
    await ready();
    fill();
    const state: AuthState =
      tag === "auth_error" ? { tag, reason: "contract", pending: false } : { tag, pending: false };
    emit(state);
    expect(
      workspace.state.draft === null &&
        workspace.state.ledger === null &&
        workspace.state.history.tag === "idle" &&
        workspace.state.detail.tag === "idle",
    ).toBe(true);
    await ready();
    expect(workspace.state.draft === null).toBe(true);
  },
);
test("other user or missing selected membership clears every private draft before new scope", async () => {
  mount();
  await ready();
  fill();
  emit({ tag: "authenticated", pending: false, me: { ...me, user: { ...me.user, id: other } } });
  expect(workspace.state.draft === null && workspace.state.history.tag === "idle").toBe(true);
  fill();
  emit({
    tag: "authenticated",
    pending: false,
    me: { ...me, user: { ...me.user, id: other }, ledgers: [{ ...ledger, id: other }] },
  });
  expect(workspace.state.draft === null && workspace.state.ledger?.id === other).toBe(true);
});
test("multiple memberships require explicit selection; switching dirty scope requires confirmed discard", async () => {
  mount();
  emit({
    tag: "authenticated",
    pending: false,
    me: { ...me, ledgers: [ledger, { ...ledger, id: other, name: "Other" }] },
  });
  expect(workspace.state.ledger === null).toBe(true);
  act(() => {
    workspace.selectLedger(id);
  });
  await act(async () => {});
  fill();
  let switched = true;
  act(() => {
    switched = workspace.selectLedger(other);
  });
  expect(!switched && workspace.state.ledger?.id === id && workspace.state.draft !== null).toBe(
    true,
  );
  act(() => {
    switched = workspace.selectLedger(other, true);
  });
  expect(switched && workspace.state.ledger?.id === other && workspace.state.draft === null).toBe(
    true,
  );
});
test("role loss makes existing draft read-only; forbidden request cannot save", async () => {
  mount();
  await ready();
  fill();
  emit({
    tag: "authenticated",
    pending: false,
    me: { ...me, ledgers: [{ ...ledger, role: "viewer" }] },
  });
  expect(workspace.state.readOnly && workspace.state.draft !== null).toBe(true);
  const before = control.request.mock.calls.length;
  await act(async () => {
    await workspace.saveDraft();
  });
  expect(control.request.mock.calls.length === before).toBe(true);
});
test("out-of-order history and detail responses cannot publish stale content", async () => {
  mount();
  await ready();
  const old = gate<unknown>();
  const latest = gate<unknown>();
  control.request.mockReturnValueOnce(old.promise).mockReturnValueOnce(latest.promise);
  let a!: Promise<unknown>;
  let b!: Promise<unknown>;
  act(() => {
    a = workspace.loadHistory();
    b = workspace.loadHistory();
  });
  await act(async () => {
    latest.resolve({ transactions: [detail], next_cursor: null });
    await b;
  });
  await act(async () => {
    old.reject(new Error("private-sentinel"));
    await a;
  });
  expect(workspace.state.history.tag === "ready").toBe(true);
  const first = gate<unknown>();
  const second = gate<unknown>();
  control.request.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
  act(() => {
    a = workspace.loadDetail(id);
    b = workspace.loadDetail(other);
  });
  await act(async () => {
    second.resolve({ ...detail, id: other });
    await b;
  });
  await act(async () => {
    first.resolve(detail);
    await a;
  });
  expect(workspace.state.detail.tag === "ready" && workspace.state.detail.data.id === other).toBe(
    true,
  );
});
test("uncertain mutation retains exact draft and submitted values with no automatic replay", async () => {
  mount();
  await ready();
  fill();
  const draft = workspace.state.draft;
  control.request.mockRejectedValueOnce(new ApiFailure("cancelled"));
  await act(async () => {
    await workspace.saveDraft();
  });
  expect(
    workspace.state.save.tag === "uncertain" &&
      workspace.state.draft === draft &&
      workspace.state.save.submitted === draft,
  ).toBe(true);
  const calls = control.request.mock.calls.length;
  await act(async () => {
    await workspace.saveDraft();
  });
  expect(control.request.mock.calls.length === calls).toBe(true);
  await act(async () => {
    await workspace.loadHistory();
    await workspace.loadDetail(id);
  });
  expect(workspace.state.draft === draft && workspace.state.save.tag === "uncertain").toBe(true);
});
test("synchronous submission latch and navigation ownership suppress late redirect", async () => {
  mount();
  await ready();
  fill();
  const pending = gate<unknown>();
  control.request.mockReturnValueOnce(pending.promise);
  const before = control.request.mock.calls.length;
  let first!: Promise<unknown>;
  let second!: Promise<unknown>;
  act(() => {
    workspace.setNavigation("/transactions/new");
    first = workspace.saveDraft();
    second = workspace.saveDraft();
  });
  expect(
    control.request.mock.calls.length === before + 1 && workspace.state.save.tag === "submitting",
  ).toBe(true);
  act(() => {
    workspace.setNavigation("/transactions");
  });
  let result: unknown;
  await act(async () => {
    pending.resolve(detail);
    result = await first;
    await second;
  });
  expect(
    workspace.state.draft === null &&
      result !== null &&
      (result as { navigate: boolean }).navigate === false &&
      workspace.state.detail.tag === "idle",
  ).toBe(true);
});
test("discard and account switch invalidate pending success/error ownership", async () => {
  mount();
  await ready();
  fill();
  const pending = gate<unknown>();
  control.request.mockReturnValueOnce(pending.promise);
  let save!: Promise<unknown>;
  act(() => {
    save = workspace.saveDraft();
    workspace.discardDraft();
    workspace.beginCreate();
  });
  const replacement = workspace.state.draft;
  await act(async () => {
    pending.resolve(detail);
    await save;
  });
  expect(workspace.state.draft === replacement && workspace.state.save.tag === "editing").toBe(
    true,
  );
  fill();
  const another = gate<unknown>();
  control.request.mockReturnValueOnce(another.promise);
  act(() => {
    save = workspace.saveDraft();
  });
  emit({ tag: "authenticated", pending: false, me: { ...me, user: { ...me.user, id: other } } });
  await act(async () => {
    another.reject(new ApiFailure("http", 422, "validation_error"));
    await save;
  });
  expect(workspace.state.draft === null && workspace.state.save.tag === "editing").toBe(true);
});
test("resource unauthenticated locks private UI without rebootstrap authority", async () => {
  mount();
  await ready();
  fill();
  control.request.mockRejectedValueOnce(new ApiFailure("http", 401, "invalid_token"));
  await act(async () => {
    await workspace.loadHistory();
  });
  expect(workspace.state.tag === "locked" && workspace.state.draft === null).toBe(true);
  emit({ tag: "authenticated", pending: false, me });
  expect(workspace.state.tag === "locked").toBe(true);
});
test("root cleanup and Strict Mode remove observers and suppress pending publication", async () => {
  const root = mount(true);
  await ready();
  fill();
  const pending = gate<unknown>();
  control.request.mockReturnValueOnce(pending.promise);
  let save!: Promise<unknown>;
  act(() => {
    save = workspace.saveDraft();
  });
  root.unmount();
  expect(control.observers.size === 0).toBe(true);
  await act(async () => {
    pending.resolve(detail);
    await save;
  });
});

test("another user with multiple shared memberships must select again", async () => {
  mount();
  await ready();
  fill();
  emit({
    tag: "authenticated",
    pending: false,
    me: { ...me, user: { ...me.user, id: other }, ledgers: [ledger, { ...ledger, id: other }] },
  });
  expect(workspace.state.ledger === null && workspace.state.draft === null).toBe(true);
});
test("leaving a detail read suppresses its result and an edit read cannot replace newer draft", async () => {
  mount();
  await ready();
  const pending = gate<unknown>();
  control.request.mockReturnValueOnce(pending.promise);
  let read!: Promise<unknown>;
  act(() => {
    workspace.setNavigation(`/transactions/${id}`);
    read = workspace.loadDetail(id);
    workspace.setNavigation("/transactions");
  });
  await act(async () => {
    pending.resolve(detail);
    await read;
  });
  expect(workspace.state.detail.tag === "idle").toBe(true);
  const another = gate<unknown>();
  control.request.mockReturnValueOnce(another.promise);
  act(() => {
    read = workspace.beginEdit(id);
    workspace.beginCreate();
  });
  const draft = workspace.state.draft;
  await act(async () => {
    another.resolve(detail);
    await read;
  });
  expect(workspace.state.draft === draft && workspace.state.draft?.baseline === null).toBe(true);
});
test("newest lookup owns recovery and failure cannot erase draft text", async () => {
  mount();
  await ready();
  fill();
  const draft = workspace.state.draft;
  const stale = gate<unknown>();
  const latest = gate<unknown>();
  control.request.mockReturnValueOnce(stale.promise).mockReturnValueOnce(latest.promise);
  let first!: Promise<unknown>;
  let second!: Promise<unknown>;
  act(() => {
    first = workspace.refreshCategories();
    second = workspace.refreshCategories();
  });
  await act(async () => {
    latest.resolve({ categories: [category] });
    await second;
    stale.reject(new Error("private-sentinel"));
    await first;
  });
  expect(workspace.state.refs.categories.tag === "ready" && workspace.state.draft === draft).toBe(
    true,
  );
});
test("fresh balanced active one-row edit starts in Single; inactive history stays Split", async () => {
  mount();
  await ready();
  await act(async () => {
    await workspace.beginEdit(id);
  });
  expect(workspace.state.draft?.mode === "single").toBe(true);
  act(() => workspace.discardDraft());
  control.request.mockResolvedValueOnce({ categories: [{ ...category, is_active: false }] });
  await act(async () => {
    await workspace.refreshCategories();
    await workspace.beginEdit(id);
  });
  expect(workspace.state.draft?.mode === "split").toBe(true);
});
test("history retains only page-start cursors and a successful save resets newest without injecting a row", async () => {
  mount();
  await ready();
  fill();
  control.request
    .mockResolvedValueOnce({ transactions: [detail], next_cursor: "page_two" })
    .mockResolvedValueOnce({ transactions: [detail], next_cursor: "page_three" });
  await act(async () => {
    await workspace.loadHistory();
    await workspace.nextHistory();
  });
  expect(
    workspace.state.historyPage === 1 &&
      control.request.mock.calls.at(-1)![0].path.endsWith("cursor=page_two"),
  ).toBe(true);
  await act(async () => {
    await workspace.saveDraft();
  });
  expect(workspace.state.historyPage === 0 && workspace.state.history.tag === "idle").toBe(true);
});
test.each([false, true])(
  "late void success/error cannot replace a different route or draft (case %#)",
  async (failed) => {
    mount();
    await ready();
    fill();
    const draft = workspace.state.draft;
    act(() => workspace.setNavigation(`/transactions/${id}`));
    await act(async () => {
      await workspace.loadDetail(id);
    });
    const pending = gate<unknown>();
    control.request.mockReturnValueOnce(pending.promise);
    let attempt!: Promise<void>;
    const before = control.request.mock.calls.length;
    act(() => {
      attempt = workspace.voidDetail(id);
      void workspace.voidDetail(id);
    });
    expect(control.request.mock.calls.length === before + 1).toBe(true);
    act(() => workspace.setNavigation(`/transactions/${other}`));
    await act(async () => {
      await workspace.loadDetail(other);
    });
    await act(async () => {
      if (failed) pending.reject(new ApiFailure("unavailable"));
      else pending.resolve({ ...detail, status: "voided" });
      await attempt;
    });
    expect(
      workspace.state.draft === draft &&
        workspace.state.detail.tag === "ready" &&
        workspace.state.voidAttempt.tag === "uncertain",
    ).toBe(true);
  },
);

test.each([false, true])(
  "closing a panel suppresses its pending void outcome without blocking another transaction (%s)",
  async (failed) => {
    mount();
    await ready();
    await act(async () => {
      await workspace.loadDetail(id);
    });
    const pending = gate<unknown>();
    control.request.mockReturnValueOnce(pending.promise);
    let attempt!: Promise<void>;
    act(() => {
      attempt = workspace.voidDetail(id);
      workspace.closeDetail();
    });
    control.request.mockResolvedValueOnce({ ...detail, id: other });
    await act(async () => {
      await workspace.loadDetail(other);
    });
    await act(async () => {
      if (failed) pending.reject(new ApiFailure("http", 401, "invalid_token"));
      else pending.resolve({ ...detail, status: "voided" });
      await attempt;
    });
    expect(workspace.state.tag).toBe("ready");
    expect(workspace.state.detail).toMatchObject({
      tag: "ready",
      data: { id: other, status: "confirmed" },
    });
    expect(workspace.state.voidAttempt).toMatchObject({ tag: "uncertain", transactionId: id });
    control.request.mockResolvedValueOnce({ ...detail, id: other, status: "voided" });
    await act(async () => {
      await workspace.voidDetail(other);
    });
    expect(workspace.state.detail).toMatchObject({
      tag: "ready",
      data: { id: other, status: "voided" },
    });
  },
);

test("closed panel ignores late detail denial while keeping the history and draft", async () => {
  mount();
  await ready();
  fill();
  const draft = workspace.state.draft;
  const pending = gate<unknown>();
  control.request.mockReturnValueOnce(pending.promise);
  let read!: Promise<void>;
  act(() => {
    read = workspace.loadDetail(id);
    workspace.closeDetail();
  });
  await act(async () => {
    pending.reject(new ApiFailure("http", 401, "invalid_token"));
    await read;
  });
  expect(workspace.state.tag).toBe("ready");
  expect(workspace.state.detail.tag).toBe("idle");
  expect(workspace.state.draft).toBe(draft);
});

test("appending history deduplicates page overlap and cannot publish across a newer filter or scope", async () => {
  mount();
  await ready();
  control.request
    .mockResolvedValueOnce({ transactions: [detail], next_cursor: "second" })
    .mockResolvedValueOnce({
      transactions: [
        { ...detail, merchant_display_name: "Updated" },
        { ...detail, id: other },
      ],
      next_cursor: "third",
    });
  await act(async () => {
    await workspace.loadHistory();
    await workspace.loadMoreHistory();
  });
  expect(workspace.state.history).toMatchObject({
    tag: "ready",
    data: { transactions: [{ id, merchant_display_name: "Updated" }, { id: other }] },
  });
  const pending = gate<unknown>();
  control.request.mockReturnValueOnce(pending.promise);
  let read: Promise<void> | undefined;
  act(() => {
    read = workspace.loadMoreHistory();
    workspace.updateHistoryFilterDraft({
      date_from: "",
      date_to: "",
      direction: "inflow",
      category_id: "",
    });
  });
  await act(async () => {
    await workspace.applyHistoryFilters();
  });
  await act(async () => {
    pending.resolve({ transactions: [detail], next_cursor: null });
    await read;
  });
  expect(workspace.state.history).toMatchObject({ tag: "ready", data: { transactions: [] } });
  expect(workspace.state.historyPage).toBe(0);
  control.request.mockResolvedValueOnce({ transactions: [detail], next_cursor: "second" });
  await act(async () => {
    await workspace.loadHistory();
  });
  const foreign = gate<unknown>();
  control.request.mockReturnValueOnce(foreign.promise);
  act(() => {
    read = workspace.loadMoreHistory();
  });
  emit({ tag: "unauthenticated", pending: false });
  await act(async () => {
    foreign.reject(new ApiFailure("http", 403, "insufficient_ledger_role"));
    await read;
  });
  expect(workspace.state.history.tag).toBe("idle");
  expect(workspace.state.ledger).toBeNull();
});

test("an uncertain create never inserts a draft into History; only a confirmed GET row can appear", async () => {
  mount();
  await ready();
  fill();
  control.request.mockResolvedValueOnce({
    transactions: [{ ...detail, id: other }],
    next_cursor: "second",
  });
  await act(async () => {
    await workspace.loadHistory();
  });
  const history = workspace.state.history;
  const draft = workspace.state.draft;
  control.request.mockRejectedValueOnce(new ApiFailure("unavailable"));
  await act(async () => {
    await workspace.saveDraft();
  });
  expect(workspace.state.history).toBe(history);
  expect(workspace.state.detail.tag).toBe("idle");
  expect(workspace.state.save).toMatchObject({ tag: "uncertain", submitted: draft });
  expect(workspace.state.draft).toBe(draft);
  control.request.mockResolvedValueOnce({ transactions: [detail], next_cursor: null });
  await act(async () => {
    await workspace.loadMoreHistory();
  });
  expect(workspace.state.history).toMatchObject({
    tag: "ready",
    data: { transactions: [{ id: other }, { id, status: "confirmed", amount: "1.0000" }] },
  });
  expect(workspace.state.save).toMatchObject({ tag: "uncertain", submitted: draft });
  expect(workspace.state.draft).toBe(draft);
});

test.each(["signout", "close", "verification"])(
  "pending item edits cannot restore private detail after %s",
  async (change) => {
    mount();
    await ready();
    await act(async () => {
      await workspace.loadDetail(id);
    });
    const waiting = gate<unknown>();
    control.request.mockImplementationOnce(() => waiting.promise);
    let saving!: Promise<void>;
    act(() => {
      saving = workspace.updateItem(id, id, null);
    });
    const signal = control.request.mock.lastCall![0].signal as AbortSignal;
    expect(workspace.state.detail).toMatchObject({
      tag: "ready",
      data: { items: [{ category_id: null, user_confirmed: true }] },
    });
    if (change === "close") act(() => workspace.closeDetail());
    else
      emit(
        change === "verification"
          ? { tag: "bootstrapping", pending: false }
          : { tag: "unauthenticated", pending: false },
      );
    expect(signal.aborted).toBe(true);
    await act(async () => {
      waiting.resolve({
        ...detail,
        items: [{ ...detail.items[0], category_id: null, user_confirmed: true }],
      });
      await saving;
    });
    expect(workspace.state.detail.tag).toBe("idle");
    expect(workspace.state.itemAttempt.tag).toBe("idle");
  },
);

test("pending item edit serializes writes and cannot seed a transaction edit with optimistic data", async () => {
  mount();
  await ready();
  await act(async () => {
    await workspace.loadDetail(id);
  });
  const waiting = gate<unknown>();
  control.request.mockImplementationOnce(() => waiting.promise);
  let saving!: Promise<void>;
  act(() => {
    saving = workspace.updateItem(id, id, null);
  });
  await act(async () => {
    await workspace.updateItem(id, id, id);
    expect(await workspace.beginEdit(id)).toBe(false);
    await workspace.voidDetail(id);
  });
  expect(control.request.mock.calls.filter(([options]) => options.method === "PATCH")).toHaveLength(
    1,
  );
  expect(control.request.mock.calls.filter(([options]) => options.method === "POST")).toHaveLength(
    0,
  );
  await act(async () => {
    waiting.resolve({
      ...detail,
      items: [{ ...detail.items[0], category_id: null, user_confirmed: true }],
    });
    await saving;
  });
  expect(workspace.state.itemAttempt.tag).toBe("succeeded");
});

test.each([false, true])(
  "route navigation releases a pending item edit and ignores its late outcome (failed=%s)",
  async (failed) => {
    mount();
    await ready();
    act(() => workspace.setNavigation(`/transactions/${id}`));
    await act(async () => {
      await workspace.loadDetail(id);
    });
    const waiting = gate<unknown>();
    control.request.mockReturnValueOnce(waiting.promise);
    let saving!: Promise<void>;
    act(() => {
      saving = workspace.updateItem(id, id, null);
    });
    const signal = control.request.mock.lastCall![0].signal as AbortSignal;
    act(() => workspace.setNavigation(`/transactions/${id}`));
    expect(signal.aborted).toBe(false);
    act(() => workspace.setNavigation(`/transactions/${other}`));
    expect(signal.aborted).toBe(true);
    expect(workspace.state.itemAttempt.tag).toBe("idle");
    const next = { ...detail, id: other };
    control.request.mockResolvedValueOnce(next).mockResolvedValueOnce(next);
    await act(async () => {
      await workspace.loadDetail(other);
      expect(await workspace.beginEdit(other)).toBe(true);
    });
    const draft = workspace.state.draft;
    await act(async () => {
      if (failed) waiting.reject(new ApiFailure("unavailable"));
      else
        waiting.resolve({
          ...detail,
          items: [{ ...detail.items[0], category_id: null, user_confirmed: true }],
        });
      await saving;
    });
    expect(workspace.state.detail).toEqual({ tag: "ready", data: next });
    expect(workspace.state.draft).toBe(draft);
    expect(workspace.state.itemAttempt.tag).toBe("idle");
  },
);

test("removing an item drops it at once and keeps the saved result", async () => {
  mount();
  await ready();
  await act(async () => {
    await workspace.loadDetail(id);
  });
  const waiting = gate<unknown>();
  control.request.mockImplementationOnce(() => waiting.promise);
  let removing!: Promise<void>;
  act(() => {
    removing = workspace.removeItem(id, id);
  });
  expect(control.request.mock.lastCall![0]).toMatchObject({
    method: "DELETE",
    path: expect.stringMatching(new RegExp(`/transactions/${id}/items/${id}$`)),
  });
  expect(workspace.state.detail).toMatchObject({ tag: "ready", data: { items: [] } });
  expect(workspace.state.itemAttempt).toEqual({ tag: "submitting", action: "remove" });
  const saved = { ...detail, items: [] };
  await act(async () => {
    waiting.resolve(saved);
    await removing;
  });
  expect(workspace.state.detail).toEqual({ tag: "ready", data: saved });
  expect(workspace.state.itemAttempt).toEqual({ tag: "succeeded", action: "remove" });
});

test.each([
  [new ApiFailure("http", 422, "validation_error"), "rejected", "Couldn’t remove the item."],
  [new ApiFailure("unavailable"), "uncertain", "We couldn’t confirm the item was removed."],
  // A reply that still lists the item didn't remove it.
  [null, "uncertain", "We couldn’t confirm the item was removed."],
] as const)("a removal that fails puts the item back (%#)", async (failure, tag, message) => {
  mount();
  await ready();
  await act(async () => {
    await workspace.loadDetail(id);
  });
  if (failure) control.request.mockRejectedValueOnce(failure);
  else control.request.mockResolvedValueOnce(detail);
  await act(async () => {
    await workspace.removeItem(id, id);
  });
  expect(workspace.state.detail).toEqual({ tag: "ready", data: detail });
  expect(workspace.state.itemAttempt).toMatchObject({ tag, action: "remove" });
  expect(workspace.state.itemAttempt.error).toContain(message);
});
