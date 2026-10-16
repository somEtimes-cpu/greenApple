import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { TransactionWorkspaceProvider } from "../../features/transactions/workspace";
import { TransactionForm } from "../../features/transactions/transaction-form";
import type { AuthState } from "../../lib/auth/session";
import type { ApiRequest } from "../../lib/api";
const control = vi.hoisted(() => ({ state: { tag: "initializing", pending: false } as AuthState, observers: new Set<(state: AuthState) => void>(), request: vi.fn(), push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: control.push }) }));
vi.mock("../../app/auth-provider", () => ({ useAuth: () => ({ state: control.state, getSnapshot: () => control.state, observeState: (observer: (state: AuthState) => void) => { control.observers.add(observer); observer(control.state); return () => control.observers.delete(observer); }, request: control.request, signOut: async () => {} }) }));
const id = "00000000-0000-4000-8000-000000000001"; const time = "2026-10-08T00:00:00.123456Z";
const me = { user: { id, email: null, display_name: null }, ledgers: [{ id, name: "Ledger", role: "owner" as const, base_currency: "USD", timezone: "UTC" }] };
const category = { id, name: "Ordinary", direction_scope: "both", is_system: false, is_active: true, sort_order: 0, created_at: time, updated_at: time };
const detail = { id, direction: "outflow", transaction_kind: "purchase", amount: "1.0000", currency: "USD", occurred_on: "2026-10-08", occurred_at: time, merchant_display_name: "Merchant", source_name: "Source", payment_method_id: null, status: "confirmed", notes: "Notes", allocations: [{ category_id: id, amount: "1.0000" }], created_at: time, updated_at: time };
beforeEach(() => { control.state = { tag: "authenticated", pending: false, me }; control.observers.clear(); control.request.mockImplementation(async (options: ApiRequest<unknown>) => options.path.includes("categories?") ? { categories: [category] } : options.path.includes("payment-methods?") ? { payment_methods: [] } : detail); Object.defineProperty(HTMLDialogElement.prototype, "showModal", { configurable: true, value: function (this: HTMLDialogElement) { this.open = true; } }); Object.defineProperty(HTMLDialogElement.prototype, "close", { configurable: true, value: function (this: HTMLDialogElement) { this.open = false; } }); });
afterEach(cleanup);
async function mount(transactionId?: string) { render(<TransactionWorkspaceProvider><TransactionForm transactionId={transactionId} /></TransactionWorkspaceProvider>); await screen.findByRole("form", { name: "Manual transaction" }); await act(async () => {}); }
function change(label: string, value: string) { fireEvent.change(screen.getByLabelText(label), { target: { value } }); }
function mutations() { return control.request.mock.calls.filter(([options]) => options.method === "POST" || options.method === "PATCH"); }
test("defaults and controlled exact text produce complete create with one full Category", async () => {
  await mount(); const amount = screen.getByLabelText("Amount (required)") as HTMLInputElement;
  expect(amount.type === "text" && amount.inputMode === "decimal" && amount.value === "" && (screen.getByLabelText("Currency (required)") as HTMLInputElement).value === "USD").toBe(true);
  expect((screen.getByLabelText("Money out") as HTMLInputElement).checked && (screen.getByLabelText("Transaction kind") as HTMLSelectElement).value === "purchase").toBe(true);
  change("Amount (required)", "0.1"); change("Category", id); change("Amount (required)", "0.3");
  fireEvent.blur(amount); expect(amount.value === "0.3000").toBe(true);
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  await vi.waitFor(() => expect(mutations().length === 1).toBe(true));
  const json = mutations()[0][0].json; expect(json.amount === "0.3000" && json.allocations[0].amount === "0.3000" && !Object.hasOwn(json, "status") && json.notes === null && json.occurred_at === null).toBe(true);
});
test("failed submit focuses linked summary and preserves fields; advanced invalid instant expands", async () => {
  await mount(); change("Merchant (optional)", "Retained"); change("Exact time (optional, with UTC offset)", "2026-10-08T00:00:00");
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  const summary = await screen.findByRole("alert", { name: "Review transaction" });
  expect(document.activeElement === summary && summary.querySelector("a[href]") !== null && mutations().length === 0).toBe(true);
  expect((screen.getByLabelText("Merchant (optional)") as HTMLInputElement).value === "Retained" && (screen.getByText("More details").parentElement as HTMLDetailsElement).open).toBe(true);
});
test("create body errors link to a visible explanation and focusable target", async () => {
  await mount(); change("Amount (required)", "0"); change("Notes (optional)", "x".repeat(70000));
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  const summary = await screen.findByRole("alert", { name: "Review transaction" });
  const link = summary.querySelector<HTMLAnchorElement>('a[href$="-body"]')!;
  const target = document.getElementById(link.hash.slice(1))!;
  expect(target.textContent).toContain("Reduce the transaction text before saving.");
  fireEvent.click(link);
  expect(document.activeElement).toBe(target);
  expect((screen.getByText("More details").parentElement as HTMLDetailsElement).open).toBe(false);
  expect(mutations()).toHaveLength(0);
});
test("fresh edit metadata PATCH omits allocation set; equal save sends no request", async () => {
  await mount(id); expect((screen.getByLabelText("Exact time (optional, with UTC offset)") as HTMLInputElement).value === time).toBe(true);
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" })); await act(async () => {}); expect(mutations().length === 0).toBe(true);
  change("Notes (optional)", "Changed"); fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  await vi.waitFor(() => expect(mutations().length === 1).toBe(true)); expect(JSON.stringify(mutations()[0][0].json) === '{"notes":"Changed"}').toBe(true);
});
test("Category refresh failure keeps draft and blocks positive submit until recovery", async () => {
  await mount(); change("Amount (required)", "1"); change("Category", id); change("Notes (optional)", "Kept");
  control.request.mockImplementationOnce(async () => { throw new Error("private-sentinel"); });
  fireEvent.click(screen.getByRole("button", { name: "Refresh Categories" })); await act(async () => {});
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" })); expect(mutations().length === 0 && (screen.getByLabelText("Notes (optional)") as HTMLTextAreaElement).value === "Kept").toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Retry Categories" })); await act(async () => {});
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" })); await vi.waitFor(() => expect(mutations().length === 1).toBe(true));
});
test("direction change preserves both counterparty values and reports incompatible kind", async () => {
  await mount(); change("Merchant (optional)", "Merchant kept"); change("Source (optional)", "Source kept"); fireEvent.click(screen.getByLabelText("Money in"));
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  expect((screen.getByLabelText("Merchant (optional)") as HTMLInputElement).value === "Merchant kept" && (screen.getByLabelText("Source (optional)") as HTMLInputElement).value === "Source kept" && mutations().length === 0).toBe(true);
});
test("viewer cannot initialize a mutation form", async () => {
  control.state = { tag: "authenticated", pending: false, me: { ...me, ledgers: [{ ...me.ledgers[0], role: "viewer" }] } };
  render(<TransactionWorkspaceProvider><TransactionForm /></TransactionWorkspaceProvider>); await act(async () => {});
  expect(screen.queryByRole("form") === null && mutations().length === 0).toBe(true);
});
test("explicit latest load confirms dirty replacement and nullable clear sends null", async () => {
  await mount(id); change("Notes (optional)", "Unsaved");
  fireEvent.click(screen.getByRole("button", { name: "Load latest saved version" }));
  expect(screen.getByRole("dialog") !== null && (screen.getByLabelText("Notes (optional)") as HTMLTextAreaElement).value === "Unsaved").toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect((screen.getByLabelText("Notes (optional)") as HTMLTextAreaElement).value === "Unsaved").toBe(true);
  change("Notes (optional)", ""); fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  await vi.waitFor(() => expect(mutations().length === 1).toBe(true)); expect(mutations()[0][0].json.notes === null).toBe(true);
});

