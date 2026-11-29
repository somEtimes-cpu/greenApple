import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useLayoutEffect } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { listMerchants, listTransactions } from "../../features/transactions/api";
import {
  HistoryFiltersSchema,
  historyFilterParams,
  parseHistoryQuery,
  validateHistoryFilters,
  historyFilterDraft,
} from "../../features/transactions/history-filters";
import { TransactionHistory } from "../../features/transactions/history";
import {
  TransactionWorkspaceProvider,
  useTransactionWorkspace,
} from "../../features/transactions/workspace";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import type { AuthState } from "../../lib/auth/session";

const control = vi.hoisted(() => ({
  request: vi.fn(),
  state: { tag: "initializing", pending: false } as AuthState,
  observers: new Set<(state: AuthState) => void>(),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/transactions",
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
    signOut: async () => {},
  }),
}));
const id = "00000000-0000-4000-8000-000000000001";
const other = "00000000-0000-4000-8000-000000000002";
const time = "2026-10-08T00:00:00.000000Z";
const category = {
  id,
  name: "Meals",
  direction_scope: "both",
  is_system: false,
  is_active: true,
  sort_order: 0,
  created_at: time,
  updated_at: time,
};
let workspace!: ReturnType<typeof useTransactionWorkspace>;
function Probe() {
  const current = useTransactionWorkspace();
  useLayoutEffect(() => {
    workspace = current;
  });
  return null;
}
function mount() {
  render(
    <TransactionWorkspaceProvider>
      <Probe />
      <TransactionHistory />
    </TransactionWorkspaceProvider>,
  );
}
function requests(resource: string) {
  return control.request.mock.calls
    .map(([options]) => options as ApiRequest<unknown>)
    .filter((options) => options.path.includes(`/${resource}?`));
}
function lastQuery() {
  return new URL(requests("transactions").at(-1)!.path, "https://synthetic.invalid").searchParams;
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
beforeEach(() => {
  window.history.replaceState(null, "", "/transactions");
  control.observers.clear();
  control.state = {
    tag: "authenticated",
    pending: false,
    me: {
      user: { id, email: null, display_name: null },
      ledgers: [id, other].map((ledgerId) => ({
        id: ledgerId,
        name: "Ledger",
        role: "owner",
        base_currency: "USD",
        timezone: "UTC",
      })),
    },
  };
  control.request.mockReset();
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    const payload = options.path.includes("categories?")
      ? { categories: [category, { ...category, id: other, name: "Travel" }] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
        : options.path.includes("merchants?")
          ? { items: [{ id, name: "Synthetic shop", transaction_count: 1 }], next_cursor: null }
          : { transactions: [], next_cursor: null };
    const parsed = options.schema.safeParse(payload);
    if (!parsed.success) throw new ApiFailure("contract");
    return parsed.data;
  });
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.open = true;
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.open = false;
    },
  });
});
afterEach(() => {
  cleanup();
  window.history.replaceState(null, "", "/");
  vi.restoreAllMocks();
  vi.useRealTimers();
});

async function selectLedger() {
  act(() => {
    workspace.selectLedger(id);
  });
  await act(async () => {});
}

test("structured query roundtrips repeated IDs, literal text, false flags and raw money", async () => {
  const filters = HistoryFiltersSchema.parse({
    merchant_id: [other, id.toUpperCase(), id],
    category_id: [id, other],
    payment_method_id: id,
    merchant_q: "50%_\\shop &+?",
    amount_min: "0.0000",
    amount_max: "999999999999999.0001",
    has_evidence: "false",
    refund_linked: "true",
    reimbursement: `group:${id}`,
    kind: "refund",
    status: "voided",
  });
  expect(filters.merchant_id).toEqual([id, other]);
  const query = historyFilterParams(filters);
  expect(parseHistoryQuery(query)).toEqual(filters);
  const request = vi.fn().mockResolvedValue({ transactions: [], next_cursor: null });
  await listTransactions(request, id, undefined, undefined, filters);
  const sent = new URL(request.mock.calls[0][0].path, "https://synthetic.invalid").searchParams;
  expect(sent.getAll("category_id")).toEqual([id, other]);
  expect(sent.get("merchant_q")).toBe(filters.merchant_q);
  expect(sent.get("amount_max")).toBe("999999999999999.0001");
  expect(sent.getAll("status")).toEqual(["voided"]);
});

