import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createExternalStore } from "../../lib/external-store";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import type { WorkspaceScope, WorkspaceScopeSource } from "../../features/transactions/workspace";
import { useRangeReport } from "../../features/reports/use-range-report";
import { ReportsView } from "../../features/reports/reports-view";
import { GroupPayments } from "../../features/reports/group-payments";
import { rangeFixtures, reportIds } from "../report-range-fixtures";
import { claim, payment, paymentId } from "../reimbursement-fixtures";

const control = vi.hoisted(() => ({
  request: vi.fn(),
  scope: null as unknown as WorkspaceScopeSource,
}));
vi.mock("../../app/auth-provider", () => ({ useAuth: () => ({ request: control.request }) }));
vi.mock("../../features/transactions/workspace", async (original) => ({
  ...(await original<object>()),
  useWorkspaceScope: () => control.scope,
}));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
vi.mock("../../features/reports/provider", () => ({
  useMonthlyReport: () => ({ state: { appliedMonth: "2026-09" } }),
}));
const owner = {
  tag: "ready" as const,
  epoch: 1,
  userId: reportIds.original,
  ledgerId: reportIds.travel,
  ledger: {
    id: reportIds.travel,
    name: "Synthetic ledger",
    timezone: "UTC",
    base_currency: "USD",
    role: "owner" as const,
  },
};
let store: ReturnType<typeof createExternalStore<WorkspaceScope>>;
beforeEach(() => {
  store = createExternalStore<WorkspaceScope>(owner);
  control.scope = { ...store, reject: vi.fn() };
  control.request.mockReset();
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    const url = new URL(options.path, "https://pei.invalid");
    const fixture = rangeFixtures(
      url.searchParams.get("date_from")!,
      url.searchParams.get("date_to")!,
    );
    return options.schema.parse(
      url.pathname.endsWith("merchants")
        ? fixture.merchants
        : url.pathname.endsWith("personal-spending")
          ? fixture.spending
          : fixture.cash,
    );
  });
  window.history.replaceState(null, "", "/reports?view=personal-spending&period=3&month=2026-09");
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((yes) => {
    resolve = yes;
  });
  return { promise, resolve };
}
function Probe({ month = "2026-09" }: { month?: string }) {
  const state = useRangeReport({ view: "cash-flow", period: "month", month }, 0);
  return (
    <p role="status">
      {state.tag === "ready" && state.data.view === "cash-flow"
        ? state.data.cash.currencies[0].net
        : state.tag}
    </p>
  );
}
async function flush() {
  await act(async () => {
    await Promise.resolve();
  });
}

