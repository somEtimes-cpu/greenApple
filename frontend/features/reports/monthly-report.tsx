"use client";

import type { ReactNode } from "react";
import { Tag } from "../../components/ui/tag";
import { Money } from "../../components/ui/money";
import { Button } from "../../components/ui/button";
import { Icon } from "../../components/icon";
import { useReadCooldown } from "../transactions/workspace";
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
// Only the visual bar length is scaled; money labels always use the exact API text.
export function categoryBarValue(amount: string, maximum: bigint): number {
  return maximum === BigInt(0)
    ? 0
    : Number((BigInt(amount.replace(".", "")) * BigInt(10000)) / maximum);
}
function CurrencySection({ currency }: { currency: CurrencyReport }) {
  const heading = `report-currency-${currency.currency}`;
  const maximum = currency.categories.reduce((largest, category) => {
    const inflows = BigInt(category.inflows.replace(".", ""));
    const outflows = BigInt(category.outflows.replace(".", ""));
    return [largest, inflows, outflows].reduce((a, b) => (a > b ? a : b));
  }, BigInt(0));
  return (
    <section className="report-currency" aria-labelledby={heading}>
      <h2 id={heading}>{currency.currency} cash flow</h2>
      <dl className="report-summary">
        <div>
          <dt>In</dt>
          <dd>
            <Money amount={currency.inflows} currency={currency.currency} direction="inflow" />
          </dd>
        </div>
        <div>
          <dt>Out</dt>
          <dd>
            <Money amount={currency.outflows} currency={currency.currency} direction="outflow" />
          </dd>
        </div>
        <div>
          <dt>Net</dt>
          <dd className="report-net">
            <Money amount={currency.net} currency={currency.currency} signed />
          </dd>
        </div>
      </dl>
      {currency.categories.length === 0 ? (
        <p className="field-help">No category allocations in this currency.</p>
      ) : (
        <ul className="category-bars" aria-label={`${currency.currency} category cash flow`}>
          {currency.categories.map((category) => (
            <li key={category.category_id}>
              <h3>
                <CategoryName category={category} />
              </h3>
              <dl>
                {(["inflows", "outflows"] as const).map((flow) => (
                  <div className="category-bar" key={flow}>
                    <dt>{flow === "inflows" ? "In" : "Out"}</dt>
                    <dd>
                      <meter
                        aria-hidden="true"
                        min={0}
                        max={10000}
                        value={categoryBarValue(category[flow], maximum)}
                      />
                      <Money
                        amount={category[flow]}
                        currency={currency.currency}
                        direction={flow === "inflows" ? "inflow" : "outflow"}
                      />
                    </dd>
                  </div>
                ))}
                <div className="category-net">
                  <dt>Net</dt>
                  <dd>
                    <Money amount={category.net} currency={currency.currency} signed />
                  </dd>
                </div>
              </dl>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function MonthlyReportView(): ReactNode {
  const { state, getSnapshot, updateDraftMonth, applyMonth, refresh } = useMonthlyReport();
  const cooling = useReadCooldown(state.retryAt);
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
    <section className="monthly-report" aria-label="Cash flow report">
      <div className="page-title">
        <h1 id="monthly-report-heading">Monthly cash flow</h1>
      </div>
      <form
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
        <div className="form-field">
          <label htmlFor="report-month">Month</label>
          <input
            id="report-month"
            type="month"
            min="0001-01"
            max="9999-12"
            value={state.draftMonth}
            aria-invalid={!!state.monthError}
            aria-describedby={state.monthError ? "report-month-error" : undefined}
            onChange={(event) => {
              updateDraftMonth(event.target.value);
              if (!cooling) void applyMonth();
            }}
          />
          {state.monthError && (
            <p className="field-help" id="report-month-error">
              {state.monthError}
            </p>
          )}
        </div>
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
              <CurrencySection key={currency.currency} currency={currency} />
            ))}
          </div>
        ))}
    </section>
  );
}