test.each([
  "amount_min=1&amount_min=2",
  "has_evidence=false&has_evidence=true",
  "cursor=private",
  "direction=inflow&direction=inflow",
  "has_evidence=0",
  "reimbursement=status:unknown",
  "amount_max=1e3",
  "amount_min=19.00010",
  "merchant_q=line%0Abreak",
  "merchant_q=%00",
  "amount_min=-1",
  "amount_min=0.00001",
  "amount_max=1000000000000000",
  `merchant_id=${id}&merchant_id=invalid`,
])("rejects malformed URL filters without coercion (%s)", (query) => {
  expect(parseHistoryQuery(new URLSearchParams(query))).toBeNull();
});

test("bounds selections and merchant text before transport, retaining raw invalid draft amounts", async () => {
  const request = vi.fn();
  for (const filters of [
    { merchant_id: Array(21).fill(id) },
    { merchant_q: "x".repeat(256) },
    { amount_min: "1.00001" },
    { amount_min: "19.00010" },
  ]) {
    await expect(
      listTransactions(request, id, undefined, undefined, filters),
    ).rejects.toMatchObject({ kind: "contract" });
  }
  await expect(listMerchants(request, id, "x".repeat(256))).rejects.toMatchObject({
    kind: "contract",
  });
  expect(request).not.toHaveBeenCalled();
  const draft = { ...historyFilterDraft(), amount_min: "1.00001" };
  expect(validateHistoryFilters(draft).tag).toBe("invalid");
  expect(draft.amount_min).toBe("1.00001");
});

