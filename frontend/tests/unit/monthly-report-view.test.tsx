import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useLayoutEffect } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { MonthlyReportProvider, useMonthlyReport } from "../../features/reports/provider";
import { categoryBarValue, MonthlyReportView } from "../../features/reports/monthly-report";
import { TransactionWorkspaceProvider } from "../../features/transactions/workspace";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import { config } from "../../proxy";
import { reportGold, reportZero } from "../e2e/report-support";

const control = vi.hoisted(() => ({ request: vi.fn() }));
const id = "00000000-0000-4000-8000-000000000001";
const authState = {
  tag: "authenticated" as const,
  pending: false,
  me: {
    user: { id, email: null, display_name: null },
    ledgers: [
      {
        id,
        name: "Synthetic ledger",
        role: "viewer" as const,
        base_currency: "USD",
        timezone: "UTC",
      },
    ],
  },
};
vi.mock("../../app/auth-provider", () => ({
  useAuth: () => ({
    getSnapshot: () => authState,
    request: control.request,
    signOut: async () => {},
    observeState: (listener: (value: typeof authState) => void) => {
      listener(authState);
      return () => {};
    },
  }),
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/reports" }));
let report!: ReturnType<typeof useMonthlyReport>;
function Probe() {
  const current = useMonthlyReport();
  useLayoutEffect(() => {
    report = current;
  });
  return null;
}
function mount() {
  return render(
    <TransactionWorkspaceProvider>
      <MonthlyReportProvider>
        <Probe />
        <MonthlyReportView />
      </MonthlyReportProvider>
    </TransactionWorkspaceProvider>,
  );
}
function reads() {
  return control.request.mock.calls.filter(([options]) =>
    options.path.includes("/reports/monthly?"),
  );
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((yes) => {
    resolve = yes;
  });
  return { promise, resolve };
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-09-15T12:00:00Z"));
  control.request.mockReset();
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.schema.parse(
      options.path.includes("/categories?")
        ? { categories: [] }
        : options.path.includes("/payment-methods?")
          ? { payment_methods: [] }
          : reportGold(new URL(options.path, "https://pei.invalid").searchParams.get("month")!),
    ),
  );
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

test("reports inherit the existing nonce CSP route boundary", () => {
  expect(config.matcher.includes("/reports/:path*")).toBe(true);
});

test("report renders separate currencies, exact split totals and current inactive/Unclassified labels accessibly", async () => {
  mount();
  await act(async () => {});
  expect(screen.getByRole("heading", { name: "Monthly cash flow" })).toBeTruthy();
  expect(screen.getByText("Currencies are shown separately.")).toBeTruthy();
  const usd = screen.getByRole("region", { name: "USD cash flow" });
  const eur = screen.getByRole("region", { name: "EUR cash flow" });
  expect(within(usd).getByRole("list", { name: "USD category cash flow" })).toBeTruthy();
  expect(within(eur).getByRole("list", { name: "EUR category cash flow" })).toBeTruthy();
  expect(within(usd).getByText("+$0.8001")).toBeTruthy();
  expect(within(usd).getAllByText("$0.1501").length).toBeGreaterThan(0);
  expect(within(usd).getAllByText("Unclassified").length).toBeGreaterThan(0);
  expect(within(usd).getAllByText("Inactive").length).toBeGreaterThan(0);
  expect(within(usd).getAllByText("Renamed shared category").length).toBeGreaterThan(0);
  expect(screen.queryByText(/current category labels/i)).toBeNull();
  expect(screen.getByRole("status").textContent).toContain("Applied month: 2026-09");
  expect(
    within(usd.querySelector(".report-summary")! as HTMLElement)
      .getAllByRole("term")
      .map((cell) => cell.textContent),
  ).toEqual(["In", "Out", "Net"]);
});

test("invalid month focuses its described error and preserves applied totals without another request", async () => {
  mount();
  await act(async () => {});
  const current = report.getSnapshot().resource;
  const count = reads().length;
  const month = screen.getByLabelText("Month");
  fireEvent.change(month, { target: { value: "" } });
  fireEvent.submit(screen.getByRole("form", { name: "Report controls" }));
  await act(async () => {});
  expect(document.activeElement).toBe(month);
  expect(month.getAttribute("aria-invalid")).toBe("true");
  expect(month.getAttribute("aria-describedby")).toContain("report-month-error");
  expect(document.getElementById("report-month-error")?.textContent).toBeTruthy();
  expect(report.getSnapshot().resource).toBe(current);
  expect(report.getSnapshot().appliedMonth).toBe("2026-09");
  expect(reads()).toHaveLength(count);
});

test("month auto-applies, preserves focus and suppresses superseded totals before icon refresh", async () => {
  mount();
  await act(async () => {});
  const next = deferred<unknown>();
  control.request.mockImplementationOnce(async (options: ApiRequest<unknown>) =>
    options.schema.parse(await next.promise),
  );
  const month = screen.getByLabelText("Month");
  month.focus();
  fireEvent.change(month, { target: { value: "2026-10" } });
  await act(async () => {});
  expect(screen.queryByRole("button", { name: "Apply month" })).toBeNull();
  expect(document.activeElement).toBe(month);
  expect(screen.queryByText("+$0.8001")).toBeNull();
  expect(screen.getByRole("status").textContent).toContain("Loading report");
  fireEvent.change(month, { target: { value: "2026-11" } });
  await act(async () => {});
  await act(async () => {
    next.resolve(reportGold("2026-10"));
  });
  expect((month as HTMLInputElement).value).toBe("2026-11");
  expect(report.getSnapshot().appliedMonth).toBe("2026-11");
  const refresh = screen.getByRole("button", { name: "Refresh" });
  refresh.focus();
  fireEvent.click(refresh);
  await act(async () => {});
  expect(refresh.querySelector("svg")).toBeTruthy();
  expect(refresh.textContent).toBe("");
  expect(document.activeElement).toBe(refresh);
  expect(reads().at(-1)?.[0].path.endsWith("month=2026-11")).toBe(true);
});

test("empty month differs from zero transactions and fixed state conflict allows explicit retry", async () => {
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.schema.parse(
      options.path.includes("/categories?")
        ? { categories: [] }
        : options.path.includes("/payment-methods?")
          ? { payment_methods: [] }
          : { month: "2026-09", transaction_count: "0", currencies: [] },
    ),
  );
  mount();
  await act(async () => {});
  expect(screen.getByText("No contributing transactions in this month.")).toBeTruthy();
  control.request.mockImplementationOnce(async (options: ApiRequest<unknown>) =>
    options.schema.parse(reportZero("2026-09")),
  );
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await act(async () => {});
  expect(screen.queryByText("No contributing transactions in this month.")).toBeNull();
  expect(screen.getByText("$0.00", { selector: "dd.report-net .money" })).toBeTruthy();
  expect(screen.getByText("No category allocations in this currency.")).toBeTruthy();
  control.request.mockRejectedValueOnce(
    Object.assign(new ApiFailure("http", 409, "report_state_conflict"), {
      message: "Private backend copy",
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await act(async () => {});
  const error = screen.getByRole("alert");
  expect(error.textContent).toContain("Stored transaction state requires correction.");
  expect(document.body.textContent).not.toContain("Private backend copy");
  expect(screen.queryByText("$0.00", { selector: "dd.report-net .money" })).toBeNull();
  control.request.mockImplementationOnce(async (options: ApiRequest<unknown>) =>
    options.schema.parse(reportGold("2026-09")),
  );
  fireEvent.click(within(error).getByRole("button", { name: "Retry" }));
  await act(async () => {});
  expect(screen.getByText("+$0.8001")).toBeTruthy();
});

test("view preserves signed 34-digit strings and escapes category text", async () => {
  const wire = reportGold("2026-09");
  wire.currencies = [
    {
      ...wire.currencies[1],
      outflows: "9999999999999999999999999999999999.9999",
      net: "-9999999999999999999999999999999999.9999",
      categories: [{ ...wire.currencies[1].categories[0], name: "<img src=x onerror=alert(1)>" }],
    },
  ];
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.schema.parse(
      options.path.includes("/categories?")
        ? { categories: [] }
        : options.path.includes("/payment-methods?")
          ? { payment_methods: [] }
          : wire,
    ),
  );
  mount();
  await act(async () => {});
  expect(screen.getByText("-$9,999,999,999,999,999,999,999,999,999,999,999.9999")).toBeTruthy();
  expect(screen.getAllByText("<img src=x onerror=alert(1)>").length).toBeGreaterThan(0);
  expect(document.querySelector("img")).toBeNull();
});

test("bar scaling is bounded and exact for zero, tiny and 34-digit aggregates", () => {
  expect(categoryBarValue("0.0000", BigInt(0))).toBe(0);
  expect(categoryBarValue("0.0001", BigInt(2))).toBe(5000);
  const maximum = BigInt("99999999999999999999999999999999999999");
  expect(categoryBarValue("9999999999999999999999999999999999.9999", maximum)).toBe(10000);
  expect(categoryBarValue("0.0001", maximum)).toBe(0);
});
