import { act, cleanup, render } from "@testing-library/react";
import { createElement, useLayoutEffect } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { HistoryFilterDraft } from "../../features/transactions/history-filters";
import {
  TransactionWorkspaceProvider,
  useTransactionWorkspace,
} from "../../features/transactions/workspace";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import type { AuthState } from "../../lib/auth/session";

const control = vi.hoisted(() => ({
  state: { tag: "initializing", pending: false } as AuthState,
  request: vi.fn(),
}));
vi.mock("../../app/auth-provider", () => ({
  useAuth: () => ({
    getSnapshot: () => control.state,
    observeState: (observer: (state: AuthState) => void) => {
      observer(control.state);
      return () => {};
    },
    request: control.request,
    signOut: async () => {},
  }),
}));

const id = "00000000-0000-4000-8000-000000000001";
const categoryId = "abcdef01-2345-4678-9abc-def012345678";
const time = "2026-10-08T00:00:00.123456Z";
const blank: HistoryFilterDraft = { date_from: "", date_to: "", direction: "", category_id: "" };
const applied = {
  date_from: "2024-02-29",
  date_to: "2026-10-15",
  direction: "outflow",
  category_id: categoryId,
} as const;
const summary = {
  id,
  direction: "outflow",
  transaction_kind: "purchase",
  amount: "19.0001",
  currency: "USD",
  occurred_on: "2026-10-08",
  occurred_at: null,
  merchant_display_name: "Synthetic history",
  source_name: null,
  payment_method_id: null,
  status: "confirmed",
  created_at: time,
  updated_at: time,
};
const page = (name: string, cursor: string | null = null) => ({
  transactions: [{ ...summary, merchant_display_name: name }],
  next_cursor: cursor,
});

