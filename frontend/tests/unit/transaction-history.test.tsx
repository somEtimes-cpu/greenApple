import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useLayoutEffect } from "react";
import { readFileSync } from "node:fs";
import {
  TransactionWorkspaceProvider,
  useTransactionWorkspace,
} from "../../features/transactions/workspace";
import { TransactionHistory } from "../../features/transactions/history";
import { cancelHistoryMotion } from "../../features/transactions/history-motion";
import { ApiFailure, type ApiRequest } from "../../lib/api";
const control = vi.hoisted(() => ({ request: vi.fn(), viewer: false, timezone: "UTC" }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/transactions",
}));
const id = "00000000-0000-4000-8000-000000000001";
const time = "2026-10-08T00:00:00.123456Z";
vi.mock("../../app/auth-provider", () => ({
  useAuth: () => {
    const state = {
      tag: "authenticated",
      pending: false,
      me: {
        user: { id, email: null, display_name: null },
        ledgers: [
          {
            id,
            name: "Ledger",
            role: control.viewer ? "viewer" : "owner",
            base_currency: "USD",
            timezone: control.timezone,
          },
        ],
      },
    };
    return {
      getSnapshot: () => state,
      observeState: (observer: (s: unknown) => void) => {
        observer(state);
        return () => {};
      },
      request: control.request,
      signOut: async () => {},
    };
  },
}));
const row = {
  id,
  direction: "outflow",
  transaction_kind: "transfer",
  amount: "999999999999999.0001",
  currency: "USD",
  occurred_on: "2026-10-08",
  occurred_at: null,
  merchant_display_name: "<script>synthetic</script>",
  source_name: null,
  payment_method_id: null,
  status: "voided",
  created_at: time,
  updated_at: time,
};
const rows = Array.from({ length: 50 }, (_, index) => ({
  ...row,
  id: `00000000-0000-4000-8000-${String(index).padStart(12, "0")}`,
}));
beforeEach(() => {
  control.viewer = false;
  control.timezone = "UTC";
  control.request.mockReset();
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("categories?")
      ? { categories: [] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
        : { transactions: [row], next_cursor: null },
  );
});
afterEach(cleanup);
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
function paths() {
  return control.request.mock.calls
    .filter(([options]) => options.path.includes("transactions?"))
    .map(([options]) => options.path);
}
test("actual Summary money, void and transfer are readable without fabricated allocation or HTML", async () => {
  mount();
  await screen.findAllByText("$999,999,999,999,999.0001");
  expect(
    screen.getAllByText("Voided").length > 0 &&
      screen.getAllByText("Transfer").length > 0 &&
      document.querySelector("script") === null &&
      screen.queryByText("Balanced") === null,
  ).toBe(true);
  expect(
    paths()[0].endsWith("status=confirmed&limit=50") &&
      screen.getByRole("region", { name: "History" }) !== null,
  ).toBe(true);
});
test("Load more appends the cursor page and refresh resets position", async () => {
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("categories?")
      ? { categories: [] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
        : options.path.includes("cursor=")
          ? {
              transactions: [
                {
                  ...row,
                  id: "00000000-0000-4000-8000-000000000099",
                  merchant_display_name: "Page two",
                },
              ],
              next_cursor: null,
            }
          : { transactions: rows, next_cursor: "opaque_next" },
  );
  mount();
  await screen.findByRole("button", { name: "Load more" });
  await act(async () => {});
  fireEvent.click(screen.getByRole("button", { name: "Load more" }));
  await screen.findByText("Page two");
  expect(paths()[1].endsWith("cursor=opaque_next")).toBe(true);
  expect(screen.getAllByText("<script>synthetic</script>")).toHaveLength(50);
  expect(screen.getAllByText("$999,999,999,999,999.0001")).toHaveLength(51);
  expect(screen.getByRole("button", { name: "Load more" }).getAttribute("aria-disabled")).toBe(
    "true",
  );
  await act(async () => {
    await workspace.loadHistory();
  });
  expect(!paths().at(-1)!.includes("cursor=") && workspace.state.historyPage === 0).toBe(true);
  expect(screen.queryByText("Page two")).toBeNull();
  expect(screen.getAllByText("$999,999,999,999,999.0001")).toHaveLength(50);
});
test("read failure shows fixed copy and explicit start-over; empty and viewer states are honest", async () => {
  control.viewer = true;
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    if (options.path.includes("transactions?")) throw new Error("private-sentinel");
    return options.path.includes("categories?") ? { categories: [] } : { payment_methods: [] };
  });
  mount();
  await screen.findByRole("button", { name: "Reload from newest" });
  expect(
    document.body.textContent?.includes("private-sentinel") === false &&
      screen.queryByRole("link", { name: "New transaction" }) === null,
  ).toBe(true);
  control.request.mockResolvedValueOnce({ transactions: [], next_cursor: null });
  fireEvent.click(screen.getByRole("button", { name: "Reload from newest" }));
  await screen.findByText("No transactions yet. Add one, or add a receipt and we’ll draft it.");
});

