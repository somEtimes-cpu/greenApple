"use client";

import type { ReactNode } from "react";
import { Money } from "../../components/ui/money";
import { useReadCooldown } from "../transactions/workspace";
import type { CategoryReport, CurrencyReport } from "./contracts";
import { useMonthlyReport } from "./provider";

function CategoryName({ category }: { category: CategoryReport }) {
  return <><span>{category.name}</span>{!category.is_active && <span className="status-badge status-voided">Inactive</span>}{category.is_unclassified && category.name !== "Unclassified" && <span className="status-badge status-voided">Unclassified</span>}</>;
}
function CurrencySection({ currency }: { currency: CurrencyReport }) {
  const heading = `report-currency-${currency.currency}`;
  const caption = `${currency.currency} category cash flow`;
  return <section className="report-currency" aria-labelledby={heading}>
    <div className="report-currency-heading"><h2 id={heading}>{currency.currency} cash flow</h2><p>{currency.transaction_count} contributing transactions</p></div>
    <dl className="report-summary">
      <div><dt>Inflows</dt><dd className="money money-inflow"><Money amount={currency.inflows} currency={currency.currency} direction="inflow" /></dd></div>
      <div><dt>Outflows</dt><dd className="money"><Money amount={currency.outflows} currency={currency.currency} direction="outflow" /></dd></div>
      <div><dt>Net cash flow</dt><dd className="money report-net"><Money amount={currency.net} currency={currency.currency} signed /></dd></div>
    </dl>
    {currency.categories.length === 0 ? <p className="field-help">No category allocations in this currency.</p> : <>
      <div className="report-categories-mobile"><ul aria-label={caption}>{currency.categories.map((category) => <li key={category.category_id}>
        <h3><CategoryName category={category} /></h3>
        <dl><div><dt>Inflows</dt><dd className="money"><Money amount={category.inflows} currency={currency.currency} direction="inflow" /></dd></div><div><dt>Outflows</dt><dd className="money"><Money amount={category.outflows} currency={currency.currency} direction="outflow" /></dd></div><div><dt>Net cash flow</dt><dd className="money"><Money amount={category.net} currency={currency.currency} signed /></dd></div></dl>
      </li>)}</ul></div>
      <div className="report-categories-desktop"><table><caption className="sr-only">{caption}</caption>
        <thead><tr><th scope="col">Category</th><th scope="col">Inflows</th><th scope="col">Outflows</th><th scope="col">Net cash flow</th></tr></thead>
        <tbody>{currency.categories.map((category) => <tr key={category.category_id}><th scope="row"><CategoryName category={category} /></th><td className="money"><Money amount={category.inflows} currency={currency.currency} direction="inflow" /></td><td className="money"><Money amount={category.outflows} currency={currency.currency} direction="outflow" /></td><td className="money"><Money amount={category.net} currency={currency.currency} signed /></td></tr>)}</tbody>
      </table></div>
    </>}
  </section>;
}

export function MonthlyReportView(): ReactNode {
  const { state, getSnapshot, updateDraftMonth, applyMonth, refresh } = useMonthlyReport();
  const cooling = useReadCooldown(state.retryAt);
  if (state.tag !== "ready") return <p role="status">Select an available ledger to see its monthly report.</p>;
  const resource = state.resource;
  const empty = resource.tag === "ready" && resource.data.transaction_count === "0" && resource.data.currencies.length === 0;
  const status = resource.tag === "loading" ? "Loading report…" : resource.tag === "ready" ? empty ? "No contributing transactions." : `Report loaded. ${resource.data.transaction_count} contributing transactions.` : resource.tag === "failed" ? "Report could not be loaded." : "Apply a valid month to load its report.";
  return <section className="monthly-report" aria-label="Cash flow report">
    <div className="page-title"><h1 id="monthly-report-heading">Monthly cash flow</h1><p className="report-introduction">Inflows and outflows by recorded business date. Transfers and voided transactions are excluded.</p></div>
    <form className="report-controls" aria-label="Report controls" autoComplete="off" noValidate onSubmit={async (event) => {
      event.preventDefault();
      if (cooling) return;
      if (!await applyMonth() && getSnapshot().monthError) document.getElementById("report-month")?.focus();
    }}>
      <div className="form-field"><label htmlFor="report-month">Month</label>
        <input id="report-month" type="month" min="0001-01" max="9999-12" value={state.draftMonth} aria-invalid={!!state.monthError} aria-describedby={`report-month-help${state.monthError ? " report-month-error" : ""}`} onChange={(event) => updateDraftMonth(event.target.value)} />
        <p className="field-help" id="report-month-help">Use YYYY-MM. Editing does not change the applied report.</p>
        {state.monthError && <p className="field-help" id="report-month-error">{state.monthError}</p>}
      </div>
      <div className="report-actions"><button type="submit" className="button-primary" aria-disabled={cooling}>Apply month</button><button type="button" aria-disabled={cooling || state.appliedMonth === null} onClick={() => { if (!cooling) void refresh(); }}>Refresh report</button></div>
    </form>
    <p className="report-currency-notice">Currencies are shown separately; no currency conversion</p>
    <p className="field-help">These are current category labels, not archived names.</p>
    <p className="report-status" role="status" aria-atomic="true">{state.appliedMonth ? `Applied month: ${state.appliedMonth}. ` : "No applied month. "}{status}</p>
    {resource.tag === "loading" && <p className="empty-state" aria-busy="true">Loading report…</p>}
    {resource.tag === "failed" && <div role="alert"><p>{resource.error}</p>{cooling && <p>Wait briefly before retrying this read.</p>}<button type="button" aria-disabled={cooling} onClick={() => { if (!cooling) void refresh(); }}>Retry</button></div>}
    {resource.tag === "ready" && (empty ? <p className="empty-state">No contributing transactions in this month.</p> : <div className="report-currencies">{resource.data.currencies.map((currency) => <CurrencySection key={currency.currency} currency={currency} />)}</div>)}
  </section>;
}
