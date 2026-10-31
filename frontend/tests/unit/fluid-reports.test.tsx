import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { MonthSwitcher } from "../../components/ui/month-switcher";
import { BarList } from "../../components/ui/bar-list";
import { purgeRollingMoney } from "../../components/ui/rolling-money";
import { moneyRollTiming, springLinear, springSettle, springs } from "../../lib/motion";

const animate = vi.fn();
let reduce = false;
const listeners = new Set<() => void>();
beforeEach(() => {
  reduce = false;
  vi.stubGlobal("matchMedia", () => ({
    get matches() {
      return reduce;
    },
    addEventListener: (_: string, listener: () => void) => listeners.add(listener),
    removeEventListener: (_: string, listener: () => void) => listeners.delete(listener),
  }));
  animate.mockReset().mockImplementation(() => ({ cancel: vi.fn() }));
  Object.defineProperty(Element.prototype, "animate", { configurable: true, value: animate });
});
afterEach(() => {
  cleanup();
  purgeRollingMoney();
  listeners.clear();
  Reflect.deleteProperty(Element.prototype, "animate");
  vi.unstubAllGlobals();
});
function month(value: string) {
  return (
    <MonthSwitcher
      id="report-month"
      value={value}
      error={null}
      blocked={false}
      onChange={() => {}}
    />
  );
}
test.each([
  ["2026-08", "left", -40],
  ["2026-10", "right", 40],
  ["2020-01", "left", -40],
  ["2030-01", "right", 40],
] as const)(
  "native month label enters %s from %s and the previous label exits oppositely",
  (next, direction, offset) => {
    const view = render(month("2026-09"));
    expect(animate).not.toHaveBeenCalled();
    view.rerender(month(next));
    expect(document.querySelector(".month-label")?.getAttribute("data-direction")).toBe(direction);
    expect(animate.mock.calls.map(([frames]) => frames)).toEqual([
      [
        { transform: `translateX(${offset}%)`, opacity: 0 },
        { transform: "translateX(0)", opacity: 1 },
      ],
      [
        { transform: "translateX(0)", opacity: 1 },
        { transform: `translateX(${-offset}%)`, opacity: 0 },
      ],
    ]);
    expect(animate.mock.calls[0][1]).toEqual({
      duration: springSettle(springs.snappy) * 1000,
      easing: springLinear(springs.snappy),
    });
    expect(document.querySelector(".month-label > span")?.textContent).toBe("September 2026");
    expect((screen.getByLabelText("Month") as HTMLInputElement).value).toBe(next);
    view.rerender(month(next));
    expect(animate).toHaveBeenCalledTimes(2);
    view.unmount();
    expect(animate.mock.results.every(({ value }) => value.cancel.mock.calls.length === 1)).toBe(
      true,
    );
  },
);

test("invalid and reduced-motion month changes are immediate; enabling reduce cancels active label motion", () => {
  const view = render(month("2026-09"));
  view.rerender(month(""));
  view.rerender(month("2026-09"));
  expect(animate).not.toHaveBeenCalled();
  view.rerender(month("2026-10"));
  reduce = true;
  listeners.forEach((listener) => listener());
  expect(animate.mock.results.every(({ value }) => value.cancel.mock.calls.length === 1)).toBe(
    true,
  );
  animate.mockClear();
  view.rerender(month("2026-11"));
  expect(animate).not.toHaveBeenCalled();
  expect((screen.getByLabelText("Month") as HTMLInputElement).value).toBe("2026-11");
});

function bars(amounts: string[], previousValues = new Map<string, number>()) {
  return (
    <BarList
      label="USD category cash flow"
      currency="USD"
      previousValues={previousValues}
      items={amounts.map((amount, i) => ({ id: String(i), label: `Category ${i}`, amount }))}
    />
  );
}
test("bars remount from exact prior BigInt quotients, with gentle scale-only motion staggered 30ms", () => {
  const memory = new Map<string, number>();
  render(bars(["0.0500", "0.1501", "0.1000"], memory)).unmount();
  expect(animate).not.toHaveBeenCalled();
  render(bars(["0.2000", "0.1000", "0.0500"], memory));
  const calls = animate.mock.calls.filter(([frames]) => frames[0].transform.startsWith("scaleX"));
  expect(calls.map(([frames]) => frames)).toEqual([
    [{ transform: "scaleX(0.3331)" }, { transform: "scaleX(1)" }],
    [{ transform: "scaleX(1)" }, { transform: "scaleX(0.5)" }],
    [{ transform: "scaleX(0.6662)" }, { transform: "scaleX(0.25)" }],
  ]);
  expect(calls.map(([, options]) => options)).toEqual(
    [0, 30, 60].map((delay) => ({ ...moneyRollTiming, delay, fill: "backwards" })),
  );
  expect(
    [...document.querySelectorAll<HTMLElement>(".bar-list-fill")].map(
      (fill) => fill.style.transform,
    ),
  ).toEqual(["scaleX(1)", "scaleX(0.5)", "scaleX(0.25)"]);
  expect([...document.querySelectorAll("meter")].map((meter) => meter.value)).toEqual([
    10000, 5000, 2500,
  ]);
  const out = screen.getByRole("img", { name: "$0.20" });
  expect(out).toBeTruthy();
});

test("bar and amount updates finish immediately under reduce, including tiny and 34-digit values", () => {
  const memory = new Map<string, number>();
  const view = render(bars(["0.0500", "0.1501"], memory));
  view.rerender(bars(["0.2000", "0.1000"], memory));
  reduce = true;
  listeners.forEach((listener) => listener());
  expect(animate.mock.results.every(({ value }) => value.cancel.mock.calls.length > 0)).toBe(true);
  animate.mockClear();
  view.rerender(bars(["0.0001", "9999999999999999999999999999999999.9999"], memory));
  expect(animate).not.toHaveBeenCalled();
  expect(
    [...document.querySelectorAll<HTMLElement>(".bar-list-fill")].map(
      (fill) => fill.style.transform,
    ),
  ).toEqual(["scaleX(0)", "scaleX(1)"]);
  expect(screen.getByRole("img", { name: "$0.0001" })).toBeTruthy();
  expect(
    screen.getByRole("img", { name: "$9,999,999,999,999,999,999,999,999,999,999,999.9999" }),
  ).toBeTruthy();
});
