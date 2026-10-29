"use client";

import {
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type CSSProperties,
  type ReactNode,
} from "react";
import { BarList } from "../../components/ui/bar-list";
import { InstrumentPanel } from "../../components/ui/instrument-panel";
import { isZeroMoney } from "../../components/ui/format-money";
import { ListRow } from "../../components/ui/list-row";
import { Card } from "../../components/ui/card";
import { springLinear, springSettle, springs } from "../../lib/motion";
import { MonthSwitcher } from "../../components/ui/month-switcher";
import { Tag } from "../../components/ui/tag";
import { Money } from "../../components/ui/money";
import { Button } from "../../components/ui/button";
import { Icon } from "../../components/icon";
import { useReadCooldown, useWorkspaceScope } from "../transactions/workspace";
import type { CategoryReport, CurrencyReport } from "./contracts";
import { useMonthlyReport } from "./provider";

function CategoryName({ category }: { category: CategoryReport }) {
  return (
    <>
      <span className={category.is_unclassified ? "unclassified" : undefined}>{category.name}</span>
      {!category.is_active && <Tag>Inactive</Tag>}
      {category.is_unclassified && category.name !== "Unclassified" && <Tag>Unclassified</Tag>}
    </>
  );
}
type EntryDirection = "left" | "right" | "neutral";
// Timing and easing are derived from spring; readout motion stays in InstrumentPanel.
const reportMotion = {
  "--report-entry-duration": `${springSettle(springs.snappy)}s`,
  "--report-entry-ease": springLinear(springs.snappy),
} as CSSProperties;

