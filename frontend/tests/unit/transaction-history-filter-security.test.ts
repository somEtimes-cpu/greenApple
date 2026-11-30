import { act, cleanup, render } from "@testing-library/react";
import { createElement, useLayoutEffect } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { listTransactions } from "../../features/transactions/api";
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
  name: "Private initial category",
  direction_scope: "both",
  is_system: false,
  is_active: true,
  sort_order: 0,
  created_at: time,
  updated_at: time,
};
const otherUserCategory = { ...category, id: other, name: "Private other-user category" };
const otherLedgerCategory = { ...category, id: other, name: "Private other-ledger category" };
const restoredCategory = { ...category, id: other, name: "Private restored category" };
const summary = {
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
  created_at: time,
  updated_at: time,
};
const detail = {
  ...summary,
  notes: "Private financial draft",
  allocations: [{ category_id: id, amount: "1.0000" }],
};
const blank = { date_from: "", date_to: "", direction: "" as const, category_id: "" };
const selected = {
  date_from: "2026-10-01",
  date_to: "2026-10-08",
  direction: "outflow" as const,
  category_id: id,
};
let workspace!: ReturnType<typeof useTransactionWorkspace>;

function Probe() {
  const current = useTransactionWorkspace();
  useLayoutEffect(() => {
    workspace = current;
  });
  return null;
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}
function emit(state: AuthState) {
  act(() => {
    control.state = state;
    for (const observer of control.observers) observer(state);
  });
}
async function ready(profile = me) {
  emit({ tag: "authenticated", pending: false, me: profile });
  await act(async () => {});
}
async function mount() {
  render(createElement(TransactionWorkspaceProvider, null, createElement(Probe)));
  await ready();
}
async function applySelected() {
  act(() => workspace.updateHistoryFilterDraft({ ...selected }));
  await act(async () => {
    expect(await workspace.applyHistoryFilters()).toBe(true);
  });
}
function expectCleared(labels: Record<string, string> = {}, state = workspace.state) {
  expect(state.historyFilterDraft).toEqual(blank);
  expect(state.historyFilters).toEqual({});
  expect(state.historyFilterErrors).toEqual({});
  expect(state.historyPage).toBe(0);
  expect(state.historyCategoryLabels).toEqual(labels);
}
function lastQuery() {
  const options = control.request.mock.calls.at(-1)![0] as ApiRequest<unknown>;
  return new URL(options.path, "https://greenapple.invalid");
}
function fillFinancialDraft() {
  act(() => {
    workspace.beginCreate();
  });
  const draft = workspace.state.draft!;
  act(() =>
    workspace.updateDraft({
      ...draft,
      fields: { ...draft.fields, amount: "1", notes: "Private financial draft" },
      rows: [{ key: "row", category_id: id, amount: "1" }],
    }),
  );
}
function writes() {
  return control.request.mock.calls.filter(([options]) => options.method !== "GET");
}

