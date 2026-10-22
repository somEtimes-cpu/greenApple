import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { InstrumentPanel } from "../../components/ui/instrument-panel";

afterEach(() => {
  cleanup();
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

test("replacing readouts and unmounting cancel pending count-up frames", () => {
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  const frames = new Map<number, FrameRequestCallback>();
  let next = 0;
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    frames.set(++next, callback);
    return next;
  });
  vi.stubGlobal("cancelAnimationFrame", (id: number) => frames.delete(id));
  const { rerender, unmount } = render(
    <InstrumentPanel
      label="Summary"
      readouts={[{ label: "Net", amount: "1.0000", currency: "USD" }]}
    />,
  );
  const oldFrame = next;
  expect(frames.size).toBe(1);
  rerender(
    <InstrumentPanel
      label="Summary"
      readouts={[{ label: "Net", amount: "2.0000", currency: "EUR" }]}
    />,
  );
  expect(frames.has(oldFrame)).toBe(false);
  expect(frames.size).toBe(1);
  unmount();
  expect(frames.size).toBe(0);
});
