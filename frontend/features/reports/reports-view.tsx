"use client";

import { startTransition, useState, useSyncExternalStore } from "react";
import { useSearchParams } from "next/navigation";
import { SegmentedControl } from "../../components/ui/segmented-control";
import { MonthSwitcher } from "../../components/ui/month-switcher";
import { useWorkspaceScope } from "../transactions/workspace";
import { MonthStringSchema, monthForLedger } from "./contracts";
import { MonthlyReportView } from "./monthly-report";
import { useMonthlyReport } from "./provider";
import { RangeReport } from "./range-report";
import {
  parseReportSelection,
  reportUrl,
  reportDates,
  type ReportSelection,
  type ReportPeriod,
  type ReportView,
} from "./range-contracts";

function ReportSelectors({
  selection,
  change,
  disabled = false,
}: {
  disabled?: boolean;
  selection: ReportSelection;
  change: (value: ReportSelection) => void;
}) {
  return (
    <div className="report-selectors">
      <SegmentedControl<ReportView>
        disabled={disabled}
        label="Report view"
        value={selection.view}
        options={[
          { value: "cash-flow", label: "Cash flow" },
          { value: "personal-spending", label: "Personal spending" },
        ]}
        onChange={(view) => change({ ...selection, view })}
      />
      <div className="form-field">
        <label htmlFor="report-period">Period</label>
        <select
          disabled={disabled}
          id="report-period"
          value={selection.period}
          onChange={(e) => change({ ...selection, period: e.target.value as ReportPeriod })}
        >
          <option value="month">Month</option>
          <option value="3">Last 3 months</option>
          <option value="6">Last 6 months</option>
          <option value="12">Last 12 months</option>
        </select>
      </div>
    </div>
  );
}
function AnalysisView({
  selection,
  change,
}: {
  selection: ReportSelection;
  change: (value: ReportSelection) => void;
}) {
  const [draft, setDraft] = useState(selection.month);
  const [previous, setPrevious] = useState(selection.month);
  const [retry, setRetry] = useState(0);
  if (previous !== selection.month) {
    setPrevious(selection.month);
    setDraft(selection.month);
  }
  const valid = MonthStringSchema.safeParse(draft).success;
  const dates = reportDates(selection.month, selection.period);
  return (
    <section
      className="monthly-report"
      aria-label={selection.view === "cash-flow" ? "Cash flow report" : "Personal spending report"}
    >
      <div className="page-title">
        <h1>{selection.view === "cash-flow" ? "Cash flow" : "Personal spending"}</h1>
      </div>
      <RangeReport
        selection={selection}
        retry={retry}
        controls={(cooling) => (
          <>
            <ReportSelectors selection={selection} change={change} disabled={cooling} />
            <div className="report-controls">
              <MonthSwitcher
                id="analysis-month"
                value={draft}
                error={valid ? null : "Enter a valid month using YYYY-MM (0001–9999)."}
                blocked={cooling}
                onChange={(month) => {
                  setDraft(month);
                  if (!cooling && MonthStringSchema.safeParse(month).success)
                    change({ ...selection, month });
                }}
              />
              <button
                type="button"
                aria-disabled={cooling}
                onClick={() => {
                  if (!cooling) setRetry((n) => n + 1);
                }}
              >
                Refresh analysis
              </button>
            </div>
            <p className="field-help">
              {dates.date_from} to {dates.date_to}
              {selection.period !== "month" ? ", ending in the selected month" : ""}
            </p>
          </>
        )}
      />
    </section>
  );
}
export function ReportsView() {
  const query = useSearchParams();
  const source = useWorkspaceScope();
  const scope = useSyncExternalStore(source.subscribe, source.getSnapshot, source.getSnapshot);
  const monthly = useMonthlyReport();
  if (scope.tag !== "ready")
    return <p role="status">Select an available ledger to see its reports.</p>;
  let fallback = monthly.state.appliedMonth ?? "";
  if (!fallback) {
    try {
      fallback = monthForLedger(new Date(), scope.ledger.timezone);
    } catch {
      return <MonthlyReportView />;
    }
  }
  const selection = parseReportSelection(new URLSearchParams(query.toString()), fallback);
  const change = (value: ReportSelection) =>
    startTransition(() => window.history.pushState(null, "", reportUrl(value)));
  const selectors = <ReportSelectors selection={selection} change={change} />;
  const scopeKey = `${scope.epoch}:${scope.userId}:${scope.ledgerId}`;
  return selection.view === "cash-flow" && selection.period === "month" ? (
    <MonthlyReportView
      key={scopeKey}
      initialMonth={selection.month}
      onMonthChange={(month) => change({ ...selection, month })}
      selectors={selectors}
      supplement={(month) => <RangeReport selection={{ ...selection, month }} summary={false} />}
    />
  ) : (
    <AnalysisView key={scopeKey} selection={selection} change={change} />
  );
}
