import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useLayoutEffect } from "react";
import { TransactionWorkspaceProvider, useTransactionWorkspace } from "../../features/transactions/workspace";
import { TransactionHistory } from "../../features/transactions/history";
import { ApiFailure, type ApiRequest } from "../../lib/api";
const control = vi.hoisted(() => ({ request: vi.fn(), viewer: false }));
const id = "00000000-0000-4000-8000-000000000001"; const time = "2026-10-08T00:00:00.123456Z";
vi.mock("../../app/auth-provider", () => ({ useAuth: () => {
  const state = { tag: "authenticated", pending: false, me: { user: { id, email: null, display_name: null }, ledgers: [{ id, name: "Ledger", role: control.viewer ? "viewer" : "owner", base_currency: "USD", timezone: "UTC" }] } };
  return { getSnapshot: () => state, observeState: (observer: (s: unknown) => void) => { observer(state); return () => {}; }, request: control.request, signOut: async () => {} };
} }));
const row = { id, direction: "outflow", transaction_kind: "transfer", amount: "999999999999999.0001", currency: "USD", occurred_on: "2026-10-08", occurred_at: null, merchant_display_name: "<script>synthetic</script>", source_name: null, payment_method_id: null, status: "voided", created_at: time, updated_at: time };
const rows = Array.from({ length: 50 }, (_, index) => ({ ...row, id: `00000000-0000-4000-8000-${String(index).padStart(12, "0")}` }));
beforeEach(() => { control.viewer = false; control.request.mockReset(); control.request.mockImplementation(async (options: ApiRequest<unknown>) => options.path.includes("categories?") ? { categories: [] } : options.path.includes("payment-methods?") ? { payment_methods: [] } : { transactions: [row], next_cursor: null }); });
afterEach(cleanup);
let workspace!: ReturnType<typeof useTransactionWorkspace>;
function Probe() { const current = useTransactionWorkspace(); useLayoutEffect(() => { workspace = current; }); return null; }
function mount() { render(<TransactionWorkspaceProvider><Probe /><TransactionHistory /></TransactionWorkspaceProvider>); }
function paths() { return control.request.mock.calls.filter(([options]) => options.path.includes("transactions?")).map(([options]) => options.path); }
test("actual Summary money, void and transfer are readable without fabricated allocation or HTML", async () => {
  mount(); await screen.findAllByText("$999,999,999,999,999.0001");
  expect(screen.getAllByText("Voided").length > 0 && screen.getAllByText("Transfer").length > 0 && document.querySelector("script") === null && screen.queryByText("Balanced") === null).toBe(true);
  expect(paths()[0].endsWith("status=all&limit=50") && screen.getByRole("region", { name: "Transactions" }) !== null).toBe(true);
});
test("cursor next, previous and refresh replace one page and reset position", async () => {
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => options.path.includes("categories?") ? { categories: [] } : options.path.includes("payment-methods?") ? { payment_methods: [] } : options.path.includes("cursor=") ? { transactions: [{ ...row, merchant_display_name: "Page two" }], next_cursor: null } : { transactions: rows, next_cursor: "opaque_next" });
  mount(); await screen.findByRole("button", { name: "Next page" }); await act(async () => {});
  fireEvent.click(screen.getByRole("button", { name: "Next page" })); await screen.findAllByText("Page two");
  expect(paths()[1].endsWith("cursor=opaque_next") && screen.queryByText("<script>synthetic</script>") === null && (screen.getByRole("button", { name: "Next page" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Previous page" })); await screen.findAllByText("<script>synthetic</script>");
  fireEvent.click(screen.getByRole("button", { name: "Refresh history" })); await act(async () => {});
  expect(!paths().at(-1)!.includes("cursor=") && (screen.getByRole("button", { name: "Previous page" }) as HTMLButtonElement).disabled).toBe(true);
});
test("read failure shows fixed copy and explicit start-over; empty and viewer states are honest", async () => {
  control.viewer = true;
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => { if (options.path.includes("transactions?")) throw new Error("private-sentinel"); return options.path.includes("categories?") ? { categories: [] } : { payment_methods: [] }; });
  mount(); await screen.findByRole("button", { name: "Start over at newest" });
  expect(document.body.textContent?.includes("private-sentinel") === false && screen.queryByRole("link", { name: "New transaction" }) === null).toBe(true);
  control.request.mockResolvedValueOnce({ transactions: [], next_cursor: null });
  fireEvent.click(screen.getByRole("button", { name: "Start over at newest" })); await screen.findByText("No transactions recorded.");
});

test.each([true, false])("history resolves current payment labels including inactive methods (active=%s)", async (active) => {
  const method = { id, type: "cash", nickname: null, network: null, last_four: null, institution: null, active, created_at: time, updated_at: time };
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => options.path.includes("categories?") ? { categories: [] } : options.path.includes("payment-methods?") ? { payment_methods: [method] } : { transactions: [{ ...row, payment_method_id: id }], next_cursor: null });
  mount();
  await screen.findAllByText(active ? "Cash" : "Cash — Inactive — retained");
  expect(screen.getByRole("columnheader", { name: "Payment" })).toBeTruthy();
});

test("history distinguishes a missing payment reference from an unrecorded method", async () => {
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => options.path.includes("categories?") ? { categories: [] } : options.path.includes("payment-methods?") ? { payment_methods: [] } : { transactions: [{ ...row, payment_method_id: id }, { ...row, id: "00000000-0000-4000-8000-000000000002", payment_method_id: null }], next_cursor: null });
  mount();
  await screen.findAllByText("Payment method unavailable");
  expect(screen.getAllByText("Not recorded").length).toBeGreaterThan(0);
});