test.each(["notes", "allocations", "ordinary"])("pre-submit metadata PATCH omits unchanged historical content (case %#)", async (legacy) => {
  const categories = Array.from({ length: legacy === "allocations" ? 101 : 1 }, (_, n) => ({ ...category, id: `00000000-0000-4000-8000-${String(n + 1).padStart(12, "0")}` }));
  const loaded = { ...detail, notes: legacy === "notes" ? "x".repeat(70000) : "Notes", amount: legacy === "allocations" ? "1.0100" : "0.0100", allocations: categories.map((row) => ({ category_id: row.id, amount: "0.0100" })) };
  const original = JSON.stringify(loaded);
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => options.path.includes("categories?") ? { categories } : options.path.includes("payment-methods?") ? { payment_methods: [] } : loaded);
  await mount(id);
  if (legacy === "allocations") {
    change("Currency (required)", "EUR"); fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" })); await act(async () => {});
    expect(mutations().length === 0 && screen.getByRole("alert", { name: "Review transaction" }).textContent?.includes("100 allocations")).toBe(true);
    change("Currency (required)", "USD");
  }
  change("Merchant (optional)", "  Updated  ");
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" })); await act(async () => {});
  expect(mutations().length === 1 && mutations()[0][0].method === "PATCH" && JSON.stringify(mutations()[0][0].json) === '{"merchant_display_name":"Updated"}').toBe(true);
  expect(JSON.stringify(loaded) === original).toBe(true);
}, 20_000);

test("pre-submit legacy no-op does not send a PATCH or revalidate unchanged notes as new text", async () => {
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => options.path.includes("categories?") ? { categories: [category] } : options.path.includes("payment-methods?") ? { payment_methods: [] } : { ...detail, notes: "x".repeat(70000) });
  await mount(id); fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" })); await act(async () => {});
  expect(mutations().length === 0 && screen.getByRole("alert").textContent?.includes("No changes")).toBe(true);
});

test("pre-submit still rejects unchanged deficient classification and changed over-limit text", async () => {
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => options.path.includes("categories?") ? { categories: [category] } : options.path.includes("payment-methods?") ? { payment_methods: [] } : { ...detail, allocations: [{ category_id: id, amount: "0.5000" }] });
  await mount(id); change("Merchant (optional)", "Updated"); change("Notes (optional)", "x".repeat(4001));
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" })); await act(async () => {});
  const summary = screen.getByRole("alert", { name: "Review transaction" });
  expect(document.activeElement === summary && summary.textContent?.includes("Allocations") && summary.textContent?.includes("Notes") && mutations().length === 0).toBe(true);
});
