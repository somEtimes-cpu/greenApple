import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import {
  CategorySelector,
  PaymentMethodSelector,
} from "../../features/transactions/reference-selectors";
const id = "00000000-0000-4000-8000-000000000001";
const other = "00000000-0000-4000-8000-000000000002";
const category = {
  id,
  name: "Ordinary",
  direction_scope: "outflow" as const,
  is_active: true,
  is_system: false,
  sort_order: 0,
  created_at: "2026-10-08T00:00:00Z",
  updated_at: "2026-10-08T00:00:00Z",
};
const method = {
  id,
  type: "card" as const,
  nickname: "Cash",
  network: "Visa",
  last_four: "1234",
  institution: null,
  active: true,
  created_at: category.created_at,
  updated_at: category.updated_at,
};
afterEach(cleanup);
test("category retains incompatible/unknown selection without changing text; excludes duplicate IDs", () => {
  const change = vi.fn();
  const root = render(
    <CategorySelector
      id="category"
      label="Category"
      value={id}
      amount="1"
      direction="inflow"
      baseline={[]}
      load={{ tag: "ready", data: [category, { ...category, id: other, direction_scope: "both" }] }}
      excluded={[other]}
      onChange={change}
    />,
  );
  const select = screen.getByLabelText("Category") as HTMLSelectElement;
  expect(
    select.value === id &&
      select.textContent?.includes("Incompatible") &&
      !select.querySelector(`option[value="${other}"]`),
  ).toBe(true);
  root.rerender(
    <CategorySelector
      id="category"
      label="Category"
      value={id}
      amount="1"
      direction="inflow"
      baseline={[]}
      load={{ tag: "failed" }}
      onChange={change}
    />,
  );
  expect(
    select.value === id &&
      select.textContent?.includes("unavailable") &&
      change.mock.calls.length === 0,
  ).toBe(true);
});
test("inactive exact original Category is retained and independently identified", () => {
  render(
    <CategorySelector
      id="category"
      label="Category"
      value={id}
      amount="1"
      direction="outflow"
      baseline={[{ category_id: id, amount: "1.0000" }]}
      load={{ tag: "ready", data: [{ ...category, is_active: false }] }}
      onChange={() => {}}
    />,
  );
  expect(screen.getByLabelText("Category").textContent?.includes("Inactive — retained")).toBe(true);
});
test("payment options preserve distinct IDs, safe masked type and original inactive reference", () => {
  const change = vi.fn();
  render(
    <PaymentMethodSelector
      value={id}
      originalId={id}
      load={{
        tag: "ready",
        data: [
          { ...method, active: false },
          { ...method, id: other },
        ],
      }}
      onChange={change}
    />,
  );
  const select = screen.getByLabelText("Payment method") as HTMLSelectElement;
  expect(
    select.options.length === 3 &&
      select.textContent?.includes("Card") &&
      select.textContent?.includes("••1234") &&
      select.textContent?.includes("Inactive"),
  ).toBe(true);
  fireEvent.change(select, { target: { value: "" } });
  expect(change.mock.calls[0][0] === "").toBe(true);
});
test("failed and empty payment lookups differ and neither invents Cash", () => {
  const retry = vi.fn();
  const root = render(
    <PaymentMethodSelector
      value=""
      originalId={null}
      load={{ tag: "failed" }}
      onChange={() => {}}
      onRetry={retry}
    />,
  );
  expect(screen.getByText("Payment methods could not be loaded.") !== null).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Retry payment methods" }));
  expect(retry.mock.calls.length === 1).toBe(true);
  root.rerender(
    <PaymentMethodSelector
      value=""
      originalId={null}
      load={{ tag: "ready", data: [] }}
      onChange={() => {}}
    />,
  );
  expect(
    screen.getByText("No saved payment methods. You can save without one.") !== null &&
      (screen.getByLabelText("Payment method") as HTMLSelectElement).options.length === 1,
  ).toBe(true);
});

test("proposal payment hint remains described alongside failure recovery and validation", () => {
  render(
    <PaymentMethodSelector
      value=""
      originalId={null}
      load={{ tag: "failed" }}
      onChange={() => {}}
      error
      hint="Choose an available method or leave it blank."
    />,
  );
  const control = screen.getByLabelText("Payment method");
  const described = control
    .getAttribute("aria-describedby")!
    .split(" ")
    .map((id) => document.getElementById(id)?.textContent)
    .join(" ");
  expect(described).toContain("Choose an available method or leave it blank.");
  expect(described).toContain("Payment methods could not be loaded.");
  expect(described).toContain("Review the selected payment method.");
});