test("invalid dates focus an associated error and preserve the current history without a request", async () => {
  mount(); await screen.findAllByText("$999,999,999,999,999.0001");
  const before = paths().length;
  fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-10-16" } });
  fireEvent.change(screen.getByLabelText("To date"), { target: { value: "2026-10-15" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" })); await act(async () => {});
  const end = screen.getByLabelText("To date");
  expect(document.activeElement).toBe(end);
  expect(end.getAttribute("aria-invalid")).toBe("true");
  expect(end.getAttribute("aria-describedby")).toContain("history-date_to-error");
  expect(screen.getByRole("alert").textContent).toContain("have not changed");
  fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2023-02-29" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" })); await act(async () => {});
  expect(document.activeElement).toBe(screen.getByLabelText("From date"));
  expect(paths()).toHaveLength(before);
  expect(screen.getAllByText("$999,999,999,999,999.0001")).toHaveLength(2);
});

test("category reference failure retains its applied UUID and label while date and direction remain usable", async () => {
  const category = { id, name: "Historical", direction_scope: "both", is_system: false, is_active: false, sort_order: 0, created_at: time, updated_at: time };
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => options.path.includes("categories?") ? { categories: [category] } : options.path.includes("payment-methods?") ? { payment_methods: [] } : { transactions: [row], next_cursor: null });
  mount(); await screen.findByRole("option", { name: "Historical — Inactive" });
  fireEvent.change(screen.getByLabelText("Category"), { target: { value: id } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" })); await act(async () => {});
  control.request.mockRejectedValueOnce(new Error("private category failure"));
  await act(async () => { await workspace.refreshCategories(); });
  expect((screen.getByLabelText("Category") as HTMLSelectElement).disabled).toBe(true);
  expect(screen.getByRole("option", { name: "Historical — Inactive" })).toBeTruthy();
  fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-01-01" } });
  fireEvent.change(screen.getByLabelText("Direction"), { target: { value: "outflow" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" })); await act(async () => {});
  expect(Object.fromEntries(new URLSearchParams(paths().at(-1)!.split("?")[1]))).toEqual({ status: "all", limit: "50", category_id: id, date_from: "2026-01-01", direction: "outflow" });
  expect(document.body.textContent).not.toContain("private category failure");
  fireEvent.click(screen.getByRole("button", { name: "Retry categories" })); await act(async () => {});
  expect((screen.getByLabelText("Category") as HTMLSelectElement).disabled).toBe(false);
});

test("a new query hides previous rows through failure and Apply and Clear retain focus", async () => {
  mount(); await screen.findAllByText("$999,999,999,999,999.0001");
  let reject!: (error: unknown) => void;
  const pending = new Promise<unknown>((_resolve, no) => { reject = no; });
  control.request.mockReturnValueOnce(pending);
  fireEvent.change(screen.getByLabelText("Direction"), { target: { value: "inflow" } });
  const apply = screen.getByRole("button", { name: "Apply filters" }); apply.focus();
  fireEvent.click(apply); await act(async () => {});
  expect(document.activeElement).toBe(apply);
  expect(screen.queryAllByText("$999,999,999,999,999.0001")).toHaveLength(0);
  await act(async () => { reject(new Error("private read failure")); });
  expect(screen.queryAllByText("$999,999,999,999,999.0001")).toHaveLength(0);
  expect(document.body.textContent).not.toContain("private read failure");
  const clear = screen.getByRole("button", { name: "Clear filters" }); clear.focus();
  fireEvent.click(clear); await act(async () => {});
  expect(document.activeElement).toBe(clear);
  expect(screen.getAllByText("$999,999,999,999,999.0001")).toHaveLength(2);
});

test("Apply and Clear announce the read cooldown without losing focus or discarding editable filters", async () => {
  vi.useFakeTimers();
  try {
    let unavailable = true;
    control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
      if (options.path.includes("categories?")) return { categories: [] };
      if (options.path.includes("payment-methods?")) return { payment_methods: [] };
      if (unavailable) { unavailable = false; throw new ApiFailure("unavailable", 503, "transaction_unavailable", 30); }
      return { transactions: [row], next_cursor: null };
    });
    mount(); await act(async () => {});
    const failed = workspace.state.history;
    const applied = workspace.state.historyFilters;
    const before = paths().length;
    const apply = screen.getByRole("button", { name: "Apply filters" });
    const clear = screen.getByRole("button", { name: "Clear filters" });
    expect(apply.getAttribute("aria-disabled")).toBe("true");
    expect(clear.getAttribute("aria-disabled")).toBe("true");
    fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-10-01" } });
    for (const button of [apply, clear]) {
      button.focus(); fireEvent.click(button); await act(async () => {});
      expect(document.activeElement).toBe(button);
    }
    expect((screen.getByLabelText("From date") as HTMLInputElement).value).toBe("2026-10-01");
    expect(paths()).toHaveLength(before);
    expect(workspace.state.history).toBe(failed);
    expect(workspace.state.historyFilters).toBe(applied);
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
    expect(apply.getAttribute("aria-disabled")).toBe("false");
    expect(clear.getAttribute("aria-disabled")).toBe("false");
    fireEvent.click(apply); await act(async () => {});
    expect(paths()).toHaveLength(before + 1);
    expect(Object.fromEntries(new URLSearchParams(paths().at(-1)!.split("?")[1]))).toEqual({ status: "all", limit: "50", date_from: "2026-10-01" });
    expect(workspace.state.historyPage).toBe(0);
  } finally { vi.useRealTimers(); }
});
