import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import { BarList } from "../../components/ui/bar-list";

afterEach(cleanup);

test("ordered list keeps direct exact labels, metadata, secondary detail and decorative meters", () => {
  render(
    <BarList
      label="USD category cash flow"
      currency="USD"
      items={[
        {
          id: "b",
          label: (
            <>
              <span>Unclassified</span>
              <span>Inactive</span>
            </>
          ),
          amount: "0.0002",
          detail: <span>Net +$1.0001</span>,
        },
        { id: "a", label: "<img src=x>", amount: "0.0001" },
        { id: "c", label: "Zero", amount: "0.0000" },
      ]}
    />,
  );
  const rows = within(screen.getByRole("list", { name: "USD category cash flow" })).getAllByRole(
    "listitem",
  );
  expect(rows.map((row) => row.textContent)).toEqual([
    "UnclassifiedInactiveOut$0.0002Net +$1.0001",
    "<img src=x>Out$0.0001",
    "ZeroOut$0.00",
  ]);
  expect(rows.map((row) => row.querySelector("meter")?.value)).toEqual([10000, 5000, 0]);
  for (const row of rows) {
    expect(row.querySelectorAll("meter")).toHaveLength(1);
    expect(row.querySelector("meter")?.getAttribute("aria-hidden")).toBe("true");
    expect(row.querySelector("meter")?.min).toBe(0);
    expect(row.querySelector("meter")?.max).toBe(10000);
  }
  expect(document.querySelector("img")).toBeNull();
});

test("34-digit extremes retain the tiny direct label even when its visual quotient is zero", () => {
  render(
    <BarList
      label="Large values"
      currency="USD"
      items={[
        { id: "max", label: "Largest", amount: "9999999999999999999999999999999999.9999" },
        { id: "tiny", label: "Tiny", amount: "0.0001" },
      ]}
    />,
  );
  expect(screen.getByText("$9,999,999,999,999,999,999,999,999,999,999,999.9999")).toBeTruthy();
  expect(screen.getByText("$0.0001")).toBeTruthy();
  expect([...document.querySelectorAll("meter")].map((meter) => meter.value)).toEqual([10000, 0]);
});

test("zero-only and empty lists render without inventing data", () => {
  const { rerender } = render(
    <BarList
      label="Zero values"
      currency="EUR"
      items={[{ id: "zero", label: "Zero", amount: "0.0000" }]}
    />,
  );
  expect(screen.getByText("€0.00")).toBeTruthy();
  expect(document.querySelector("meter")?.value).toBe(0);
  rerender(<BarList label="Zero values" currency="EUR" items={[]} />);
  expect(screen.queryAllByRole("listitem")).toHaveLength(0);
  expect(document.querySelector("meter")).toBeNull();
});