function CurrencySection({
  currency,
  month,
  direction,
}: {
  currency: CurrencyReport;
  month: string;
  direction: EntryDirection;
}) {
  const heading = `report-currency-${currency.currency}`;
  const moneyIn = currency.categories.filter((category) => !isZeroMoney(category.inflows));
  const monthLabel = new Intl.DateTimeFormat("en-US", {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(`${month}-01T12:00:00Z`));
  return (
    <section className="report-currency" aria-labelledby={heading}>
      <h2 id={heading}>{currency.currency} cash flow</h2>
      <div className="report-currency-content" data-entry={direction}>
        <InstrumentPanel
          memoryKey="report-summary"
          label={`${monthLabel} ${currency.currency} summary`}
          readouts={[
            { label: "Money out", amount: currency.outflows, currency: currency.currency },
            {
              label: "Money in",
              amount: currency.inflows,
              currency: currency.currency,
              signed: true,
            },
            {
              label: "Net",
              amount: currency.net,
              currency: currency.currency,
              signed: true,
              tone: currency.net !== "0.0000" && !currency.net.startsWith("-") ? "glow" : undefined,
            },
          ]}
        />
        {currency.categories.length === 0 ? (
          <>
            <p className="field-help">No category allocations in this currency.</p>
            <p className="field-help">No money in this month.</p>
          </>
        ) : (
          <div className="report-breakdown">
            <Card className="report-category-group">
              <h3>Money out</h3>
              <BarList
                label={`${currency.currency} category cash flow`}
                currency={currency.currency}
                items={currency.categories.map((category) => ({
                  id: category.category_id,
                  label: (
                    <h4>
                      <CategoryName category={category} />
                    </h4>
                  ),
                  amount: category.outflows,
                  detail: (
                    <dl className="category-net">
                      <dt>Net</dt>
                      <dd>
                        <Money amount={category.net} currency={currency.currency} signed />
                      </dd>
                    </dl>
                  ),
                }))}
              />
            </Card>
            <Card className="report-category-group">
              <h3>Money in</h3>
              {moneyIn.length === 0 ? (
                <p className="field-help">No money in this month.</p>
              ) : (
                <ul className="report-money-in" aria-label={`${currency.currency} money in`}>
                  {moneyIn.map((category) => (
                    <li key={category.category_id}>
                      <ListRow
                        title={
                          <h4>
                            <CategoryName category={category} />
                          </h4>
                        }
                        trailing={
                          <dl>
                            <dt>In</dt>
                            <dd>
                              <Money
                                amount={category.inflows}
                                currency={currency.currency}
                                direction="inflow"
                              />
                            </dd>
                          </dl>
                        }
                      />
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        )}
      </div>
    </section>
  );
}

export function MonthlyReportView(): ReactNode {
  const { state, getSnapshot, updateDraftMonth, applyMonth, refresh } = useMonthlyReport();
  const cooling = useReadCooldown(state.retryAt);
  const scopeSource = useWorkspaceScope();
  const scope = useSyncExternalStore(
    scopeSource.subscribe,
    scopeSource.getSnapshot,
    scopeSource.getSnapshot,
  );
  const scopeKey =
    scope.tag === "ready" ? `${scope.epoch}:${scope.userId}:${scope.ledgerId}` : "closed";
  const [entry, setEntry] = useState({
    scopeKey,
    month: state.appliedMonth,
    resource: state.resource,
    direction: "neutral" as EntryDirection,
  });
  if (
    entry.resource !== state.resource ||
    entry.month !== state.appliedMonth ||
    entry.scopeKey !== scopeKey
  ) {
    const sameScope = entry.scopeKey === scopeKey;
    const changedMonth =
      entry.month !== null && state.appliedMonth !== null && entry.month !== state.appliedMonth;
    setEntry({
      scopeKey,
      month: state.appliedMonth,
      resource: state.resource,
      direction: !sameScope
        ? "neutral"
        : changedMonth
          ? state.appliedMonth! < entry.month!
            ? "left"
            : "right"
          : state.resource.tag === "ready" && entry.resource.tag === "loading"
            ? entry.direction
            : "neutral",
    });
  }
  const controls = useRef<HTMLFormElement>(null);
  useLayoutEffect(() => {
    const row = controls.current;
    if (!row) return;
    const measure = () =>
      row.parentElement?.style.setProperty(
        "--report-controls-height",
        `${row.getBoundingClientRect().height}px`,
      );
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(row);
    return () => observer.disconnect();
  }, [state.tag]);
  if (state.tag !== "ready")
    return <p role="status">Select an available ledger to see its monthly report.</p>;
  const resource = state.resource;
  const empty =
    resource.tag === "ready" &&
    resource.data.transaction_count === "0" &&
    resource.data.currencies.length === 0;
  const status =
    resource.tag === "loading"
      ? "Loading report…"
      : resource.tag === "ready"
        ? empty
          ? "No contributing transactions."
          : "Report ready."
        : resource.tag === "failed"
          ? "Report could not be loaded."
          : "Apply a valid month to load its report.";
  return (
    <section className="monthly-report" aria-label="Cash flow report" style={reportMotion}>
      <div className="page-title">
        <h1 id="monthly-report-heading">Monthly cash flow</h1>
      </div>
      <form
        ref={controls}
        className="report-controls"
        aria-label="Report controls"
        autoComplete="off"
        noValidate
        onSubmit={async (event) => {
          event.preventDefault();
          if (cooling) return;
          if (!(await applyMonth()) && getSnapshot().monthError)
            document.getElementById("report-month")?.focus();
        }}
      >
        <MonthSwitcher
          id="report-month"
          value={state.draftMonth}
          error={state.monthError}
          blocked={cooling}
          onChange={(value) => {
            updateDraftMonth(value);
            if (!cooling) void applyMonth();
          }}
        />
        <Button
          variant="quiet"
          className="icon-button"
          aria-label="Refresh"
          title="Refresh"
          aria-disabled={cooling || state.appliedMonth === null}
          onClick={() => {
            if (!cooling) void refresh();
          }}
        >
          <Icon name="refresh" />
        </Button>
      </form>
      {resource.tag === "ready" && resource.data.currencies.length > 1 && (
        <p className="field-help">Currencies are shown separately.</p>
      )}
      <p className="report-status sr-only" role="status" aria-atomic="true">
        {state.appliedMonth ? `Applied month: ${state.appliedMonth}. ` : "No applied month. "}
        {status}
      </p>
      {resource.tag === "loading" && (
        <p className="empty-state" aria-busy="true">
          Loading report…
        </p>
      )}
      {resource.tag === "failed" && (
        <div role="alert">
          <p>{resource.error}</p>
          {cooling && <p>Wait briefly before retrying this read.</p>}
          <button
            type="button"
            aria-disabled={cooling}
            onClick={() => {
              if (!cooling) void refresh();
            }}
          >
            Retry
          </button>
        </div>
      )}
      {resource.tag === "ready" &&
        (empty ? (
          <p className="empty-state">No contributing transactions in this month.</p>
        ) : (
          <div className="report-currencies">
            {resource.data.currencies.map((currency) => (
              <CurrencySection
                key={currency.currency}
                currency={currency}
                month={resource.data.month}
                direction={entry.direction}
              />
            ))}
          </div>
        ))}
    </section>
  );
}
