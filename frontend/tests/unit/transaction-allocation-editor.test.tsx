import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { AllocationEditor, describeBalance } from "../../features/transactions/allocation-editor";
import { newDraft, type Draft } from "../../features/transactions/draft";
const id = "00000000-0000-4000-8000-000000000001";
const fallback = "00000000-0000-4000-8000-000000000002";
const category = {
  id,
  name: "Ordinary",
  direction_scope: "both" as const,
  is_active: true,
  is_system: false,
  sort_order: 0,
  created_at: "2026-10-08T00:00:00Z",
  updated_at: "2026-10-08T00:00:00Z",
};
const categories = [category, { ...category, id: fallback, name: "Unclassified", is_system: true }];
let last!: Draft;
function Harness({ initial }: { initial: Draft }) {
  const [draft, setDraft] = useState(initial);
  const [announcement, announce] = useState("");
  return (
    <AllocationEditor
      draft={draft}
      categories={{ tag: "ready", data: categories }}
      onChange={(next) => {
        last = next;
        setDraft(next);
      }}
      onRetry={() => {}}
      announcement={announcement}
      onAnnounce={(next) => announce(describeBalance(next))}
    />
  );
}
function draft(amount = "1"): Draft {
  return {
    ...newDraft({ id, name: "Ledger", role: "owner", base_currency: "USD", timezone: "UTC" }),
    fields: {
      ...newDraft({ id, name: "Ledger", role: "owner", base_currency: "USD", timezone: "UTC" })
        .fields,
      amount,
    },
  };
}
beforeEach(() => {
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
afterEach(cleanup);
test("single explicit selection assigns full exact amount; Split preserves it and row add/remove focuses", () => {
  render(<Harness initial={draft()} />);
  fireEvent.change(screen.getByLabelText("Category"), { target: { value: id } });
  expect(last.rows.length === 1 && last.rows[0].amount === "1.0000").toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Split" }));
  expect(last.rows[0].amount === "1.0000").toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Add split" }));
  expect(
    last.rows.length === 2 && document.activeElement === screen.getByLabelText("Category 2"),
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Remove allocation 2" }));
  expect(
    last.rows.length === 1 && document.activeElement === screen.getByLabelText("Category 1"),
  ).toBe(true);
});
test("fallback assignment is explicit, preserves ordinary rows and increases existing fallback exactly", () => {
  const initial = draft();
  initial.mode = "split";
  initial.rows = [
    { key: "one", category_id: id, amount: "0.1" },
    { key: "two", category_id: fallback, amount: "0.2" },
  ];
  render(<Harness initial={initial} />);
  expect(screen.getAllByRole("status")).toHaveLength(1);
  expect(screen.getByRole("status").textContent).toBe("Allocated $0.30 of $1.00 · $0.70 left");
  fireEvent.click(screen.getByRole("button", { name: "Assign remainder to Unclassified" }));
  expect(
    last.rows.length === 2 &&
      last.rows[0].amount === "0.1" &&
      last.rows[1].amount === "0.9000" &&
      screen.getByRole("status").textContent?.includes("Balanced"),
  ).toBe(true);
});
test("one live split balance updates exact amounts while typing, including sub-cent overages", () => {
  const initial = draft("54.75");
  initial.mode = "split";
  initial.rows = [{ key: "one", category_id: id, amount: "40" }];
  render(<Harness initial={initial} />);
  const status = screen.getByRole("status");
  expect(status.textContent).toBe("Allocated $40.00 of $54.75 · $14.75 left");
  const amount = screen.getByLabelText("Allocation amount 1");
  fireEvent.change(amount, { target: { value: "54.75" } });
  expect(status.textContent).toBe("Balanced");
  fireEvent.change(amount, { target: { value: "54.7501" } });
  expect(status.textContent).toBe("Allocated $54.7501 of $54.75 · $0.0001 over");
  fireEvent.change(amount, { target: { value: "." } });
  expect(status.textContent).toBe("Complete the allocation amounts to calculate the balance.");
  expect(screen.getAllByRole("status")).toHaveLength(1);
});
test("balance presentation preserves the maximum exact magnitude and tolerates an unfinished currency", () => {
  const initial = draft("999999999999999.9999");
  initial.rows = [{ key: "one", category_id: id, amount: "999999999999999.9998" }];
  expect(describeBalance(initial)).toBe(
    "Allocated $999,999,999,999,999.9998 of $999,999,999,999,999.9999 · $0.0001 left",
  );
  initial.fields.currency = "U";
  expect(describeBalance(initial)).toBe(
    "Allocated 999999999999999.9998 of 999999999999999.9999 · 0.0001 left",
  );
});
test("split replacement and zero clearing require deliberate confirmation", async () => {
  const initial = draft("0");
  initial.mode = "split";
  initial.rows = [
    { key: "one", category_id: id, amount: "0.1" },
    { key: "two", category_id: fallback, amount: "0.2" },
  ];
  render(<Harness initial={initial} />);
  fireEvent.click(screen.getByRole("button", { name: "Clear allocations for zero amount" }));
  expect(screen.getByRole("dialog") !== null).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.getAllByRole("combobox").length === 2).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Remove split" }));
  fireEvent.click(screen.getByRole("button", { name: "Discard allocations" }));
  await vi.waitFor(() => expect(last.mode === "single" && last.rows.length === 0).toBe(true));
});
test("hundred-row limit prevents additions while preserving every row", () => {
  const initial = draft();
  initial.mode = "split";
  initial.rows = Array.from({ length: 100 }, (_, n) => ({
    key: String(n),
    category_id: id,
    amount: "0.01",
  }));
  render(<Harness initial={initial} />);
  expect(
    (screen.getByRole("button", { name: "Add split" }) as HTMLButtonElement).disabled &&
      screen.getAllByRole("combobox").length === 100,
  ).toBe(true);
});

test("proposal allocation hint is described without losing the existing error or retry", () => {
  render(
    <AllocationEditor
      draft={draft()}
      categories={{ tag: "failed" }}
      onChange={() => {}}
      onRetry={() => {}}
      announcement=""
      onAnnounce={() => {}}
      error
      hint="Unmatched money was kept as Unclassified."
    />,
  );
  const control = screen.getByRole("group", { name: "Allocations" });
  const described = control
    .getAttribute("aria-describedby")!
    .split(" ")
    .map((id) => document.getElementById(id)?.textContent)
    .join(" ");
  expect(described).toContain("Unmatched money was kept as Unclassified.");
  expect(described).toContain("They must exactly equal the total.");
  expect(screen.getByRole("button", { name: "Retry Categories" })).toBeTruthy();
});