let workspace!: ReturnType<typeof useTransactionWorkspace>;
function Probe() {
  const current = useTransactionWorkspace();
  useLayoutEffect(() => {
    workspace = current;
  });
  return null;
}
async function mount() {
  render(createElement(TransactionWorkspaceProvider, null, createElement(Probe)));
  await act(async () => {});
}
function editFilters(change: Partial<HistoryFilterDraft>) {
  act(() => {
    workspace.updateHistoryFilterDraft({ ...workspace.state.historyFilterDraft, ...change });
  });
}
function historyRequests(): ApiRequest<unknown>[] {
  return control.request.mock.calls
    .map(([options]) => options as ApiRequest<unknown>)
    .filter((options) => options.path.includes("/transactions?"));
}
function lastQuery() {
  return Object.fromEntries(
    new URL(historyRequests().at(-1)!.path, "https://synthetic.invalid").searchParams,
  );
}
function gate<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}
beforeEach(() => {
  control.state = {
    tag: "authenticated",
    pending: false,
    me: {
      user: { id, email: null, display_name: null },
      ledgers: [{ id, name: "Ledger", role: "owner", base_currency: "USD", timezone: "UTC" }],
    },
  };
  control.request.mockReset();
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("categories?")
      ? { categories: [] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
        : page("First", "first_next"),
  );
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

test("editing filters makes no request; Apply takes one snapshot and starts at the first page", async () => {
  await mount();
  await act(async () => {
    await workspace.loadHistory();
    await workspace.nextHistory();
  });
  const before = historyRequests().length;
  editFilters({ ...applied, category_id: categoryId.toUpperCase() });
  expect(historyRequests()).toHaveLength(before);
  expect(workspace.state.historyFilters).toEqual({});
  const pending = gate<unknown>();
  control.request.mockReturnValueOnce(pending.promise);
  let read!: Promise<boolean>;
  act(() => {
    read = workspace.applyHistoryFilters();
  });
  expect(historyRequests()).toHaveLength(before + 1);
  expect(lastQuery()).toEqual({ status: "confirmed", limit: "50", ...applied });
  expect(workspace.state.historyFilters).toEqual(applied);
  expect(workspace.state.historyPage).toBe(0);
  expect(workspace.state.historyFilterErrors).toEqual({});
  editFilters({ direction: "inflow" });
  let accepted = false;
  await act(async () => {
    pending.resolve(page("Applied"));
    accepted = await read;
  });
  expect(accepted).toBe(true);
  expect(workspace.state.historyFilters).toEqual(applied);
});

test("an invalid draft preserves the applied query, current results and page without a request", async () => {
  await mount();
  editFilters(applied);
  await act(async () => {
    await workspace.applyHistoryFilters();
    await workspace.nextHistory();
  });
  const before = historyRequests().length;
  const history = workspace.state.history;
  const filters = workspace.state.historyFilters;
  editFilters({ date_from: "2026-10-16", date_to: "2026-10-15" });
  let accepted = true;
  await act(async () => {
    accepted = await workspace.applyHistoryFilters();
  });
  expect(accepted).toBe(false);
  expect(historyRequests()).toHaveLength(before);
  expect(workspace.state.historyFilters).toBe(filters);
  expect(workspace.state.history).toBe(history);
  expect(workspace.state.historyPage).toBe(1);
  expect(Object.values(workspace.state.historyFilterErrors).some(Boolean)).toBe(true);
});

test("Next and Previous use the applied snapshot while Refresh preserves unapplied edits", async () => {
  await mount();
  editFilters(applied);
  await act(async () => {
    await workspace.applyHistoryFilters();
  });
  const filters = workspace.state.historyFilters;
  editFilters({ date_from: "2026-01-01", date_to: "", direction: "inflow", category_id: "" });
  const draft = { ...workspace.state.historyFilterDraft };
  await act(async () => {
    await workspace.nextHistory();
  });
  expect(lastQuery()).toEqual({
    status: "confirmed",
    limit: "50",
    ...applied,
    cursor: "first_next",
  });
  expect(workspace.state.historyPage).toBe(1);
  await act(async () => {
    await workspace.previousHistory();
  });
  expect(lastQuery()).toEqual({ status: "confirmed", limit: "50", ...applied });
  await act(async () => {
    await workspace.nextHistory();
    await workspace.loadHistory();
  });
  expect(lastQuery()).toEqual({ status: "confirmed", limit: "50", ...applied });
  expect(workspace.state.historyPage).toBe(0);
  expect(workspace.state.historyFilters).toBe(filters);
  expect(workspace.state.historyFilterDraft).toEqual(draft);
});

test("Clear resets draft, errors, applied filters and cursor history", async () => {
  await mount();
  editFilters(applied);
  await act(async () => {
    await workspace.applyHistoryFilters();
    await workspace.nextHistory();
  });
  editFilters({ date_to: "2023-02-29" });
  await act(async () => {
    await workspace.applyHistoryFilters();
  });
  await act(async () => {
    await workspace.clearHistoryFilters();
  });
  expect(lastQuery()).toEqual({ status: "confirmed", limit: "50" });
  expect(workspace.state.historyFilterDraft).toEqual(blank);
  expect(workspace.state.historyFilters).toEqual({});
  expect(workspace.state.historyFilterErrors).toEqual({});
  expect(workspace.state.historyPage).toBe(0);
  const before = historyRequests().length;
  await act(async () => {
    await workspace.previousHistory();
  });
  expect(historyRequests()).toHaveLength(before);
});

test.each(["Apply", "Clear"] as const)(
  "%s honors history 503 cooldown before resetting filters or pagination",
  async (action) => {
    await mount();
    editFilters(applied);
    await act(async () => {
      await workspace.applyHistoryFilters();
    });
    control.request.mockResolvedValueOnce(page("Second", "second_next"));
    await act(async () => {
      await workspace.nextHistory();
    });
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-10-16T12:00:00Z"));
    control.request.mockRejectedValueOnce(
      new ApiFailure("http", 503, "transaction_unavailable", 5),
    );
    await act(async () => {
      await workspace.nextHistory();
    });
    const failed = workspace.state.history;
    expect(failed.tag).toBe("failed");
    if (failed.tag !== "failed") throw new Error("Expected a history read failure");
    expect(failed.retryAt).toBe(Date.now() + 5000);
    const filters = workspace.state.historyFilters;
    const before = historyRequests().length;
    const retry = () =>
      action === "Apply" ? workspace.applyHistoryFilters() : workspace.clearHistoryFilters();
    await act(async () => {
      await retry();
    });
    expect(historyRequests()).toHaveLength(before);
    expect(workspace.state.history).toBe(failed);
    expect(workspace.state.historyFilters).toBe(filters);
    expect(workspace.state.historyPage).toBe(1);
    expect(lastQuery()).toEqual({
      status: "confirmed",
      limit: "50",
      ...applied,
      cursor: "second_next",
    });

    editFilters({ date_from: "2025-01-01" });
    expect(workspace.state.historyFilterDraft.date_from).toBe("2025-01-01");
    expect(historyRequests()).toHaveLength(before);
    vi.setSystemTime(failed.retryAt - 1);
    await act(async () => {
      await retry();
    });
    expect(historyRequests()).toHaveLength(before);
    expect(workspace.state.history).toBe(failed);
    expect(workspace.state.historyFilters).toBe(filters);
    expect(workspace.state.historyPage).toBe(1);

    vi.setSystemTime(failed.retryAt);
    expect(historyRequests()).toHaveLength(before);
    const pending = gate<unknown>();
    control.request.mockReturnValueOnce(pending.promise);
    let read!: Promise<boolean | void>;
    act(() => {
      read = retry();
    });
    const expected = action === "Apply" ? { ...applied, date_from: "2025-01-01" } : {};
    expect(historyRequests()).toHaveLength(before + 1);
    expect(lastQuery()).toEqual({ status: "confirmed", limit: "50", ...expected });
    expect(workspace.state.historyFilters).toEqual(expected);
    expect(workspace.state.historyPage).toBe(0);
    await act(async () => {
      pending.resolve(page("Recovered"));
      await read;
    });
    expect(workspace.state.history).toEqual({ tag: "ready", data: page("Recovered") });
    expect(workspace.state.historyPage).toBe(0);
    expect(workspace.state.historyFilterDraft).toEqual(
      action === "Apply" ? { ...applied, date_from: "2025-01-01" } : blank,
    );
    expect(historyRequests()).toHaveLength(before + 1);
  },
);

test.each(["success", "error"] as const)(
  "an older filtered page %s cannot overwrite a newer query or its cursors",
  async (outcome) => {
    await mount();
    editFilters(applied);
    await act(async () => {
      await workspace.applyHistoryFilters();
    });
    const old = gate<unknown>();
    const latest = gate<unknown>();
    control.request.mockReturnValueOnce(old.promise).mockReturnValueOnce(latest.promise);
    let oldRead!: ReturnType<typeof workspace.nextHistory>;
    let newRead!: Promise<boolean>;
    act(() => {
      oldRead = workspace.nextHistory();
    });
    editFilters({ direction: "inflow" });
    act(() => {
      newRead = workspace.applyHistoryFilters();
    });
    await act(async () => {
      latest.resolve(page("New query", "new_next"));
      await newRead;
    });
    await act(async () => {
      if (outcome === "success") old.resolve(page("Stale page", "stale_next"));
      else old.reject(new Error("synthetic stale failure"));
      await oldRead;
    });
    expect(workspace.state.history).toEqual({ tag: "ready", data: page("New query", "new_next") });
    expect(workspace.state.historyPage).toBe(0);
    expect(workspace.state.historyFilters).toEqual({ ...applied, direction: "inflow" });
    const before = historyRequests().length;
    await act(async () => {
      await workspace.previousHistory();
    });
    expect(historyRequests()).toHaveLength(before);
    await act(async () => {
      await workspace.nextHistory();
    });
    expect(lastQuery()).toEqual({
      status: "confirmed",
      limit: "50",
      ...applied,
      direction: "inflow",
      cursor: "new_next",
    });
  },
);

test("filtering and clearing preserve an unsaved financial draft", async () => {
  await mount();
  act(() => {
    workspace.beginCreate();
  });
  const initial = workspace.state.draft!;
  act(() => {
    workspace.updateDraft({
      ...initial,
      fields: { ...initial.fields, amount: "19.0001", notes: "Synthetic unsaved note" },
      rows: [{ key: "synthetic-row", category_id: categoryId, amount: "19.0001" }],
    });
  });
  const draft = workspace.state.draft;
  const save = workspace.state.save;
  editFilters(applied);
  await act(async () => {
    await workspace.applyHistoryFilters();
    await workspace.nextHistory();
    await workspace.clearHistoryFilters();
  });
  expect(workspace.state.draft).toBe(draft);
  expect(workspace.state.save).toBe(save);
});
