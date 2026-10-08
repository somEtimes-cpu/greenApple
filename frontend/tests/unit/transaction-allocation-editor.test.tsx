import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { AllocationEditor, describeBalance } from "../../features/transactions/allocation-editor";
import { newDraft, type Draft } from "../../features/transactions/draft";
const id = "00000000-0000-4000-8000-000000000001"; const fallback = "00000000-0000-4000-8000-000000000002";
const category = { id, name: "Ordinary", direction_scope: "both" as const, is_active: true, is_system: false, sort_order: 0, created_at: "2026-10-08T00:00:00Z", updated_at: "2026-10-08T00:00:00Z" };
const categories = [category, { ...category, id: fallback, name: "Unclassified", is_system: true }];
let last!: Draft;
function Harness({ initial }: { initial: Draft }) {
  const [draft, setDraft] = useState(initial); const [announcement, announce] = useState("");
  return <AllocationEditor draft={draft} categories={{ tag: "ready", data: categories }} onChange={(next) => { last = next; setDraft(next); }} onRetry={() => {}} announcement={announcement} onAnnounce={(next) => announce(describeBalance(next))} />;
}
function draft(amount = "1"): Draft { return { ...newDraft({ id, name: "Ledger", role: "owner", base_currency: "USD", timezone: "UTC" }), fields: { ...newDraft({ id, name: "Ledger", role: "owner", base_currency: "USD", timezone: "UTC" }).fields, amount } }; }
beforeEach(() => { Object.defineProperty(HTMLDialogElement.prototype, "showModal", { configurable: true, value: function (this: HTMLDialogElement) { this.open = true; } }); Object.defineProperty(HTMLDialogElement.prototype, "close", { configurable: true, value: function (this: HTMLDialogElement) { this.open = false; } }); });
afterEach(cleanup);
test("single explicit selection assigns full exact amount; Split preserves it and row add/remove focuses", () => {
  render(<Harness initial={draft()} />);
  fireEvent.change(screen.getByLabelText("One category — full amount"), { target: { value: id } });
  expect(last.rows.length === 1 && last.rows[0].amount === "1.0000").toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Split allocations" })); expect(last.rows[0].amount === "1.0000").toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Add split" }));
  expect(last.rows.length === 2 && document.activeElement === screen.getByLabelText("Category 2")).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Remove allocation 2" }));
  expect(last.rows.length === 1 && document.activeElement === screen.getByLabelText("Category 1")).toBe(true);
});
test("fallback assignment is explicit, preserves ordinary rows and increases existing fallback exactly", () => {
  const initial = draft(); initial.mode = "split"; initial.rows = [{ key: "one", category_id: id, amount: "0.1" }, { key: "two", category_id: fallback, amount: "0.2" }];
  render(<Harness initial={initial} />); expect(screen.getByText("Remaining USD 0.7000") !== null).toBe(true);
  expect(screen.getByRole("status").textContent === "").toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Assign remainder to Unclassified" }));
  expect(last.rows.length === 2 && last.rows[0].amount === "0.1" && last.rows[1].amount === "0.9000" && screen.getByRole("status").textContent?.includes("Balanced")).toBe(true);
});
test("split replacement and zero clearing require deliberate confirmation", async () => {
  const initial = draft("0"); initial.mode = "split"; initial.rows = [{ key: "one", category_id: id, amount: "0.1" }, { key: "two", category_id: fallback, amount: "0.2" }];
  render(<Harness initial={initial} />); fireEvent.click(screen.getByRole("button", { name: "Clear allocations for zero amount" }));
  expect(screen.getByRole("dialog") !== null).toBe(true); fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.getAllByRole("combobox").length === 2).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "One category — full amount" })); fireEvent.click(screen.getByRole("button", { name: "Discard allocations" }));
  await vi.waitFor(() => expect(last.mode === "single" && last.rows.length === 0).toBe(true));
});
test("hundred-row limit prevents additions while preserving every row", () => {
  const initial = draft(); initial.mode = "split"; initial.rows = Array.from({ length: 100 }, (_, n) => ({ key: String(n), category_id: id, amount: "0.01" }));
  render(<Harness initial={initial} />); expect((screen.getByRole("button", { name: "Add split" }) as HTMLButtonElement).disabled && screen.getAllByRole("combobox").length === 100).toBe(true);
});