test("range changes abort old reads and late results cannot replace current figures", async () => {
  const old = deferred<unknown>();
  control.request.mockImplementationOnce(() => old.promise);
  const view = render(<Probe />);
  const signal = control.request.mock.calls[0][0].signal as AbortSignal;
  view.rerender(<Probe month="2026-10" />);
  await flush();
  expect(signal.aborted).toBe(true);
  expect(screen.getByRole("status").textContent).toBe("600.1233");
  const stale = rangeFixtures().cash;
  stale.currencies[0].net = "999.9999";
  await act(async () => old.resolve(stale));
  expect(screen.getByRole("status").textContent).toBe("600.1233");
});
test("scope revocation purges figures immediately and blocks a late private response", async () => {
  const delayed = deferred<unknown>();
  control.request.mockImplementationOnce(() => delayed.promise);
  render(<Probe />);
  const signal = control.request.mock.calls[0][0].signal as AbortSignal;
  act(() => store.publish({ tag: "closed" }));
  expect(signal.aborted).toBe(true);
  await act(async () => delayed.resolve(rangeFixtures().cash));
  expect(screen.getByRole("status").textContent).toBe("loading");
  act(() => store.publish({ ...owner, epoch: 2 }));
  await flush();
  expect(screen.getByRole("status").textContent).toBe("600.1233");
  act(() => store.publish({ tag: "closed" }));
  expect(screen.getByRole("status").textContent).toBe("loading");
});
test("analysis view switches and month controls update the URL and request selected dates", async () => {
  const view = render(<ReportsView />);
  await flush();
  expect(screen.getByRole("heading", { name: "Personal spending" })).toBeTruthy();
  fireEvent.click(screen.getByRole("radio", { name: "Cash flow" }));
  expect(window.location.search).toContain("view=cash-flow");
  view.rerender(<ReportsView />);
  await flush();
  expect(screen.getByRole("heading", { name: "Cash flow" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Previous month" }));
  expect(window.location.search).toContain("month=2026-08");
  view.rerender(<ReportsView />);
  await flush();
  expect(control.request.mock.calls.at(-1)![0].path).toContain(
    "date_from=2026-06-01&date_to=2026-08-31",
  );
});
test("analysis cooldown guards refresh, selectors, month and retry until an explicit action", async () => {
  vi.useFakeTimers();
  control.request.mockRejectedValue(new ApiFailure("http", 503, "report_unavailable", 2));
  render(<ReportsView />);
  await flush();
  const calls = control.request.mock.calls.length;
  for (const name of ["Refresh analysis", "Previous month", "Retry analysis"]) {
    const button = screen.getByRole("button", { name });
    expect(button.getAttribute("aria-disabled")).toBe("true");
    fireEvent.click(button);
  }
  expect((screen.getByRole("combobox", { name: "Period" }) as HTMLSelectElement).disabled).toBe(
    true,
  );
  fireEvent.change(screen.getByLabelText("Month", { exact: true }), {
    target: { value: "2026-10" },
  });
  expect(window.location.search).toContain("month=2026-09");
  expect(control.request.mock.calls).toHaveLength(calls);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2100);
  });
  expect(control.request.mock.calls).toHaveLength(calls);
  fireEvent.click(screen.getByRole("button", { name: "Retry analysis" }));
  await flush();
  expect(control.request.mock.calls.length).toBeGreaterThan(calls);
});
function openPayments() {
  const disclosure = screen.getByRole("button", {
    name: "Payment transactions for reimbursement group",
  });
  expect(disclosure.tagName).toBe("BUTTON");
  expect(disclosure.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(disclosure);
  expect(disclosure.getAttribute("aria-expanded")).toBe("true");
  expect(document.getElementById(disclosure.getAttribute("aria-controls")!)!.hidden).toBe(false);
}
test("missing reimbursement group stays local and leaves ledger access intact", async () => {
  control.request.mockRejectedValue(new ApiFailure("http", 404));
  render(<GroupPayments groupId={reportIds.group} />);
  openPayments();
  await flush();
  expect(screen.getByRole("alert").textContent).toContain("Payments could not be loaded");
  expect(control.scope.reject).not.toHaveBeenCalled();
});
test("closing the payment disclosure hides its panel and aborts its pending read", async () => {
  const delayed = deferred<unknown>();
  control.request.mockImplementationOnce(() => delayed.promise);
  render(<GroupPayments groupId={reportIds.group} />);
  openPayments();
  await flush();
  const signal = control.request.mock.calls.at(-1)![0].signal as AbortSignal;
  const disclosure = screen.getByRole("button", {
    name: "Payment transactions for reimbursement group",
  });
  fireEvent.click(disclosure);
  expect(disclosure.getAttribute("aria-expanded")).toBe("false");
  expect(document.getElementById(disclosure.getAttribute("aria-controls")!)!.hidden).toBe(true);
  expect(signal.aborted).toBe(true);
  await act(async () =>
    delayed.resolve(
      claim({ id: reportIds.group, ledger_id: owner.ledgerId, payments: [payment()] }),
    ),
  );
  expect(screen.queryByRole("link", { name: "Payment transaction, 2026-10-10" })).toBeNull();
});
test("reimbursement payment links paginate on demand and late pages are purged", async () => {
  const next = reportIds.refund;
  control.request.mockResolvedValueOnce(
    claim({
      id: reportIds.group,
      ledger_id: owner.ledgerId,
      payments: [payment()],
      next_payment_cursor: next,
    }),
  );
  render(<GroupPayments groupId={reportIds.group} />);
  expect(control.request).not.toHaveBeenCalled();
  openPayments();
  await flush();
  expect(
    screen.getByRole("link", { name: "Payment transaction, 2026-10-10" }).getAttribute("href"),
  ).toBe(`/transactions/${paymentId}`);
  const delayed = deferred<unknown>();
  control.request.mockImplementationOnce(() => delayed.promise);
  fireEvent.click(screen.getByRole("button", { name: "Next payments" }));
  await flush();
  expect(control.request.mock.calls.at(-1)![0].path).toContain(`payment_cursor=${next}`);
  const signal = control.request.mock.calls.at(-1)![0].signal as AbortSignal;
  act(() => store.publish({ tag: "closed" }));
  expect(signal.aborted).toBe(true);
  await act(async () =>
    delayed.resolve(
      claim({ id: reportIds.group, ledger_id: owner.ledgerId, payments: [payment()] }),
    ),
  );
  expect(screen.queryByRole("link", { name: "Payment transaction, 2026-10-10" })).toBeNull();
});
