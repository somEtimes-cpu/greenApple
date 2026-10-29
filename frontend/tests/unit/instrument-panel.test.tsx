import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { purgeRollingMoney } from "../../components/ui/rolling-money";
import { InstrumentPanel } from "../../components/ui/instrument-panel";

afterEach(() => {
  cleanup();
  purgeRollingMoney();
  Reflect.deleteProperty(Element.prototype, "animate");
  vi.unstubAllGlobals();
});

test("instrument exposes a labelled readout grid without a redundant tab stop in supplied order with optional glow", () => {
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  render(
    <InstrumentPanel
      label="September 2026 USD summary"
      readouts={[
        { label: "Money out", amount: "0.0000", currency: "USD" },
        { label: "Money in", amount: "1.0001", currency: "USD", signed: true },
        { label: "Net", amount: "-0.0001", currency: "USD", signed: true, tone: "glow" },
      ]}
    />,
  );
  const panel = screen.getByRole("region", { name: "September 2026 USD summary" });
  const list = within(panel).getByLabelText("September 2026 USD summary readouts");
  expect(list.tagName).toBe("DL");
  expect(list.tabIndex).toBe(-1);
  expect(
    within(list)
      .getAllByRole("term")
      .map((term) => term.textContent),
  ).toEqual(["Money out", "Money in", "Net"]);
  expect(
    within(list)
      .getAllByRole("definition")
      .map((value) => value.textContent),
  ).toEqual(["$0.00", "+$1.0001", "-$0.0001"]);
  expect(list.querySelectorAll(".instrument-glow")).toHaveLength(1);
  expect(within(list).getByText("Net").parentElement?.classList.contains("instrument-glow")).toBe(
    true,
  );
});

test.each([
  [
    "9999999999999999999999999999999999.9999",
    "+$9,999,999,999,999,999,999,999,999,999,999,999.9999",
  ],
  [
    "-9999999999999999999999999999999999.9999",
    "-$9,999,999,999,999,999,999,999,999,999,999,999.9999",
  ],
])("reduced motion renders exact 34-digit %s immediately", (amount, expected) => {
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  render(
    <InstrumentPanel
      label="Summary"
      readouts={[{ label: "Net", amount, currency: "USD", signed: true }]}
    />,
  );
  expect(screen.getByRole("definition").textContent).toBe(expected);
});

test("replacing readouts and unmounting cancel pending digit rolls", () => {
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  const cancel = vi.fn();
  const animate = vi.fn(() => ({ cancel }));
  Object.defineProperty(Element.prototype, "animate", { configurable: true, value: animate });
  const panel = (amount: string) => (
    <InstrumentPanel label="Summary" readouts={[{ label: "Net", amount, currency: "USD" }]} />
  );
  const { rerender, unmount } = render(panel("1.0000"));
  expect(animate).not.toHaveBeenCalled();
  rerender(panel("2.0000"));
  expect(animate).toHaveBeenCalledOnce();
  rerender(panel("3.0000"));
  expect(cancel).toHaveBeenCalledOnce();
  expect(animate).toHaveBeenCalledTimes(2);
  unmount();
  expect(cancel).toHaveBeenCalledTimes(2);
});