test.each([true, false])(
  "history resolves current payment labels including inactive methods (active=%s)",
  async (active) => {
    const method = {
      id,
      type: "cash",
      nickname: null,
      network: null,
      last_four: null,
      institution: null,
      active,
      created_at: time,
      updated_at: time,
    };
    control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
      options.path.includes("categories?")
        ? { categories: [] }
        : options.path.includes("payment-methods?")
          ? { payment_methods: [method] }
          : { transactions: [{ ...row, payment_method_id: id }], next_cursor: null },
    );
    mount();
    await screen.findAllByText(active ? "Cash" : "Cash, Inactive, retained");
    expect(
      screen.getByText(active ? "Cash" : "Cash, Inactive, retained", {
        selector: ".ui-list-leading span",
      }),
    ).toBeTruthy();
  },
);

test("history distinguishes a missing payment reference from an unrecorded method", async () => {
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("categories?")
      ? { categories: [] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
        : {
            transactions: [
              { ...row, payment_method_id: id },
              { ...row, id: "00000000-0000-4000-8000-000000000002", payment_method_id: null },
            ],
            next_cursor: null,
          },
  );
  mount();
  await screen.findAllByText("Payment method unavailable");
  expect(screen.queryByText("Not recorded")).toBeNull();
});

test("invalid dates focus an associated error and preserve the current history without a request", async () => {
  mount();
  await screen.findAllByText("$999,999,999,999,999.0001");
  const before = paths().length;
  fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-10-16" } });
  fireEvent.change(screen.getByLabelText("To date"), { target: { value: "2026-10-15" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
  await act(async () => {});
  const end = screen.getByLabelText("To date");
  expect(document.activeElement).toBe(end);
  expect(end.getAttribute("aria-invalid")).toBe("true");
  expect(end.getAttribute("aria-describedby")).toContain("history-date_to-error");
  expect(screen.getByRole("alert").textContent).toContain("haven’t changed");
  expect(screen.getByLabelText("From date").getAttribute("type")).toBe("date");
  // Native date controls reject impossible text; exercise the retained application guard too.
  act(() =>
    workspace.updateHistoryFilterDraft({
      ...workspace.state.historyFilterDraft,
      date_from: "2023-02-29",
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
  await act(async () => {});
  expect(document.activeElement).toBe(screen.getByLabelText("From date"));
  expect(paths()).toHaveLength(before);
  expect(screen.getAllByText("$999,999,999,999,999.0001")).toHaveLength(1);
});

test("category reference failure retains its applied UUID and label while date and direction remain usable", async () => {
  const category = {
    id,
    name: "Historical",
    direction_scope: "both",
    is_system: false,
    is_active: false,
    sort_order: 0,
    created_at: time,
    updated_at: time,
  };
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("categories?")
      ? { categories: [category] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
        : { transactions: [row], next_cursor: null },
  );
  mount();
  fireEvent.click(await screen.findByRole("checkbox", { name: "Historical, Inactive" }));
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
  await act(async () => {});
  control.request.mockRejectedValueOnce(new Error("private category failure"));
  await act(async () => {
    await workspace.refreshCategories();
  });
  const categoryButton = () => screen.getByRole("button", { name: /^Category / });
  expect(categoryButton().getAttribute("aria-disabled")).toBe("true");
  expect(screen.getByRole("checkbox", { name: "Historical, Inactive" })).toBeTruthy();
  fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-01-01" } });
  fireEvent.change(screen.getByLabelText("Direction"), { target: { value: "outflow" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
  await act(async () => {});
  expect(Object.fromEntries(new URLSearchParams(paths().at(-1)!.split("?")[1]))).toEqual({
    status: "confirmed",
    limit: "50",
    category_id: id,
    date_from: "2026-01-01",
    direction: "outflow",
  });
  expect(document.body.textContent).not.toContain("private category failure");
  fireEvent.click(screen.getByRole("button", { name: "Retry categories" }));
  await act(async () => {});
  expect(categoryButton().getAttribute("aria-disabled")).toBeNull();
});

test("a new query hides previous rows through failure and Apply and Clear retain focus", async () => {
  mount();
  await screen.findAllByText("$999,999,999,999,999.0001");
  let reject!: (error: unknown) => void;
  const pending = new Promise<unknown>((_resolve, no) => {
    reject = no;
  });
  control.request.mockReturnValueOnce(pending);
  fireEvent.change(screen.getByLabelText("Direction"), { target: { value: "inflow" } });
  const apply = screen.getByRole("button", { name: "Apply filters" });
  apply.focus();
  fireEvent.click(apply);
  await act(async () => {});
  expect(document.activeElement).toBe(apply);
  expect(screen.queryAllByText("$999,999,999,999,999.0001")).toHaveLength(0);
  await act(async () => {
    reject(new Error("private read failure"));
  });
  expect(screen.queryAllByText("$999,999,999,999,999.0001")).toHaveLength(0);
  expect(document.body.textContent).not.toContain("private read failure");
  const clear = screen.getByRole("button", { name: "Clear filters" });
  clear.focus();
  fireEvent.click(clear);
  await act(async () => {});
  expect(document.activeElement).toBe(clear);
  expect(screen.getAllByText("$999,999,999,999,999.0001")).toHaveLength(1);
});

test("Apply and Clear announce the read cooldown without losing focus or discarding editable filters", async () => {
  vi.useFakeTimers();
  try {
    let unavailable = true;
    control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
      if (options.path.includes("categories?")) return { categories: [] };
      if (options.path.includes("payment-methods?")) return { payment_methods: [] };
      if (unavailable) {
        unavailable = false;
        throw new ApiFailure("unavailable", 503, "transaction_unavailable", 30);
      }
      return { transactions: [row], next_cursor: null };
    });
    mount();
    await act(async () => {});
    const failed = workspace.state.history;
    const applied = workspace.state.historyFilters;
    const before = paths().length;
    const apply = screen.getByRole("button", { name: "Apply filters" });
    const clear = screen.getByRole("button", { name: "Clear filters" });
    expect(apply.getAttribute("aria-disabled")).toBe("true");
    expect(clear.getAttribute("aria-disabled")).toBe("true");
    fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-10-01" } });
    for (const button of [apply, clear]) {
      button.focus();
      fireEvent.click(button);
      await act(async () => {});
      expect(document.activeElement).toBe(button);
    }
    expect((screen.getByLabelText("From date") as HTMLInputElement).value).toBe("2026-10-01");
    expect(paths()).toHaveLength(before);
    expect(workspace.state.history).toBe(failed);
    expect(workspace.state.historyFilters).toBe(applied);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(apply.getAttribute("aria-disabled")).toBe("false");
    expect(clear.getAttribute("aria-disabled")).toBe("false");
    fireEvent.click(apply);
    await act(async () => {});
    expect(paths()).toHaveLength(before + 1);
    expect(Object.fromEntries(new URLSearchParams(paths().at(-1)!.split("?")[1]))).toEqual({
      status: "confirmed",
      limit: "50",
      date_from: "2026-10-01",
    });
    expect(workspace.state.historyPage).toBe(0);
  } finally {
    vi.useRealTimers();
  }
});

test("days use ledger-local Today/Yesterday, omit default tags and keep monograms decorative", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-10-10T01:00:00Z"));
  control.timezone = "America/Chicago";
  try {
    control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
      options.path.includes("categories?")
        ? { categories: [] }
        : options.path.includes("payment-methods?")
          ? { payment_methods: [] }
          : {
              transactions: [
                {
                  ...row,
                  id,
                  occurred_on: "2026-10-09",
                  transaction_kind: "purchase",
                  status: "confirmed",
                  merchant_display_name: "Today shop",
                },
                { ...row, id: "00000000-0000-4000-8000-000000000002", occurred_on: "2026-10-08" },
                {
                  ...row,
                  id: "00000000-0000-4000-8000-000000000003",
                  occurred_on: "2026-10-07",
                  merchant_display_name: null,
                },
              ],
              next_cursor: null,
            },
    );
    mount();
    await act(async () => {});
    expect(screen.getByRole("region", { name: "Today" })).toBeTruthy();
    expect(screen.getByRole("region", { name: "Yesterday" })).toBeTruthy();
    expect(screen.getByRole("region", { name: "Wed, Oct 7" })).toBeTruthy();
    expect(screen.queryByText("Purchase")).toBeNull();
    expect(screen.queryByText("Confirmed")).toBeNull();
    expect(document.querySelectorAll(".merchant-mark")).toHaveLength(3);
    for (const mark of document.querySelectorAll(".merchant-mark"))
      expect(mark.getAttribute("aria-hidden")).toBe("true");
    expect(screen.getByRole("link", { name: "Today shop" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Transfer" })).toBeTruthy();
  } finally {
    vi.useRealTimers();
  }
});

test("removing a filter chip reapplies the remaining filters and resets the cursor", async () => {
  mount();
  await act(async () => {});
  expect(document.querySelector(".history-result-status")).toBeNull();
  fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-10-01" } });
  fireEvent.change(screen.getByLabelText("Direction"), { target: { value: "outflow" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
  await act(async () => {});
  fireEvent.click(screen.getByRole("button", { name: "Remove Money out filter" }));
  await act(async () => {});
  expect(workspace.state.historyFilters).toEqual({ date_from: "2026-10-01" });
  expect(Object.fromEntries(new URLSearchParams(paths().at(-1)!.split("?")[1]))).toEqual({
    status: "confirmed",
    limit: "50",
    date_from: "2026-10-01",
  });
  expect(screen.queryByRole("button", { name: "Remove Money out filter" })).toBeNull();
  expect(screen.getByRole("button", { name: "Remove From 2026-10-01 filter" })).toBeTruthy();
  expect(document.querySelector(".history-result-status")?.textContent).toBe(
    "1 matching transaction",
  );
});

test("a stale filter completion cannot close a reopened mobile sheet", async () => {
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
  mount();
  await act(async () => {});
  fireEvent.click(screen.getByRole("button", { name: "Filter" }));
  let resolve!: (result: unknown) => void;
  control.request.mockReturnValueOnce(
    new Promise((yes) => {
      resolve = yes;
    }),
  );
  fireEvent.change(screen.getByLabelText("Direction"), { target: { value: "inflow" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
  expect(screen.queryByRole("dialog", { name: "Filter history" })).toBeNull();
  const trigger = screen.getByRole("button", { name: "Filter" });
  trigger.focus();
  fireEvent.click(trigger);
  await act(async () => {
    resolve({ transactions: [row], next_cursor: null });
  });
  expect(screen.getByRole("dialog", { name: "Filter history" })).toBeTruthy();
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Close dialog" }));
});

test("desktop detail reuses a Sheet; void and closing restore focus within the correct surface", async () => {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("min-width") }));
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
  const detail = {
    ...row,
    status: "confirmed",
    transaction_kind: "purchase",
    merchant_display_name: "Market",
    notes: null,
    allocations: [],
  };
  let voided = false;
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    if (options.path.includes("categories?")) return { categories: [] };
    if (options.path.includes("payment-methods?")) return { payment_methods: [] };
    if (options.method === "POST") voided = true;
    const saved = { ...detail, status: voided ? "voided" : "confirmed" };
    return options.path.includes("transactions?")
      ? { transactions: [saved], next_cursor: null }
      : saved;
  });
  try {
    mount();
    const opener = await screen.findByRole("link", { name: "Market" });
    opener.focus();
    fireEvent.click(opener, { button: 0 });
    const panel = await screen.findByRole("dialog", { name: "Transaction detail" });
    await within(panel).findByRole("button", { name: "Void transaction" });
    expect(within(panel).queryByRole("heading", { name: "Transaction detail" })).toBeNull();
    expect(screen.getByRole("heading", { name: "History" })).toBeTruthy();
    fireEvent.click(within(panel).getByRole("button", { name: "Void transaction" }));
    fireEvent.click(
      within(screen.getByRole("dialog", { name: "Void this transaction?" })).getByRole("button", {
        name: "Void transaction",
      }),
    );
    await within(panel).findByText("Voided");
    await act(async () => {});
    expect(document.activeElement).toBe(
      within(panel).getByRole("heading", { name: "Transaction" }),
    );
    fireEvent.click(within(panel).getByRole("button", { name: "Close dialog" }));
    expect(screen.queryByRole("dialog", { name: "Transaction detail" })).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("link", { name: "Market" }));
  } finally {
    vi.unstubAllGlobals();
  }
});

test("Back to history exposes one Voided status while the native close snapshot is pending", async () => {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("min-width") }));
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
  const css = document.createElement("style");
  css.textContent = readFileSync("app/fluid-history.css", "utf8");
  document.head.append(css);
  let closeUpdate: (() => void | Promise<void>) | undefined;
  let finishClose!: () => void;
  let closing = false;
  Object.defineProperty(document, "startViewTransition", {
    configurable: true,
    value: (update: () => void | Promise<void>) => {
      const done = closing
        ? new Promise<void>((resolve) => {
            closeUpdate = update;
            finishClose = resolve;
          })
        : Promise.resolve().then(update);
      return { ready: done, finished: done, skipTransition: vi.fn() };
    },
  });
  let voided = false;
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    if (options.path.includes("categories?")) return { categories: [] };
    if (options.path.includes("payment-methods?")) return { payment_methods: [] };
    if (options.method === "POST") voided = true;
    const saved = {
      ...row,
      status: voided ? "voided" : "confirmed",
      merchant_display_name: "Market",
      notes: null,
      allocations: [],
    };
    return options.path.includes("transactions?")
      ? { transactions: [saved], next_cursor: null }
      : saved;
  });
  const visibleStatuses = () =>
    screen
      .getAllByText("Voided", { exact: true })
      .filter((element) => getComputedStyle(element).visibility !== "hidden");
  try {
    mount();
    fireEvent.click(await screen.findByRole("link", { name: "Market" }));
    const panel = await screen.findByRole("dialog", { name: "Transaction detail" });
    fireEvent.click(await within(panel).findByRole("button", { name: "Void transaction" }));
    fireEvent.click(
      within(screen.getByRole("dialog", { name: "Void this transaction?" })).getByRole("button", {
        name: "Void transaction",
      }),
    );
    await within(panel).findByText("Voided");
    await act(async () => {});
    expect(
      visibleStatuses().map(
        (element) => element.closest(".history-row, .transaction-detail")?.className,
      ),
    ).toEqual(["history-row", "transaction-detail"]);
    closing = true;
    fireEvent.click(within(panel).getByRole("link", { name: "Back to history" }));
    expect(closeUpdate).toBeDefined();
    expect(visibleStatuses()).toHaveLength(1);
    await act(async () => {
      await workspace.loadHistory();
    });
    expect(visibleStatuses()).toHaveLength(1);
    await act(async () => {
      await closeUpdate!();
      finishClose();
    });
    expect(screen.queryByRole("dialog", { name: "Transaction detail" })).toBeNull();
    expect(visibleStatuses()).toHaveLength(1);
    expect(visibleStatuses()[0].closest(".history-row")).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("link", { name: "Market" }));
  } finally {
    cleanup();
    cancelHistoryMotion();
    finishClose?.();
    css.remove();
    Reflect.deleteProperty(document, "startViewTransition");
    vi.unstubAllGlobals();
  }
});

test("deferred Load more preserves rows, scroll surface and focus through failure, cooldown and retry", async () => {
  vi.useFakeTimers();
  try {
    control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
      options.path.includes("categories?")
        ? { categories: [] }
        : options.path.includes("payment-methods?")
          ? { payment_methods: [] }
          : { transactions: [row], next_cursor: "next_page" },
    );
    mount();
    await act(async () => {});
    const first = screen.getByRole("link", { name: "<script>synthetic</script>" });
    const more = screen.getByRole("button", { name: "Load more" });
    more.focus();
    let reject!: (error: unknown) => void;
    control.request.mockReturnValueOnce(
      new Promise((_yes, no) => {
        reject = no;
      }),
    );
    const before = paths().length;
    fireEvent.click(more);
    fireEvent.click(more);
    await act(async () => {});
    expect(paths()).toHaveLength(before + 1);
    expect(first.isConnected).toBe(true);
    expect(document.activeElement).toBe(more);
    expect(more.getAttribute("aria-busy")).toBe("true");
    expect(screen.getByText("$999,999,999,999,999.0001")).toBeTruthy();
    await act(async () => {
      reject(new ApiFailure("unavailable", 503, "transaction_unavailable", 30));
    });
    expect(first.isConnected).toBe(true);
    expect(document.activeElement).toBe(more);
    expect(screen.getByRole("alert").textContent).toContain("Give it a moment");
    expect(more.getAttribute("aria-disabled")).toBe("true");
    for (const name of ["Apply filters", "Clear filters"]) {
      expect(screen.getByRole("button", { name }).getAttribute("aria-disabled")).toBe("true");
      fireEvent.click(screen.getByRole("button", { name }));
    }
    await act(async () => {
      await workspace.loadHistory();
    });
    fireEvent.click(more);
    await act(async () => {});
    expect(paths()).toHaveLength(before + 1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    control.request.mockResolvedValueOnce({
      transactions: [
        { ...row, id: "00000000-0000-4000-8000-000000000002", merchant_display_name: "Second" },
      ],
      next_cursor: null,
    });
    fireEvent.click(more);
    await act(async () => {});
    expect(paths()).toHaveLength(before + 2);
    expect(first.isConnected).toBe(true);
    expect(document.activeElement).toBe(more);
    expect(screen.getAllByText("$999,999,999,999,999.0001")).toHaveLength(2);
    expect(more.getAttribute("aria-disabled")).toBe("true");
    expect(screen.queryByRole("alert")).toBeNull();
  } finally {
    vi.useRealTimers();
  }
});

test("HistoryGroups renders day links and exactly one selected row without a workspace provider", async () => {
  const { HistoryGroups } = await import("../../features/transactions/history-groups");
  const before = control.request.mock.calls.length;
  render(
    <HistoryGroups
      rows={[{ ...row, direction: "outflow", transaction_kind: "transfer", status: "voided" }]}
      timezone="UTC"
      selectedId={id}
    />,
  );
  expect(screen.getByRole("heading", { name: "Thu, Oct 8" })).toBeTruthy();
  const link = screen.getByRole("link", { name: row.merchant_display_name });
  expect(link.getAttribute("href")).toBe(`/transactions/${id}`);
  expect(link.getAttribute("aria-current")).toBe("true");
  expect(
    screen.getByRole("link", {
      name: row.merchant_display_name,
      description: "Transfer Voided $999,999,999,999,999.0001",
    }),
  ).toBe(link);
  expect(document.querySelectorAll('[aria-current="true"]')).toHaveLength(1);
  expect(control.request.mock.calls.length).toBe(before);
});

test("HistoryGroups settles appended and replaced rows, never the first load or reduced motion", async () => {
  const { HistoryGroups } = await import("../../features/transactions/history-groups");
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  const start = vi.fn((update: () => void) => {
    const done = Promise.resolve().then(update);
    return { ready: done, finished: done, skipTransition: vi.fn() };
  });
  Object.defineProperty(document, "startViewTransition", { configurable: true, value: start });
  const first = {
    ...row,
    direction: "outflow" as const,
    transaction_kind: "transfer" as const,
    status: "voided" as const,
  };
  const next = { ...first, id: "00000000-0000-4000-8000-000000000002" };
  const replacement = { ...first, id: "00000000-0000-4000-8000-000000000003" };
  try {
    const root = render(<HistoryGroups rows={[]} timezone="UTC" />);
    root.rerender(<HistoryGroups rows={[first]} timezone="UTC" />);
    expect(start).not.toHaveBeenCalled();
    root.rerender(<HistoryGroups rows={[first, next]} timezone="UTC" />);
    await act(async () => {});
    expect(start).toHaveBeenCalledTimes(1);
    root.rerender(<HistoryGroups rows={[]} timezone="UTC" />);
    await act(async () => {});
    expect(screen.queryByRole("link")).toBeNull();
    expect(start).toHaveBeenCalledTimes(2);
    root.rerender(<HistoryGroups rows={[replacement]} timezone="UTC" />);
    await act(async () => {});
    expect(start).toHaveBeenCalledTimes(3);
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    root.rerender(<HistoryGroups rows={[first, replacement]} timezone="UTC" />);
    expect(start).toHaveBeenCalledTimes(3);
  } finally {
    Reflect.deleteProperty(document, "startViewTransition");
    vi.unstubAllGlobals();
  }
});

test("HistoryGroups skips an active snapshot when reduced motion is enabled", async () => {
  const { HistoryGroups } = await import("../../features/transactions/history-groups");
  const preference = Object.assign(new EventTarget(), { matches: false });
  vi.stubGlobal("matchMedia", () => preference);
  const skipTransition = vi.fn();
  const start = vi.fn((update: () => void) => ({
    ready: Promise.resolve().then(update),
    finished: new Promise(() => {}),
    skipTransition,
  }));
  Object.defineProperty(document, "startViewTransition", { configurable: true, value: start });
  const first = {
    ...row,
    direction: "outflow" as const,
    transaction_kind: "transfer" as const,
    status: "voided" as const,
  };
  const next = { ...first, id: "00000000-0000-4000-8000-000000000002" };
  try {
    const root = render(<HistoryGroups rows={[first]} timezone="UTC" />);
    root.rerender(<HistoryGroups rows={[first, next]} timezone="UTC" />);
    await act(async () => {});
    expect(start).toHaveBeenCalledOnce();
    preference.matches = true;
    act(() => preference.dispatchEvent(new Event("change")));
    expect(skipTransition).toHaveBeenCalled();
    root.unmount();
  } finally {
    Reflect.deleteProperty(document, "startViewTransition");
    vi.unstubAllGlobals();
  }
});

test("inline editing preserves uncertain recovery and lets View history retain the draft", async () => {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("min-width") }));
  const detail = {
    ...row,
    status: "confirmed",
    transaction_kind: "purchase",
    amount: "1.0000",
    merchant_display_name: "Market",
    notes: null,
    allocations: [{ category_id: id, amount: "1.0000" }],
  };
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    if (options.path.includes("categories?"))
      return {
        categories: [
          {
            id,
            name: "Ordinary",
            direction_scope: "both",
            is_active: true,
            is_system: false,
            sort_order: 0,
            created_at: time,
            updated_at: time,
          },
        ],
      };
    if (options.path.includes("payment-methods?")) return { payment_methods: [] };
    if (options.method === "PATCH") throw new Error("unknown write outcome");
    return options.path.includes("transactions?")
      ? { transactions: [detail], next_cursor: null }
      : detail;
  });
  try {
    mount();
    const rowLink = await screen.findByRole("link", { name: "Market" });
    rowLink.focus();
    fireEvent.click(rowLink);
    fireEvent.click(await screen.findByRole("link", { name: "Edit transaction" }));
    await screen.findByRole("form", { name: "Manual transaction" });
    fireEvent.change(screen.getByLabelText("Notes"), { target: { value: "Retain this edit" } });
    fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
    const back = await screen.findByRole("link", { name: "View history" });
    expect(workspace.state.save.tag).toBe("uncertain");
    fireEvent.click(back, { ctrlKey: true });
    expect(screen.getByRole("form", { name: "Manual transaction" })).toBeTruthy();
    fireEvent.click(back);
    expect(screen.queryByRole("dialog", { name: "Edit transaction" })).toBeNull();
    expect(workspace.state.save.tag).toBe("uncertain");
    expect(workspace.state.draft?.fields.notes).toBe("Retain this edit");
    expect(document.activeElement).toBe(rowLink);
  } finally {
    vi.unstubAllGlobals();
  }
});

test("closing detail falls back to History when the originating row disappeared", async () => {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("min-width") }));
  const detail = { ...row, merchant_display_name: "Market", notes: null, allocations: [] };
  let present = true;
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    if (options.path.includes("categories?")) return { categories: [] };
    if (options.path.includes("payment-methods?")) return { payment_methods: [] };
    return options.path.includes("transactions?")
      ? { transactions: present ? [detail] : [], next_cursor: null }
      : detail;
  });
  try {
    mount();
    const opener = await screen.findByRole("link", { name: "Market" });
    opener.focus();
    fireEvent.click(opener);
    const panel = await screen.findByRole("dialog", { name: "Transaction detail" });
    await within(panel).findByRole("heading", { name: "Transaction" });
    present = false;
    await act(async () => {
      await workspace.loadHistory();
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Close dialog" }));
    expect(document.activeElement).toBe(screen.getByRole("heading", { name: "History" }));
  } finally {
    vi.unstubAllGlobals();
  }
});
