"use client";

import { useState } from "react";
import { BarList } from "../../components/ui/bar-list";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { formatMoney, isZeroMoney } from "../../components/ui/format-money";
import { ListRow } from "../../components/ui/list-row";
import { Money } from "../../components/ui/money";
import { NavigationLink } from "../../components/ui/navigation";
import { SegmentedControl } from "../../components/ui/segmented-control";
import { historyFilterParams } from "../transactions/history-filters";
import { useGlance, type Glance } from "./glance";

export const fullReportHref = "/reports?view=cash-flow";

export function monthName(month: string) {
  return new Intl.DateTimeFormat("en-US", { month: "long", timeZone: "UTC" }).format(
    new Date(`${month}-01T12:00:00Z`),
  );
}

/** "$86 less than October": this month's money out against all of last month's. */
export function comparisonText(change: string, currency: string, previousMonth: string) {
  const name = monthName(previousMonth);
  if (isZeroMoney(change)) return `Same as ${name}`;
  const amount = formatMoney(change.replace("-", ""), currency);
  return `${amount} ${change.startsWith("-") ? "less" : "more"} than ${name}`;
}

export type GlancePeriod = "today" | "week" | "month";
const periods = [
  { value: "today", label: "Today" },
  { value: "week", label: "Week" },
  { value: "month", label: "Month" },
] as const;

/** The dates the backend gave for a period; clients never work them out. */
export function periodDates(glance: Glance, period: GlancePeriod) {
  return period === "today"
    ? { from: glance.today, to: glance.today }
    : period === "week"
      ? { from: glance.week_from, to: glance.week_to }
      : { from: glance.month_from, to: glance.month_to };
}

export function categoryHistoryHref(glance: Glance, period: GlancePeriod, categoryId: string) {
  const { from, to } = periodDates(glance, period);
  return `/transactions?${historyFilterParams({ category_id: categoryId, date_from: from, date_to: to })}`;
}

function Ready({ glance }: { glance: Glance }) {
  const [period, setPeriod] = useState<GlancePeriod>("month");
  const [summary, ...others] = glance.currencies;
  const currency = summary.currency;
  const spending = summary[period];
  const month = monthName(glance.month);
  const title = period === "today" ? "Today" : period === "week" ? "This week" : month;
  // "Top spending today", "… this week", "… in September".
  const scope = period === "month" ? `in ${month}` : title.toLowerCase();
  return (
    <>
      <SegmentedControl
        name="glance-period"
        label="Period"
        value={period}
        options={periods}
        onChange={setPeriod}
      />
      <Card className="phone-report-summary" role="region" aria-labelledby="phone-report-period">
        <h2 id="phone-report-period">{title}</h2>
        <p className="phone-report-label">Money out</p>
        <Money className="phone-report-figure" amount={spending.outflows} currency={currency} />
        {period === "month" && (
          <>
            <ListRow
              title="Money in"
              trailing={<Money amount={summary.month.inflows} currency={currency} signed />}
            />
            <ListRow
              title="Net"
              trailing={<Money amount={summary.month.net} currency={currency} signed />}
            />
            <p className="phone-report-compare">
              {comparisonText(summary.month.change, currency, glance.previous_month)}
            </p>
          </>
        )}
      </Card>
      <section className="phone-report-categories" aria-labelledby="phone-report-top">
        <h2 id="phone-report-top">Top spending {scope}</h2>
        {spending.top_categories.length === 0 ? (
          <p className="field-help">No spending {scope} yet.</p>
        ) : (
          <Card className="phone-report-bars">
            <BarList
              label={`Top spending categories ${scope}`}
              currency={currency}
              items={spending.top_categories.map((category) => ({
                id: category.category_id,
                label: (
                  <NavigationLink
                    activePath="/reports"
                    className="phone-report-category"
                    href={categoryHistoryHref(glance, period, category.category_id)}
                    aria-label={`${category.name}, see ${period === "month" ? month : title.toLowerCase()} in History`}
                  >
                    <span className={category.is_unclassified ? "unclassified" : undefined}>
                      {category.name}
                    </span>
                  </NavigationLink>
                ),
                amount: category.outflows,
              }))}
            />
          </Card>
        )}
      </section>
      {others.length > 0 && (
        <p className="summary-caption">
          {others.length} more {others.length === 1 ? "currency" : "currencies"} in the full report
        </p>
      )}
    </>
  );
}

export function PhoneReports() {
  const [retry, setRetry] = useState(0);
  const glance = useGlance(retry);
  return (
    <section className="phone-reports" aria-labelledby="reports-heading">
      <div className="page-title">
        <h1 id="reports-heading">Reports</h1>
      </div>
      {glance.tag === "ready" ? (
        <Ready glance={glance.data} />
      ) : glance.tag === "failed" ? (
        <div className="phone-report-failure" role="alert">
          <p>{glance.error}</p>
          <Button onClick={() => setRetry((n) => n + 1)}>Retry</Button>
        </div>
      ) : (
        <p className="summary-caption" role="status">
          Loading your totals…
        </p>
      )}
      <NavigationLink
        activePath="/reports"
        className="ui-button ui-button-secondary phone-report-full"
        href={fullReportHref}
      >
        See full report
      </NavigationLink>
    </section>
  );
}
