import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import {
  CashFlowSchema,
  MerchantSpendingSchema,
  PersonalSpendingSchema,
  parseReportSelection,
  reportDates,
  reportUrl,
} from "../../features/reports/range-contracts";
import { CashFlowDetails, PersonalSpendingDetails } from "../../features/reports/range-report";
import { SegmentedControl } from "../../components/ui/segmented-control";
import { categoryBarValue } from "../../components/ui/bar-list";
import { formatMoney } from "../../components/ui/format-money";
import { loadRangeReport } from "../../features/reports/range-api";
import { rangeFixtures, reportIds } from "../report-range-fixtures";
import type { ReportRequest } from "../../features/reports/api";

vi.mock("../../app/auth-provider", () => ({ useAuth: () => ({ request: vi.fn() }) }));
vi.mock("../../features/transactions/workspace", () => ({
  useWorkspaceScope: () => ({ getSnapshot: () => ({ tag: "closed" }) }),
  useReadCooldown: () => false,
}));
afterEach(cleanup);

test.each([
  ["2026-01", "3", "2025-11-01", "2026-01-31"],
  ["2024-02", "month", "2024-02-01", "2024-02-29"],
  ["2026-12", "12", "2026-01-01", "2026-12-31"],
  ["0001-01", "12", "0001-01-01", "0001-01-31"],
  ["9999-12", "6", "9999-07-01", "9999-12-31"],
] as const)("calendar range %s / %s", (month, period, date_from, date_to) => {
  expect(reportDates(month, period)).toEqual({ date_from, date_to });
});
test("URL round-trips both views and bounded ranges, rejects malformed month", () => {
  for (const view of ["cash-flow", "personal-spending"] as const) {
    const selection = { view, period: "6" as const, month: "2026-09" };
    expect(
      parseReportSelection(
        new URL(reportUrl(selection), "https://greenapple.invalid").searchParams,
        "2026-10",
      ),
    ).toEqual(selection);
  }
  expect(
    parseReportSelection(new URLSearchParams("view=income&period=99&month=2026-99"), "2026-09"),
  ).toEqual({ view: "cash-flow", period: "month", month: "2026-09" });
  expect(() => reportDates("0000-01", "month")).toThrow();
});
test("strict wire parsing keeps decimal strings and validates adjustment identities", () => {
  const { cash, spending, merchants } = rangeFixtures();
  expect(CashFlowSchema.parse(cash).currencies[0].net).toBe("600.1233");
  expect(PersonalSpendingSchema.parse(spending)).toEqual(spending);
  expect(MerchantSpendingSchema.parse(merchants)).toEqual(merchants);
  expect(
    CashFlowSchema.safeParse({
      ...cash,
      currencies: [{ ...cash.currencies[0], currency: "USD\n" }],
    }).success,
  ).toBe(false);
  expect(
    CashFlowSchema.safeParse({ ...cash, currencies: [{ ...cash.currencies[0], net: 600.1233 }] })
      .success,
  ).toBe(false);
  expect(
    PersonalSpendingSchema.safeParse({
      ...spending,
      adjustments: [{ ...spending.adjustments[0], group_id: reportIds.group }],
    }).success,
  ).toBe(false);
  expect(MerchantSpendingSchema.safeParse({ ...merchants, extra: true }).success).toBe(false);
});
test("server figures retain precision, signed credits and large values", () => {
  expect(formatMoney("600.1233", "USD")).toBe("$600.1233");
  expect(formatMoney("-0.0001", "USD")).toBe("-$0.0001");
  expect(formatMoney("1234567890123456789012345678901234.5678", "USD")).toBe(
    "$1,234,567,890,123,456,789,012,345,678,901,234.5678",
  );
  expect(categoryBarValue("-0.0001", BigInt(2))).toBe(5000);
});
test("segmented report control uses native named radios", () => {
  const change = vi.fn();
  render(
    <SegmentedControl
      value="cash-flow"
      label="View"
      options={[
        { value: "cash-flow", label: "Cash flow" },
        { value: "personal-spending", label: "Personal spending" },
      ]}
      onChange={change}
    />,
  );
  expect((screen.getByRole("radio", { name: "Cash flow" }) as HTMLInputElement).checked).toBe(true);
  fireEvent.click(screen.getByRole("radio", { name: "Personal spending" }));
  expect(change).toHaveBeenCalledWith("personal-spending");
});
test("cash table gives exact equivalents for the paired bars and excludes labeled transfers", () => {
  render(<CashFlowDetails report={rangeFixtures().cash} bars={new Map()} />);
  const table = screen.getByRole("table", { name: "USD cash flow: actual payment dates" });
  expect(within(table).getByRole("cell", { name: "$600.1233" })).toBeTruthy();
  expect(within(table).getByRole("columnheader", { name: "Net" })).toBeTruthy();
  expect(
    screen.getByRole("table", { name: "USD transfers — not counted in cash flow" }),
  ).toBeTruthy();
  expect(screen.getByRole("list", { name: "USD inflow and outflow chart" })).toBeTruthy();
});
test("personal table, Unclassified, adjustments, group dates and ranked merchants render API values", () => {
  const { spending, merchants } = rangeFixtures();
  render(<PersonalSpendingDetails report={spending} merchants={merchants} bars={new Map()} />);
  const table = screen.getByRole("table", { name: "USD personal spending by category" });
  expect(within(table).getByRole("cell", { name: "$250.0001" })).toBeTruthy();
  expect(within(table).getByRole("rowheader", { name: "Unclassified" })).toBeTruthy();
  const disclosure = screen.getByRole("button", { name: "Adjustments" });
  expect(disclosure.tagName).toBe("BUTTON");
  expect(disclosure.getAttribute("aria-expanded")).toBe("false");
  const panel = document.getElementById(disclosure.getAttribute("aria-controls")!)!;
  expect(panel.hidden).toBe(true);
  expect(screen.queryByRole("list", { name: "Refunds and reimbursements" })).toBeNull();
  fireEvent.click(disclosure);
  expect(disclosure.getAttribute("aria-expanded")).toBe("true");
  expect(panel.hidden).toBe(false);
  expect(
    screen.getByRole("link", { name: "Refund transaction, 2026-10-02" }).getAttribute("href"),
  ).toBe(`/transactions/${reportIds.refund}`);
  expect(screen.getAllByRole("link", { name: "Original expense, 2026-09-15" })).toHaveLength(2);
  expect(screen.getByText(/Latest payment: 2026-10-03/)).toBeTruthy();
  expect(screen.getByText(/Over-payment, not attributed/)).toBeTruthy();
  expect(
    screen.getByRole("list", { name: "USD merchant personal spending net" }).textContent,
  ).toContain("Rail companyNet$200.00");
  fireEvent.click(disclosure);
  expect(disclosure.getAttribute("aria-expanded")).toBe("false");
  expect(panel.hidden).toBe(true);
  expect(screen.queryByRole("link", { name: "Refund transaction, 2026-10-02" })).toBeNull();
});
test("range API rejects mismatched dates and never requests monthly transactions", async () => {
  const selection = { view: "personal-spending" as const, period: "3" as const, month: "2026-09" };
  const fixture = rangeFixtures("2026-07-01", "2026-09-30");
  const paths: string[] = [];
  const request: ReportRequest = async (options) => {
    paths.push(options.path);
    expect(options.cache).toBe("no-store");
    expect(options.signal).toBeInstanceOf(AbortSignal);
    return options.schema.parse(
      options.path.includes("/merchants?") ? fixture.merchants : fixture.spending,
    );
  };
  const signal = new AbortController().signal;
  expect((await loadRangeReport(request, reportIds.original, selection, signal)).view).toBe(
    "personal-spending",
  );
  expect(paths).toHaveLength(2);
  expect(paths.every((path) => path.endsWith("date_from=2026-07-01&date_to=2026-09-30"))).toBe(
    true,
  );
  fixture.spending.date_to = "2026-10-01";
  await expect(
    loadRangeReport(request, reportIds.original, selection, signal),
  ).rejects.toMatchObject({ kind: "contract" });
});