beforeEach(() => {
  control.state = { tag: "initializing", pending: false };
  control.observers.clear();
  control.request.mockReset();
  control.signOut.mockReset();
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    const scopedCategory = options.path.startsWith(`/api/v1/ledgers/${other}/`)
      ? otherLedgerCategory
      : control.state.tag === "authenticated" && control.state.me.user.id === other
        ? otherUserCategory
        : category;
    const payload = options.path.includes("categories?")
      ? { categories: [scopedCategory] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
        : options.path.includes("transactions?")
          ? { transactions: [summary], next_cursor: "private_cursor" }
          : detail;
    const parsed = options.schema.safeParse(payload);
    if (!parsed.success) throw new ApiFailure("contract");
    return parsed.data;
  });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

test.each(["unauthenticated", "authenticating", "auth_error", "provisioning_conflict"] as const)(
  "terminal auth transition purges filters and cursor state before restoration (case %#)",
  async (tag) => {
    await mount();
    await applySelected();
    await act(async () => {
      await workspace.nextHistory();
    });
    expect(workspace.state.historyPage).toBe(1);
    act(() =>
      workspace.updateHistoryFilterDraft({ ...selected, date_from: "hostile-private-date" }),
    );
    await act(async () => {
      expect(await workspace.applyHistoryFilters()).toBe(false);
    });
    expect(Object.keys(workspace.state.historyFilterErrors).length).toBeGreaterThan(0);
    emit(
      tag === "auth_error" ? { tag, reason: "contract", pending: false } : { tag, pending: false },
    );
    expectCleared();
    await ready();
    expectCleared({ [id]: category.name });
    await act(async () => {
      await workspace.loadHistory();
    });
    expect(Object.fromEntries(lastQuery().searchParams)).toEqual({
      status: "confirmed",
      limit: "50",
    });
  },
);

test.each([
  { scope: "user", failed: false },
  { scope: "user", failed: true },
  { scope: "membership", failed: false },
  { scope: "membership", failed: true },
  { scope: "selection", failed: false },
  { scope: "selection", failed: true },
])(
  "scope change rejects late filtered success and authorization failure (case %#)",
  async ({ scope, failed }) => {
    await mount();
    await applySelected();
    expect(workspace.state.historyCategoryLabels).toEqual({ [id]: category.name });
    await act(async () => {
      await workspace.nextHistory();
    });
    const old = deferred<unknown>();
    control.request.mockReturnValueOnce(old.promise);
    let pending!: Promise<unknown>;
    act(() => {
      pending = workspace.loadHistory();
    });
    const request = control.request.mock.calls.at(-1)![0] as ApiRequest<unknown>;
    const oldCategories = deferred<unknown>();
    control.request.mockReturnValueOnce(oldCategories.promise);
    let categoriesPending!: Promise<void>;
    act(() => {
      categoriesPending = workspace.refreshCategories();
    });
    const categoryRequest = control.request.mock.calls.at(-1)![0] as ApiRequest<unknown>;
    const nextMe =
      scope === "user"
        ? { ...me, user: { ...me.user, id: other } }
        : { ...me, ledgers: [{ ...ledger, id: other }] };
    if (scope === "selection") {
      emit({
        tag: "authenticated",
        pending: false,
        me: { ...me, ledgers: [ledger, { ...ledger, id: other }] },
      });
      act(() => {
        expect(workspace.selectLedger(other)).toBe(true);
      });
      await act(async () => {});
    } else await ready(nextMe);
    const labels = {
      [other]: scope === "user" ? otherUserCategory.name : otherLedgerCategory.name,
    };
    expectCleared(labels);
    expect(request.signal?.aborted).toBe(true);
    expect(categoryRequest.signal?.aborted).toBe(true);
    await act(async () => {
      await workspace.loadHistory();
    });
    const current = workspace.state.history;
    await act(async () => {
      if (failed) {
        old.reject(new ApiFailure("http", 401, "invalid_token"));
        oldCategories.reject(new ApiFailure("http", 401, "invalid_token"));
      } else {
        old.resolve({
          transactions: [{ ...summary, merchant_display_name: "Old scope private merchant" }],
          next_cursor: "old_scope_cursor",
        });
        oldCategories.resolve({
          categories: [{ ...category, name: "Late old-scope private category" }],
        });
      }
      await pending;
      await categoriesPending;
    });
    expect(workspace.state.tag).toBe("ready");
    expect(workspace.state.history).toBe(current);
    expectCleared(labels);
    expect(lastQuery().pathname).toBe(
      `/api/v1/ledgers/${scope === "user" ? id : other}/transactions`,
    );
    expect(Object.fromEntries(lastQuery().searchParams)).toEqual({
      status: "confirmed",
      limit: "50",
    });
  },
);

test.each(["verification", "resource401"] as const)(
  "existing privacy lock clears filters and cannot restore them with a financial draft (case %#)",
  async (trigger) => {
    await mount();
    fillFinancialDraft();
    const draft = workspace.state.draft;
    expect(workspace.state.historyCategoryLabels).toEqual({ [id]: category.name });
    await applySelected();
    await act(async () => {
      await workspace.nextHistory();
    });
    const old = deferred<unknown>();
    control.request.mockReturnValueOnce(old.promise);
    let pending!: Promise<unknown>;
    act(() => {
      pending = workspace.loadHistory();
    });
    if (trigger === "verification") emit({ tag: "bootstrapping", pending: false });
    else {
      control.request.mockRejectedValueOnce(new ApiFailure("http", 401, "invalid_token"));
      await act(async () => {
        await workspace.loadDetail(id);
      });
    }
    expect(workspace.state.tag).toBe("locked");
    expectCleared();
    if (trigger === "resource401") emit({ tag: "bootstrapping", pending: false });
    control.request.mockResolvedValueOnce({ categories: [restoredCategory] });
    await ready();
    expect(workspace.state.draft).toBe(draft);
    expectCleared({ [other]: restoredCategory.name });
    await act(async () => {
      old.resolve({ transactions: [summary], next_cursor: "old_private_cursor" });
      await pending;
    });
    expect(workspace.state.history.tag).toBe("idle");
    expectCleared({ [other]: restoredCategory.name });
    await act(async () => {
      await workspace.loadHistory();
    });
    expect(Object.fromEntries(lastQuery().searchParams)).toEqual({
      status: "confirmed",
      limit: "50",
    });
  },
);

test("explicit sign-out purges private memory before and during pending provider logout", async () => {
  await mount();
  fillFinancialDraft();
  await applySelected();
  await act(async () => {
    await workspace.nextHistory();
  });
  control.request.mockRejectedValueOnce(new ApiFailure("unavailable"));
  await act(async () => {
    await workspace.saveDraft();
  });
  expect(workspace.state.save.tag).toBe("uncertain");
  expect(workspace.state.save.submitted).toBe(workspace.state.draft);
  const logout = deferred<void>();
  control.signOut.mockImplementation(() => {
    const state = workspace.getSnapshot();
    expectCleared({}, state);
    expect(state.draft).toBeNull();
    expect(state.save).toEqual({ tag: "editing" });
    return logout.promise;
  });
  let pending!: Promise<void>;
  let finished = false;
  act(() => {
    pending = workspace.signOut().then(() => {
      finished = true;
    });
  });
  expect(control.signOut).toHaveBeenCalledTimes(1);
  expect(finished).toBe(false);
  expectCleared();
  expect(workspace.state.draft).toBeNull();
  expect(workspace.state.save).toEqual({ tag: "editing" });
  expect(workspace.state.history.tag).toBe("idle");
  expect(workspace.state.ledger).toBeNull();
  const unload = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(unload);
  expect(unload.defaultPrevented).toBe(false);
  await act(async () => {
    logout.resolve();
    await pending;
  });
  expect(finished).toBe(true);
});

test.each([
  { date_from: "2026-10-01&ledger_id=" + other },
  { date_to: "2026-10-08\n&status=voided" },
  { direction: "outflow&limit=100" },
  { category_id: id + "&ledger_id=" + other },
  { category_id: "Unclassified" },
])(
  "hostile draft content is rejected before any request or applied-state change (case %#)",
  async (attack) => {
    await mount();
    await applySelected();
    const applied = workspace.state.historyFilters;
    const history = workspace.state.history;
    const before = control.request.mock.calls.length;
    act(() =>
      workspace.updateHistoryFilterDraft({ ...selected, ...attack } as Parameters<
        typeof workspace.updateHistoryFilterDraft
      >[0]),
    );
    await act(async () => {
      expect(await workspace.applyHistoryFilters()).toBe(false);
    });
    expect(control.request.mock.calls.length).toBe(before);
    expect(workspace.state.historyFilters).toBe(applied);
    expect(workspace.state.history).toBe(history);
    expect(Object.keys(workspace.state.historyFilterErrors).length).toBeGreaterThan(0);
    expect(JSON.stringify(workspace.state.historyFilterErrors)).not.toContain(
      Object.values(attack)[0],
    );
  },
);

test.each([
  { date_from: "2026-10-01&status=voided" },
  { date_to: "2026-10-08#private" },
  { direction: "inflow&limit=100" },
  { category_id: id + "\n" },
  { category_id: "unclassified" },
  { ledger_id: other },
  { status: "unsupported" },
])("API rejects hostile runtime filter objects before transport (case %#)", async (attack) => {
  const request = vi.fn();
  await expect(
    listTransactions(
      request,
      id,
      undefined,
      undefined,
      attack as unknown as Parameters<typeof listTransactions>[4],
    ),
  ).rejects.toMatchObject({ kind: "contract" });
  expect(request).not.toHaveBeenCalled();
});

test("a foreign-looking category UUID cannot replace the selected authorized ledger", async () => {
  await mount();
  act(() => workspace.updateHistoryFilterDraft({ ...blank, category_id: other }));
  await act(async () => {
    expect(await workspace.applyHistoryFilters()).toBe(true);
  });
  expect(lastQuery().pathname).toBe(`/api/v1/ledgers/${id}/transactions`);
  expect(Object.fromEntries(lastQuery().searchParams)).toEqual({
    status: "confirmed",
    limit: "50",
    category_id: other,
  });
  expect(writes()).toEqual([]);
});

test("filter reads and navigation preserve uncertain save snapshots and void outcomes without replay", async () => {
  await mount();
  fillFinancialDraft();
  control.request.mockRejectedValueOnce(new ApiFailure("unavailable"));
  await act(async () => {
    await workspace.saveDraft();
  });
  const submitted = workspace.state.save.submitted;
  const original = workspace.state.draft!;
  act(() =>
    workspace.updateDraft({
      ...original,
      fields: { ...original.fields, notes: "Edited after uncertain save" },
    }),
  );
  const edited = workspace.state.draft;
  await act(async () => {
    await workspace.loadDetail(id);
  });
  control.request.mockRejectedValueOnce(new ApiFailure("unavailable"));
  await act(async () => {
    await workspace.voidDetail(id);
  });
  const voidAttempt = workspace.state.voidAttempt;
  expect(voidAttempt.tag).toBe("uncertain");
  const before = writes().length;
  act(() => workspace.setNavigation("/transactions"));
  await applySelected();
  await act(async () => {
    await workspace.nextHistory();
    await workspace.previousHistory();
    await workspace.clearHistoryFilters();
  });
  expect(workspace.state.draft).toBe(edited);
  expect(workspace.state.save.tag).toBe("uncertain");
  expect(workspace.state.save.submitted).toBe(submitted);
  expect(workspace.state.voidAttempt).toBe(voidAttempt);
  await act(async () => {
    await workspace.saveDraft();
    await workspace.voidDetail(id);
  });
  expect(writes().length).toBe(before);
});

test("filter values, cursors and request failures stay out of browser persistence and diagnostics", async () => {
  await mount();
  const storage = vi.spyOn(Storage.prototype, "setItem");
  const push = vi.spyOn(window.history, "pushState");
  const replace = vi.spyOn(window.history, "replaceState");
  const diagnostics = [
    vi.spyOn(console, "log"),
    vi.spyOn(console, "info"),
    vi.spyOn(console, "warn"),
    vi.spyOn(console, "error"),
    vi.spyOn(console, "debug"),
  ];
  const url = window.location.href;
  await applySelected();
  await act(async () => {
    await workspace.nextHistory();
  });
  control.request.mockRejectedValueOnce(new Error("private_filter_failure_2026-10-01"));
  await act(async () => {
    await workspace.loadHistory();
  });
  expect(workspace.state.history.tag).toBe("failed");
  expect(JSON.stringify(workspace.state.history)).not.toContain("private_filter_failure");
  await act(async () => {
    await workspace.clearHistoryFilters();
  });
  expect(storage).not.toHaveBeenCalled();
  expect(push).not.toHaveBeenCalled();
  expect(replace).not.toHaveBeenCalled();
  expect(window.location.href).toBe(url);
  for (const diagnostic of diagnostics) expect(diagnostic).not.toHaveBeenCalled();
  expect(writes()).toEqual([]);
});
