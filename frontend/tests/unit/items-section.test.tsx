import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ItemsSection } from "../../features/transactions/items-section";
import { fallback } from "../e2e/proposal-support";

afterEach(cleanup);
beforeEach(() => {
  // jsdom has no modal dialogs.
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
const categories = [
  { ...fallback, id: "00000000-0000-4000-8000-000000000011", name: "Ordinary", is_system: false },
  fallback,
];
const items = [
  {
    item_order: 0,
    raw_description: "Synthetic eggs",
    total_amount: "3.1250",
    category_id: categories[0].id,
    user_confirmed: false,
  },
];
test("items start collapsed, show exact amounts, and only explicit actions confirm", () => {
  const change = vi.fn();
  const all = vi.fn();
  render(
    <ItemsSection
      items={items}
      currency="USD"
      categories={{ tag: "ready", data: categories }}
      disabled={false}
      onChange={change}
      onConfirmAll={all}
    />,
  );
  const disclosure = screen.getByText("Items (1)").closest("details")!;
  expect(disclosure.open).toBe(false);
  expect(change).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("Items (1)"));
  expect(screen.getByText("$3.125")).toBeTruthy();
  const select = screen.getByLabelText("Item 1: Synthetic eggs. Category");
  expect((select as HTMLSelectElement).value).toBe(categories[0].id);
  fireEvent.change(select, { target: { value: "" } });
  expect(change).toHaveBeenCalledWith(0, null);
  fireEvent.click(screen.getByRole("button", { name: "Mark all as correct" }));
  expect(all).toHaveBeenCalledOnce();
});
test("confirmed checks have text; item categories allow any active direction without allocation filtering", () => {
  render(
    <ItemsSection
      items={[{ ...items[0], user_confirmed: true }]}
      currency="USD"
      categories={{
        tag: "ready",
        data: [
          { ...categories[0], direction_scope: "inflow" },
          { ...categories[1], is_active: false },
        ],
      }}
      disabled={false}
      onChange={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByText("Items (1)"));
  expect(screen.getByText("Confirmed")).toBeTruthy();
  expect(screen.getByRole("option", { name: "Ordinary" })).toBeTruthy();
  expect(screen.queryByRole("option", { name: "Unclassified" })).toBeNull();
});
test("no category and the Unclassified category read as different choices", () => {
  render(
    <ItemsSection
      items={[{ ...items[0], category_id: null }]}
      currency="USD"
      categories={{ tag: "ready", data: categories }}
      disabled={false}
      onChange={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByText("Items (1)"));
  expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
    "No category",
    "Ordinary",
    "Unclassified",
  ]);
});
test("unknown values stay visible; unavailable suggestions cannot be marked correct", () => {
  render(
    <ItemsSection
      items={[{ ...items[0], total_amount: null }]}
      currency="USD"
      categories={{ tag: "ready", data: [] }}
      disabled={false}
      onChange={vi.fn()}
      onConfirmAll={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByText("Items (1)"));
  expect(screen.getByText("Amount unknown")).toBeTruthy();
  expect(
    (screen.getByRole("option", { name: "Category unavailable" }) as HTMLOptionElement).disabled,
  ).toBe(true);
  expect(
    (screen.getByRole("button", { name: "Mark all as correct" }) as HTMLButtonElement).disabled,
  ).toBe(true);
});
test("empty items render nothing and read-only items cannot change", () => {
  const view = render(
    <ItemsSection
      items={[]}
      currency="USD"
      categories={{ tag: "loading" }}
      disabled
      onChange={vi.fn()}
    />,
  );
  expect(view.container.textContent).toBe("");
  view.rerender(
    <ItemsSection
      items={items}
      currency="USD"
      categories={{ tag: "ready", data: categories }}
      disabled
      onChange={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByText("Items (1)"));
  expect((within(view.container).getByRole("combobox") as HTMLSelectElement).disabled).toBe(true);
});
test("without onChange the items are listed read-only with their categories", () => {
  render(
    <ItemsSection
      items={[
        ...items,
        { ...items[0], item_order: 1, raw_description: "Synthetic bread", category_id: null },
      ]}
      currency="USD"
      categories={{ tag: "ready", data: categories }}
      disabled
      note="Change item categories on the transaction page."
    />,
  );
  const list = screen.getByRole("list", { name: "Transaction items" });
  expect(within(list).queryAllByRole("combobox")).toHaveLength(0);
  expect(within(list).getByText("Ordinary")).toBeTruthy();
  expect(within(list).getByText("No category")).toBeTruthy();
  expect(screen.getByText("Change item categories on the transaction page.")).toBeTruthy();
});
test("items show the readable name when there is one, else the receipt text", () => {
  render(
    <ItemsSection
      items={[
        { ...items[0], raw_description: "WT RED ONIONS", display_name: "Red onions" },
        { ...items[0], item_order: 1, raw_description: "MISC 0042", display_name: null },
      ]}
      currency="USD"
      categories={{ tag: "ready", data: categories }}
      disabled={false}
      onChange={vi.fn()}
    />,
  );
  const list = screen.getByRole("list", { name: "Transaction items" });
  expect(within(list).getByText("Red onions")).toBeTruthy();
  expect(within(list).queryByText("WT RED ONIONS")).toBeNull();
  expect(within(list).getByText("MISC 0042")).toBeTruthy();
  expect(screen.getByLabelText("Item 1: Red onions. Category")).toBeTruthy();
});

test("an item is removed only after the person confirms", () => {
  const remove = vi.fn();
  render(
    <ItemsSection
      items={items}
      currency="USD"
      categories={{ tag: "ready", data: categories }}
      disabled={false}
      onChange={vi.fn()}
      onRemove={remove}
    />,
  );
  fireEvent.click(screen.getByText("Items (1)"));
  fireEvent.click(screen.getByRole("button", { name: "Remove Synthetic eggs" }));
  const dialog = screen.getByRole("dialog", { name: "Remove this item?" });
  expect(within(dialog).getByText(/The amount and categories stay as they are/)).toBeTruthy();
  fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(remove).not.toHaveBeenCalled();
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Remove Synthetic eggs" }));
  fireEvent.click(screen.getByRole("button", { name: "Remove item" }));
  expect(remove).toHaveBeenCalledExactlyOnceWith(0);
});
test("items can't be removed while disabled, read-only, or without a handler", () => {
  const { rerender } = render(
    <ItemsSection
      items={items}
      currency="USD"
      categories={{ tag: "ready", data: categories }}
      disabled
      onChange={vi.fn()}
      onRemove={vi.fn()}
    />,
  );
  expect(
    (
      screen.getByRole("button", {
        name: "Remove Synthetic eggs",
        hidden: true,
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  for (const props of [{ onChange: vi.fn() }, { onRemove: vi.fn() }]) {
    rerender(
      <ItemsSection
        items={items}
        currency="USD"
        categories={{ tag: "ready", data: categories }}
        disabled={false}
        {...props}
      />,
    );
    expect(screen.queryByRole("button", { name: /^Remove/, hidden: true })).toBeNull();
  }
});
