"use client";

import { useState } from "react";
import { BarList } from "../../components/ui/bar-list";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { formatMoney, isZeroMoney } from "../../components/ui/format-money";
import { InstrumentPanel } from "../../components/ui/instrument-panel";
import { ListRow } from "../../components/ui/list-row";
import { Money } from "../../components/ui/money";
import { NavigationLink } from "../../components/ui/navigation";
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

export function categoryHistoryHref(glance: Glance, categoryId: string) {
  const query = historyFilterParams({
    category_id: categoryId,
    date_from: glance.month_from,
    date_to: glance.month_to,
  });
  return `/transactions?${query}`;
}

function Ready({ glance }: { glance: Glance }) {
  const [summary, ...others] = glance.currencies;
  const currency = summary.currency;
  const month = monthName(glance.month);
  return (
    <>
      <InstrumentPanel
        label="Money spent"
        memoryKey="phone-reports"
        readouts={[
          { label: "Today", amount: summary.today_outflows, currency },
          { label: "This week", amount: summary.week_outflows, currency },
        ]}
      />
      <Card className="phone-report-month">
        <h2 id="phone-report-month">This month</h2>
        <p className="field-help">{month}</p>
        <ListRow
          title="Money out"
          trailing={<Money amount={summary.month_outflows} currency={currency} />}
        />
        <ListRow
          title="Money in"
          trailing={<Money amount={summary.month_inflows} currency={currency} signed />}
        />
        <ListRow
          title="Net"
          trailing={<Money amount={summary.month_net} currency={currency} signed />}
        />
        <p className="phone-report-compare">
          {comparisonText(summary.month_change, currency, glance.previous_month)}
        </p>
      </Card>
      <section className="phone-report-categories" aria-labelledby="phone-report-top">
        <h2 id="phone-report-top">Top spending in {month}</h2>
        {summary.top_categories.length === 0 ? (
          <p className="field-help">No spending in {month} yet.</p>
        ) : (
          <Card className="phone-report-bars">
            <BarList
              label={`Top spending categories in ${month}`}
              currency={currency}
              items={summary.top_categories.map((category) => ({
                id: category.category_id,
                label: (
                  <NavigationLink
                    activePath="/reports"
                    className="phone-report-category"
                    href={categoryHistoryHref(glance, category.category_id)}
                    aria-label={`${category.name}, see ${month} in History`}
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
