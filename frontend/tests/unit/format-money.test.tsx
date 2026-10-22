import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import { formatMoney, Money } from "../../components/ui/money";
import { isZeroMoney } from "../../components/ui/format-money";

afterEach(cleanup);

test.each(["0", "0.0000", "-0.0000", "000.00"])("exact zero check accepts %s", (amount) => {
  expect(isZeroMoney(amount)).toBe(true);
});
test.each(["0.0001", "-0.0001", "9999999999999999999999999999999999.9999", "", "invalid"])(
  "exact zero check rejects %s",
  (amount) => expect(isZeroMoney(amount)).toBe(false),
);

test.each([
  ["54.7500", "USD", "$54.75"],
  ["54.7525", "USD", "$54.7525"],
  ["0.0000", "USD", "$0.00"],
  ["1234567.8900", "USD", "$1,234,567.89"],
  [
    "9999999999999999999999999999999999.9999",
    "USD",
    "$9,999,999,999,999,999,999,999,999,999,999,999.9999",
  ],
  ["54.0000", "JPY", "¥54"],
  ["54.2500", "JPY", "¥54.25"],
  ["1.2000", "KWD", "KWD\u00a01.200"],
  ["-0.1501", "USD", "-$0.1501"],
  ["-2.0000", "EUR", "-€2.00"],
] as const)("formats %s %s exactly", (amount, currency, expected) => {
  expect(formatMoney(amount, currency, "en-US")).toBe(expected);
});

test("respects locale grouping, decimal separator and currency position", () => {
  expect(formatMoney("1234567.8900", "EUR", "de-DE")).toBe("1.234.567,89\u00a0€");
  expect(formatMoney("1234567.8900", "INR", "en-IN")).toBe("₹12,34,567.89");
  expect(formatMoney("54.7525", "USD", "ar-EG")).toContain("٥٤٫٧٥٢٥");
});

test.each([
  "",
  "NaN",
  "Infinity",
  "1e3",
  "1,234.00",
  " 54.75",
  "+54.75",
  ".25",
  "1.",
  "--1",
  "<script>",
])("rejects invalid Decimal text %s", (amount) => {
  expect(() => formatMoney(amount, "USD")).toThrow(RangeError);
});
test.each(["", "US", "USDD", "usd", "123"])("rejects invalid currency %s", (currency) => {
  expect(() => formatMoney("1", currency)).toThrow(RangeError);
});

test("inflows have a plus sign; outflows and transfers remain unsigned", () => {
  render(
    <>
      <Money amount="54.7500" currency="USD" direction="inflow" />
      <Money amount="54.7500" currency="USD" direction="outflow" />
      <Money amount="54.7500" currency="USD" />
    </>,
  );
  expect(screen.getByText("+$54.75").className).toContain("money-inflow");
  expect(screen.getAllByText("$54.75")).toHaveLength(2);
});

test("net cash flow keeps its stored sign", () => {
  render(
    <>
      <Money amount="0.8001" currency="USD" signed />
      <Money amount="-0.1501" currency="USD" signed />
    </>,
  );
  expect(screen.getByText("+$0.8001")).toBeTruthy();
  expect(screen.getByText("-$0.1501")).toBeTruthy();
});

test.each(["0", "0.0000", "-0.0000"])(
  "zero %s is unsigned, including signed Net and inflows",
  (amount) => {
    expect(formatMoney(amount, "USD", "en-US", true)).toBe("$0.00");
    render(
      <>
        <Money amount={amount} currency="USD" signed />
        <Money amount={amount} currency="USD" direction="inflow" />
      </>,
    );
    expect(screen.getAllByText("$0.00")).toHaveLength(2);
  },
);
