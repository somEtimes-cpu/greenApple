"use client";

import { useLayoutEffect, useRef, useState, useSyncExternalStore, type RefObject } from "react";
import { useSearchParams } from "next/navigation";
import { SegmentedControl } from "../../components/ui/segmented-control";
import { MonthSwitcher } from "../../components/ui/month-switcher";
import { useWideLayout } from "../../lib/use-wide-layout";
import { useWorkspaceScope } from "../transactions/workspace";
import { MonthStringSchema, monthForLedger } from "./contracts";
import { MonthlyReportView } from "./monthly-report";
import { PhoneReports } from "./phone-reports";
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
  focusMemory,
  disabled = false,
}: {
  disabled?: boolean;
  selection: ReportSelection;
  change: (value: Partial<ReportSelection>) => void;
  focusMemory: RefObject<string | null>;
}) {
  const root = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const node = root.current!;
    const target = Array.from(
      node.querySelectorAll<HTMLInputElement | HTMLSelectElement>("input, select"),
    ).find(
      (control) =>
        (control.tagName === "SELECT" ? "period" : control.value) === focusMemory.current,
    );
    target?.focus();
    return () => {
      const active = document.activeElement;
      focusMemory.current = node.contains(active)
        ? active instanceof HTMLInputElement
          ? active.value
          : "period"
        : null;
    };
  }, [focusMemory]);
  return (
    <div className="report-selectors" ref={root}>
      <SegmentedControl<ReportView>
        disabled={disabled}
        label="View"
        value={selection.view}
        options={[
          { value: "cash-flow", label: "Cash flow" },
          { value: "personal-spending", label: "Personal spending" },
        ]}
        onChange={(view) => change({ view })}
      />
      <div className="form-field">
        <label htmlFor="report-period">Period</label>
        <select
          disabled={disabled}
          id="report-period"
          value={selection.period}
          onChange={(e) => change({ period: e.target.value as ReportPeriod })}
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
  controlSelection,
  change,
  focusMemory,
}: {
  selection: ReportSelection;
  controlSelection: ReportSelection;
  change: (value: Partial<ReportSelection>) => void;
  focusMemory: RefObject<string | null>;
}) {
  const [draft, setDraft] = useState(controlSelection.month);
  const [previous, setPrevious] = useState(controlSelection.month);
  const [retry, setRetry] = useState(0);
  if (previous !== controlSelection.month) {
    setPrevious(controlSelection.month);
    setDraft(controlSelection.month);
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
            <ReportSelectors
              selection={controlSelection}
              change={change}
              disabled={cooling}
              focusMemory={focusMemory}
            />
            <div className="report-controls">
              <MonthSwitcher
                id="analysis-month"
                value={draft}
                error={valid ? null : "Enter a month like 2026-11."}
                blocked={cooling}
                onChange={(month) => {
                  setDraft(month);
                  if (!cooling && MonthStringSchema.safeParse(month).success) change({ month });
                }}
              />
              <button
                type="button"
                aria-disabled={cooling}
                onClick={() => {
                  if (!cooling) setRetry((n) => n + 1);
                }}
              >
                Refresh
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
  const wide = useWideLayout();
  if (scope.tag !== "ready") return <p role="status">Choose a ledger to see its reports.</p>;
  const scopeKey = `${scope.epoch}:${scope.userId}:${scope.ledgerId}`;
  // Phones open on a short summary; "See full report" adds a query and shows the rest.
  if (!wide && query.size === 0) return <PhoneReports key={scopeKey} />;
  let fallback = monthly.state.appliedMonth ?? "";
  if (!fallback) {
    try {
      fallback = monthForLedger(new Date(), scope.ledger.timezone);
    } catch {
      return <MonthlyReportView />;
    }
  }
  return <ReadyReportsView key={scopeKey} query={query.toString()} fallbackMonth={fallback} />;
}

function ReadyReportsView({ query, fallbackMonth }: { query: string; fallbackMonth: string }) {
  const incoming = parseReportSelection(new URLSearchParams(query), fallbackMonth);
  const [controls, setControls] = useState({
    query,
    fallbackMonth,
    selection: incoming,
    report: incoming,
  });
  const focusMemory = useRef<string | null>(null);
  if (controls.query !== query || controls.fallbackMonth !== fallbackMonth) {
    // A delayed Next notification must not undo a newer choice already in browser history.
    const current = parseReportSelection(
      new URLSearchParams(window.location.search),
      fallbackMonth,
    );
    setControls({
      query,
      fallbackMonth,
      selection: current,
      report: reportUrl(incoming) === reportUrl(current) ? incoming : controls.report,
    });
  }
  useLayoutEffect(() => {
    const restore = () => {
      const selection = parseReportSelection(
        new URLSearchParams(window.location.search),
        fallbackMonth,
      );
      setControls((current) => ({ ...current, selection, report: selection }));
    };
    window.addEventListener("popstate", restore);
    return () => window.removeEventListener("popstate", restore);
  }, [fallbackMonth]);
  const change = (patch: Partial<ReportSelection>) => {
    const value = {
      ...parseReportSelection(new URLSearchParams(window.location.search), fallbackMonth),
      ...patch,
    };
    // Controlled inputs commit urgently; report navigation and its F5 presentation can wait.
    setControls((current) => ({ ...current, selection: value }));
    window.history.pushState(null, "", reportUrl(value));
  };
  const selection = controls.report;
  const selectors = (
    <ReportSelectors selection={controls.selection} change={change} focusMemory={focusMemory} />
  );
  return selection.view === "cash-flow" && selection.period === "month" ? (
    <MonthlyReportView
      initialMonth={controls.selection.month}
      onMonthChange={(month) => change({ month })}
      selectors={selectors}
      supplement={(month) => <RangeReport selection={{ ...selection, month }} summary={false} />}
    />
  ) : (
    <AnalysisView
      selection={selection}
      controlSelection={controls.selection}
      change={change}
      focusMemory={focusMemory}
    />
  );
}