test("Sheet applies multiple categories, exact amount and evidence; URL navigation restores and Clear filters resets", async () => {
  mount();
  await selectLedger();
  const trigger = screen.getByRole("button", { name: "Filter" });
  fireEvent.click(trigger);
  const panel = screen.getByRole("dialog", { name: "Filter history" });
  const categories = within(panel).getByRole("group", { name: "Category" });
  fireEvent.click(within(categories).getByRole("checkbox", { name: "Meals" }));
  fireEvent.click(within(categories).getByRole("checkbox", { name: "Travel" }));
  fireEvent.change(within(panel).getByRole("textbox", { name: "Minimum amount" }), {
    target: { value: "19.0001" },
  });
  fireEvent.change(within(panel).getByRole("combobox", { name: "Receipt" }), {
    target: { value: "false" },
  });
  fireEvent.click(within(panel).getByRole("button", { name: "Apply filters" }));
  await act(async () => {});
  expect(lastQuery().getAll("category_id")).toEqual([id, other]);
  expect(lastQuery().get("amount_min")).toBe("19.0001");
  expect(lastQuery().get("has_evidence")).toBe("false");
  const appliedUrl = window.location.pathname + window.location.search;
  expect(window.location.search).toContain("filter_ledger=");
  expect(window.location.search).not.toContain("cursor");
  expect(screen.getByRole("button", { name: "Remove Meals filter" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Remove Travel filter" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Remove Meals filter" }));
  await act(async () => {});
  expect(lastQuery().getAll("category_id")).toEqual([other]);
  await act(async () => {
    window.history.replaceState(null, "", appliedUrl);
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  expect(lastQuery().getAll("category_id")).toEqual([id, other]);
  fireEvent.click(trigger);
  expect((screen.getByRole("textbox", { name: "Minimum amount" }) as HTMLInputElement).value).toBe(
    "19.0001",
  );
  const clear = screen.getByRole("button", { name: "Clear filters" });
  clear.focus();
  fireEvent.click(clear);
  await act(async () => {});
  expect(lastQuery().get("amount_min")).toBeNull();
  expect(lastQuery().getAll("category_id")).toEqual([]);
  expect(window.location.search).toBe("");
  expect(workspace.state.historyPage).toBe(0);
  expect(document.activeElement).toBe(clear);
});

test.each([false, true])(
  "URL filters preserve applied paging, draft edits and invalid-date results (expanded=%s)",
  async (expanded) => {
    mount();
    await selectLedger();
    const row = {
      id,
      direction: "outflow",
      transaction_kind: "purchase",
      amount: "2.0001",
      currency: "USD",
      occurred_on: "2024-02-29",
      occurred_at: null,
      merchant_display_name: "Matching split",
      source_name: null,
      payment_method_id: null,
      status: "confirmed",
      created_at: time,
      updated_at: time,
    };
    control.request.mockImplementation(async (options: ApiRequest<unknown>) => ({
      transactions: [{ ...row, id: options.path.includes("cursor=") ? other : id }],
      next_cursor: options.path.includes("cursor=") ? null : "next_page",
    }));
    function open() {
      if (expanded) fireEvent.click(screen.getByRole("button", { name: "Filter" }));
    }
    function change(label: string, value: string) {
      if (label !== "Category") {
        fireEvent.change(screen.getByLabelText(label, { exact: true }), { target: { value } });
        return;
      }
      // The category filter is a checklist: leave exactly `value` checked.
      const group = screen.getByRole("group", { name: "Category" });
      for (const box of within(group).getAllByRole("checkbox") as HTMLInputElement[])
        if (box.value !== "on" && box.checked !== (box.value === value)) fireEvent.click(box);
    }
    async function apply() {
      fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
      await act(async () => {});
    }
    open();
    const initialReads = requests("transactions").length;
    change("From date", "2024-02-29");
    change("To date", "2024-02-29");
    change("Direction", "outflow");
    change("Category", id);
    expect(requests("transactions")).toHaveLength(initialReads);
    expect(window.location.search).toBe("");
    await apply();
    const appliedUrl = window.location.search;
    open();
    change("Direction", "inflow");
    if (expanded) fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    await act(async () => {});
    expect(lastQuery().get("direction")).toBe("outflow");
    expect(lastQuery().get("cursor")).toBe("next_page");
    expect(screen.getAllByText("$2.0001", { exact: true })).toHaveLength(2);
    expect(window.location.search).toBe(appliedUrl);
    await act(async () => {
      await workspace.loadHistory();
    });
    expect(lastQuery().get("direction")).toBe("outflow");
    expect(lastQuery().has("cursor")).toBe(false);
    expect(screen.getAllByText("$2.0001", { exact: true })).toHaveLength(1);
    open();
    expect((screen.getByLabelText("Direction") as HTMLSelectElement).value).toBe("inflow");
    change("Direction", "outflow");
    change("Category", other);
    await apply();
    expect(lastQuery().getAll("category_id")).toEqual([other]);
    open();
    const validReads = requests("transactions").length;
    const validUrl = window.location.search;
    const history = workspace.state.history;
    change("From date", "2024-03-01");
    await apply();
    expect(document.activeElement).toBe(screen.getByLabelText("To date"));
    expect(requests("transactions")).toHaveLength(validReads);
    expect(workspace.state.history).toBe(history);
    expect(window.location.search).toBe(validUrl);
    const clear = screen.getByRole("button", { name: "Clear filters" });
    clear.focus();
    fireEvent.click(clear);
    await act(async () => {});
    expect(document.activeElement).toBe(clear);
    expect(Object.fromEntries(lastQuery())).toEqual({ status: "confirmed", limit: "50" });
    expect(screen.queryByRole("list", { name: "Applied filters" })).toBeNull();
    expect(window.location.search).toBe("");
  },
);

test("initial URL roundtrip validates filters before the first read and rejects another ledger marker", async () => {
  window.history.replaceState(
    null,
    "",
    `/transactions?merchant_q=50%25_&amount_max=1.0000&filter_ledger=${id}`,
  );
  mount();
  await selectLedger();
  expect(lastQuery().get("merchant_q")).toBe("50%_");
  expect(lastQuery().get("amount_max")).toBe("1.0000");
  const first = requests("transactions")[0];
  expect(first.path).toContain("amount_max=1.0000");
  await act(async () => {
    window.history.replaceState(
      null,
      "",
      `/transactions?merchant_q=private&filter_ledger=${other}`,
    );
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  expect(lastQuery().get("merchant_q")).toBeNull();
  expect(window.location.search).toBe("");
});

test.each(["success", "failure"] as const)(
  "merchant typeahead cancels stale %s and clears references across ledger changes",
  async (outcome) => {
    mount();
    await selectLedger();
    const old = deferred<unknown>();
    const latest = deferred<unknown>();
    control.request
      .mockImplementationOnce(() => old.promise)
      .mockImplementationOnce(() => latest.promise);
    let first!: Promise<void>;
    let second!: Promise<void>;
    act(() => {
      first = workspace.searchHistoryMerchants("old");
    });
    const signal = requests("merchants").at(-1)!.signal;
    act(() => {
      second = workspace.searchHistoryMerchants("current");
    });
    expect(signal?.aborted).toBe(true);
    await act(async () => {
      latest.resolve({
        items: [{ id, name: "Current merchant", transaction_count: 1 }],
        next_cursor: null,
      });
      await second;
    });
    await act(async () => {
      if (outcome === "success")
        old.resolve({
          items: [{ id: other, name: "Private stale merchant", transaction_count: 1 }],
          next_cursor: null,
        });
      else old.reject(new ApiFailure("http", 401));
      await first;
    });
    expect(workspace.state.tag).toBe("ready");
    expect(workspace.state.historyMerchantLabels).toEqual({ [id]: "Current merchant" });
    act(() => {
      workspace.updateHistoryFilterDraft({ ...historyFilterDraft(), merchant_id: id });
    });
    await act(async () => {
      await workspace.applyHistoryFilters();
    });
    expect(window.location.search).toContain("merchant_id");
    act(() => {
      workspace.selectLedger(other);
    });
    await act(async () => {});
    expect(workspace.state.historyMerchantLabels).toEqual({});
    expect(workspace.state.historyFilters).toEqual({});
    expect(window.location.search).toBe("");
    await act(async () => {
      window.history.replaceState(null, "", `/transactions?merchant_id=${id}&filter_ledger=${id}`);
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(workspace.state.historyFilters).toEqual({});
    expect(window.location.search).toBe("");
  },
);

test.each(["success", "failure"] as const)(
  "a late merchant %s cannot restore the previous ledger or lock its replacement",
  async (outcome) => {
    mount();
    await selectLedger();
    const pending = deferred<unknown>();
    control.request.mockImplementationOnce(() => pending.promise);
    let read!: Promise<void>;
    act(() => {
      read = workspace.searchHistoryMerchants("private previous merchant");
    });
    const signal = requests("merchants").at(-1)!.signal;
    act(() => {
      workspace.selectLedger(other);
    });
    await act(async () => {});
    expect(signal?.aborted).toBe(true);
    await act(async () => {
      if (outcome === "success")
        pending.resolve({
          items: [{ id, name: "Private previous merchant", transaction_count: 1 }],
          next_cursor: null,
        });
      else pending.reject(new ApiFailure("http", 401));
      await read;
    });
    expect(workspace.state.tag).toBe("ready");
    expect(workspace.state.ledger?.id).toBe(other);
    expect(workspace.state.historyMerchantLabels).toEqual({});
    expect(workspace.state.historyMerchants.tag).toBe("idle");
    expect(document.body.textContent).not.toContain("Private previous merchant");
  },
);

test("merchant labels retain only selected references and the bounded current result", async () => {
  mount();
  await selectLedger();
  for (let page = 0; page < 3; page++) {
    const merchants = Array.from({ length: 20 }, (_, index) => ({
      id: `00000000-0000-4000-8000-${String(100 + page * 20 + index).padStart(12, "0")}`,
      name: "Synthetic merchant",
      transaction_count: 1,
    }));
    control.request.mockResolvedValueOnce({ items: merchants, next_cursor: id });
    await act(async () => {
      await workspace.searchHistoryMerchants("Synthetic");
    });
    if (page === 0)
      act(() => {
        workspace.updateHistoryFilterDraft({
          ...historyFilterDraft(),
          merchant_id: merchants[0].id,
        });
      });
  }
  expect(Object.keys(workspace.state.historyMerchantLabels)).toHaveLength(21);
});

test.each(["history", "historyMore"] as const)(
  "popstate preserves %s cooldown, results and applied URL until another read is eligible",
  async (channel) => {
    mount();
    await selectLedger();
    act(() => {
      workspace.updateHistoryFilterDraft({ ...historyFilterDraft(), direction: "outflow" });
    });
    control.request.mockResolvedValueOnce({ transactions: [], next_cursor: "next_page" });
    await act(async () => {
      await workspace.applyHistoryFilters();
    });
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-01T12:00:00Z"));
    control.request.mockRejectedValueOnce(
      new ApiFailure("http", 503, "transaction_unavailable", 5),
    );
    await act(async () => {
      if (channel === "history") await workspace.loadHistory();
      else await workspace.loadMoreHistory();
    });
    const history = workspace.state.history;
    const more = workspace.state.historyMore;
    const filters = workspace.state.historyFilters;
    const draft = workspace.state.historyFilterDraft;
    const before = requests("transactions").length;
    const attempted = `/transactions?direction=inflow&filter_ledger=${id}`;
    await act(async () => {
      window.history.replaceState(null, "", attempted);
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(requests("transactions")).toHaveLength(before);
    expect(workspace.state.history).toBe(history);
    expect(workspace.state.historyMore).toBe(more);
    expect(workspace.state.historyFilters).toBe(filters);
    expect(workspace.state.historyFilterDraft).toBe(draft);
    expect(new URLSearchParams(window.location.search).get("direction")).toBe("outflow");
    const failed = channel === "history" ? workspace.state.history : workspace.state.historyMore;
    expect(failed.tag).toBe("failed");
    if (failed.tag !== "failed") throw new Error("Expected a failed read");
    expect(failed.retryAt).toBe(Date.now() + 5000);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    await act(async () => {
      window.history.replaceState(null, "", attempted);
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(requests("transactions")).toHaveLength(before + 1);
    expect(lastQuery().get("direction")).toBe("inflow");
    expect(lastQuery().has("cursor")).toBe(false);
    expect(workspace.state.historyFilters).toEqual({ direction: "inflow" });
    expect(new URLSearchParams(window.location.search).get("direction")).toBe("inflow");
  },
);
