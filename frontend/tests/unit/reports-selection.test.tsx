import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createExternalStore } from "../../lib/external-store";
import { ReportsView } from "../../features/reports/reports-view";
import type { WorkspaceScope, WorkspaceScopeSource } from "../../features/transactions/workspace";

const control = vi.hoisted(() => ({
  query: "",
  scope: null as unknown as WorkspaceScopeSource,
}));
vi.mock("next/navigation", () => ({
  // Next's query notification can lag behind the native history update.
  useSearchParams: () => new URLSearchParams(control.query),
}));
vi.mock("../../features/transactions/workspace", () => ({
  useWorkspaceScope: () => control.scope,
}));
vi.mock("../../features/reports/provider", () => ({
  useMonthlyReport: () => ({ state: { appliedMonth: "2026-09" } }),
}));
vi.mock("../../features/reports/monthly-report", () => ({
  MonthlyReportView: ({
    selectors,
    initialMonth,
    onMonthChange,
  }: {
    selectors?: ReactNode;
    initialMonth: string;
    onMonthChange: (month: string) => void;
  }) => (
    <>
      <h1>Monthly cash flow</h1>
      {selectors}
      <input
        aria-label="Month"
        value={initialMonth}
        onChange={(event) => onMonthChange(event.target.value)}
      />
    </>
  ),
}));
vi.mock("../../features/reports/range-report", () => ({
  RangeReport: ({ controls }: { controls?: (cooling: boolean) => ReactNode }) => controls?.(false),
}));

const initial = "/reports?view=cash-flow&period=month&month=2026-09";
beforeEach(() => {
  window.history.replaceState(null, "", initial);
  control.query = window.location.search;
  const scope = createExternalStore<WorkspaceScope>({
    tag: "ready",
    epoch: 1,
    userId: "user",
    ledgerId: "ledger",
    ledger: {
      id: "ledger",
      name: "Synthetic",
      timezone: "UTC",
      base_currency: "USD",
      role: "owner",
    },
  });
  control.scope = { ...scope, reject: vi.fn() };
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
function radio(name: string) {
  return screen.getByRole("radio", { name }) as HTMLInputElement;
}
function period() {
  return screen.getByRole("combobox", { name: "Period" }) as HTMLSelectElement;
}
function restore(url: string) {
  act(() => {
    window.history.replaceState(null, "", url);
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
}

test("report radios and period update immediately while Next navigation is pending", () => {
  const view = render(<ReportsView />);
  const personal = radio("Personal spending");
  personal.focus();
  fireEvent.click(personal);
  expect(personal.checked).toBe(true);
  expect(radio("Personal spending")).toBe(personal);
  expect(document.activeElement).toBe(personal);
  expect(control.query).toBe(new URL(initial, window.location.origin).search);

  const range = period();
  fireEvent.change(range, { target: { value: "6" } });
  expect(range.value).toBe("6");
  expect(period()).toBe(range);
  expect(window.location.search).toBe("?view=personal-spending&period=6&month=2026-09");

  control.query = window.location.search;
  view.rerender(<ReportsView />);
  expect(screen.getByRole("heading", { name: "Personal spending" })).toBeTruthy();
  expect(radio("Personal spending").checked).toBe(true);
  expect(document.activeElement).toBe(radio("Personal spending"));
  expect(period().value).toBe("6");

  fireEvent.click(radio("Cash flow"));
  expect(radio("Cash flow").checked).toBe(true);
  expect(period().value).toBe("6");
  fireEvent.change(period(), { target: { value: "month" } });
  control.query = window.location.search;
  view.rerender(<ReportsView />);
  expect(screen.getByRole("heading", { name: "Monthly cash flow" })).toBeTruthy();
});

test("rapid view, range and month choices survive delayed Next query notifications", () => {
  const view = render(<ReportsView />);
  fireEvent.click(radio("Personal spending"));
  const intermediate = window.location.search;
  fireEvent.change(period(), { target: { value: "12" } });
  fireEvent.change(screen.getByLabelText("Month"), { target: { value: "2026-08" } });
  const latest = "?view=personal-spending&period=12&month=2026-08";
  expect(window.location.search).toBe(latest);
  expect(period().value).toBe("12");

  control.query = intermediate;
  view.rerender(<ReportsView />);
  expect(radio("Personal spending").checked).toBe(true);
  expect(period().value).toBe("12");
  expect((screen.getByLabelText("Month") as HTMLInputElement).value).toBe("2026-08");
  expect(screen.getByRole("heading", { name: "Monthly cash flow" })).toBeTruthy();
  control.query = latest;
  view.rerender(<ReportsView />);
  expect(window.location.search).toBe(latest);
  expect(period().value).toBe("12");
  expect(screen.getByRole("heading", { name: "Personal spending" })).toBeTruthy();
});

test("Back and Forward restore selection even before Next publishes either query", () => {
  const view = render(<ReportsView />);
  const push = vi.spyOn(window.history, "pushState");
  fireEvent.click(radio("Personal spending"));
  fireEvent.change(period(), { target: { value: "3" } });
  const destination = window.location.href;
  expect(push).toHaveBeenCalledTimes(2);

  restore(initial);
  expect(radio("Cash flow").checked).toBe(true);
  expect(period().value).toBe("month");
  expect(screen.getByRole("heading", { name: "Monthly cash flow" })).toBeTruthy();
  restore(destination);
  expect(radio("Personal spending").checked).toBe(true);
  expect(period().value).toBe("3");
  expect(push).toHaveBeenCalledTimes(2);

  // A same-route navigation still reconciles without a popstate event.
  window.history.replaceState(null, "", "/reports?view=cash-flow&period=6&month=2026-07");
  control.query = window.location.search;
  view.rerender(<ReportsView />);
  expect(radio("Cash flow").checked).toBe(true);
  expect(period().value).toBe("6");
  expect((screen.getByLabelText("Month") as HTMLInputElement).value).toBe("2026-07");
});
