import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { TransactionWorkspaceProvider } from "../../features/transactions/workspace";
import { TransactionHistory } from "../../features/transactions/history";
import type { ApiRequest } from "../../lib/api";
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
function mount() { render(<TransactionWorkspaceProvider><TransactionHistory /></TransactionWorkspaceProvider>); }
function paths() { return control.request.mock.calls.filter(([options]) => options.path.includes("transactions?")).map(([options]) => options.path); }
test("actual Summary money, void and transfer are readable without fabricated allocation or HTML", async () => {
  mount(); await screen.findAllByText("USD 999999999999999.0001");
  expect(screen.getAllByText("Voided").length > 0 && screen.getAllByText("Transfer").length > 0 && document.querySelector("script") === null && screen.queryByText("Balanced") === null).toBe(true);
  expect(paths()[0].endsWith("status=all&limit=50") && screen.getByRole("link", { name: "New transaction" }) !== null).toBe(true);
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
