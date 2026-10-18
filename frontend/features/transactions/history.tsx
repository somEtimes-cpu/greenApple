"use client";
import Link from "next/link";
import { useEffect } from "react";
import { useReadCooldown, useTransactionWorkspace } from "./workspace";
import type { TransactionSummary } from "./contracts";
import type { HistoryFilterDraft } from "./history-filters";
import { TransactionHeading } from "./page-heading";
import { paymentLabel } from "./references";
import { Icon } from "../../components/icon";
import { Money } from "../../components/ui/money";

const kinds = { purchase: "Purchase", income: "Income", refund: "Refund", reimbursement: "Reimbursement", transfer: "Transfer", adjustment: "Adjustment" };
const businessDate = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
function counterparty(row: TransactionSummary) { return (row.direction === "outflow" ? row.merchant_display_name : row.source_name) ?? "Not recorded"; }
function DateLabel({ value }: { value: string }) { return <time dateTime={value}>{businessDate.format(new Date(`${value}T00:00:00Z`))}</time>; }
function MerchantMark({ row }: { row: TransactionSummary }) {
  const name = counterparty(row);
  const tone = row.direction === "inflow" ? "sage" : (name.codePointAt(0) ?? 0) % 2 ? "lavender" : "blue";
  return <span className={`merchant-mark merchant-mark-${tone}`} aria-hidden="true">{name.trim().slice(0, 1).toUpperCase() || "—"}</span>;
}
export function TransactionStatus({ status }: { status: TransactionSummary["status"] }) {
  return <span className={`status-badge status-${status}`}>{status === "voided" ? "Voided" : "Confirmed"}</span>;
}

export function TransactionHistory() {
  const { state, getSnapshot, loadHistory, nextHistory, previousHistory, updateHistoryFilterDraft, applyHistoryFilters, clearHistoryFilters, refreshCategories, refreshMethods } = useTransactionWorkspace();
  const ledgerId = state.ledger?.id;
  const cooling = useReadCooldown(state.history.tag === "failed" ? state.history.retryAt : 0);
  const methodsCooling = useReadCooldown(state.refs.methods.tag === "failed" ? state.refs.methods.retryAt : 0);
  const categoriesCooling = useReadCooldown(state.refs.categories.tag === "failed" ? state.refs.categories.retryAt : 0);
  useEffect(() => { if (state.tag === "ready" && ledgerId && state.history.tag === "idle") void loadHistory(); }, [state.tag, state.history.tag, ledgerId, loadHistory]);
  if (state.tag !== "ready" || !state.ledger) return <p>Select an available ledger to see transactions.</p>;
  const history = state.history;
  const draft = state.historyFilterDraft;
  const errors = state.historyFilterErrors;
  const filters = state.historyFilters;
  const filtered = Object.values(filters).some((value) => value !== undefined);
  const categories = state.refs.categories.tag === "ready" ? state.refs.categories.data : [];
  const categoryLabel = (id: string) => state.historyCategoryLabels[id.toLowerCase()] ?? "Selected category unavailable";
  const appliedDescription = [filters.date_from ? `From ${filters.date_from}` : "Any start date", filters.date_to ? `through ${filters.date_to}` : "any end date", filters.direction === "inflow" ? "Money in" : filters.direction === "outflow" ? "Money out" : "All directions", filters.category_id ? categoryLabel(filters.category_id) : "All categories"].join(" · ");
  const methods = new Map(state.refs.methods.tag === "ready" ? state.refs.methods.data.map((method) => [method.id.toLowerCase(), method]) : []);
  function payment(row: TransactionSummary) {
    if (row.payment_method_id === null) return "Not recorded";
    const method = methods.get(row.payment_method_id.toLowerCase());
    return method ? paymentLabel(method) : state.refs.methods.tag === "loading" ? "Loading payment method…" : "Payment method unavailable";
  }
  return <section className="transaction-history" aria-labelledby="history-heading">
    <div className="page-toolbar">
      <TransactionHeading id="history-heading">Transactions</TransactionHeading>
      <div className="page-actions">
        <button className="button" type="button" aria-label="Refresh history" aria-disabled={cooling} onClick={() => { if (!cooling) void loadHistory(); }}><Icon name="refresh" />Refresh</button>
      </div>
    </div>
    <form className="history-filters" aria-label="Filter transaction history" autoComplete="off" noValidate onSubmit={async (event) => {
      event.preventDefault();
      if (cooling) return;
      if (!await applyHistoryFilters()) {
        const currentErrors = getSnapshot().historyFilterErrors;
        const first = (["date_from", "date_to", "direction", "category_id"] as const).find((field) => currentErrors[field]);
        if (first) document.getElementById(`history-${first}`)?.focus();
      }
    }}>
      <fieldset>
        <legend>Filter history</legend>
        <div className="history-filter-fields">
          {(["date_from", "date_to"] as const).map((field) => <div className="form-field" key={field}>
            <label htmlFor={`history-${field}`}>{field === "date_from" ? "From date" : "To date"}</label>
            <input id={`history-${field}`} type="text" placeholder="YYYY-MM-DD" value={draft[field]} aria-invalid={!!errors[field]} aria-describedby={`history-date-help${errors[field] ? ` history-${field}-error` : ""}`} onChange={(event) => updateHistoryFilterDraft({ ...draft, [field]: event.target.value })} />
            {errors[field] && <p className="field-help" id={`history-${field}-error`}>{errors[field]}</p>}
          </div>)}
          <div className="form-field">
            <label htmlFor="history-direction">Direction</label>
            <select id="history-direction" value={draft.direction} aria-invalid={!!errors.direction} aria-describedby={errors.direction ? "history-direction-error" : undefined} onChange={(event) => updateHistoryFilterDraft({ ...draft, direction: event.target.value as HistoryFilterDraft["direction"] })}>
              <option value="">All directions</option><option value="outflow">Money out</option><option value="inflow">Money in</option>
            </select>
            {errors.direction && <p className="field-help" id="history-direction-error">{errors.direction}</p>}
          </div>
          <div className="form-field">
            <label htmlFor="history-category_id">Category</label>
            <select id="history-category_id" value={draft.category_id} disabled={state.refs.categories.tag !== "ready"} aria-invalid={!!errors.category_id} aria-describedby={`history-category-help${errors.category_id ? " history-category_id-error" : ""}`} onChange={(event) => updateHistoryFilterDraft({ ...draft, category_id: event.target.value })}>
              <option value="">All categories</option>
              {draft.category_id && !categories.some((category) => category.id.toLowerCase() === draft.category_id.toLowerCase()) && <option value={draft.category_id}>{categoryLabel(draft.category_id)}</option>}
              {categories.map((category) => <option key={category.id} value={category.id}>{categoryLabel(category.id)}</option>)}
            </select>
            {errors.category_id && <p className="field-help" id="history-category_id-error">{errors.category_id}</p>}
          </div>
        </div>
      </fieldset>
      <p className="field-help" id="history-date-help">Dates use YYYY-MM-DD and include both endpoints. Either date can be left blank.</p>
      <p className="field-help" id="history-category-help">Category matches any recorded allocation; the full transaction amount is shown.</p>
      {state.refs.categories.tag !== "ready" && <p className="field-help" role="status">{state.refs.categories.tag === "loading" ? "Loading categories…" : <>Categories could not be loaded. Category selections are kept; date and direction filters remain available. <button className="text-button" type="button" disabled={categoriesCooling} onClick={refreshCategories}>Retry categories</button></>}</p>}
      {Object.keys(errors).length > 0 && <p role="alert">Review the filter fields. The applied filters and results have not changed.</p>}
      <div className="history-filter-actions"><button className="button-primary" type="submit" aria-disabled={cooling}>Apply filters</button><button type="button" aria-disabled={cooling} onClick={() => { if (!cooling) void clearHistoryFilters(); }}>Clear filters</button></div>
    </form>
    <p className="field-help history-result-status" role="status" aria-atomic="true">Applied: {appliedDescription}. {history.tag === "ready" ? `${history.data.transactions.length} ${filtered ? "matching " : ""}transaction${history.data.transactions.length === 1 ? "" : "s"} on page ${state.historyPage + 1}.` : history.tag === "failed" ? "History could not be loaded." : "Loading transactions…"}</p>
    {(history.tag === "loading" || history.tag === "idle") && <p className="empty-state">Loading transactions…</p>}
    {history.tag === "failed" && <div role="alert"><p>{history.error}</p>{cooling && <p>Wait briefly before retrying this read.</p>}<button type="button" disabled={cooling} onClick={() => { void loadHistory(); }}>Start over at newest</button></div>}
    {history.tag === "ready" && <>
      {history.data.transactions.length === 0 ? <p className="empty-state">{filtered ? "No transactions match these filters." : "No transactions recorded."}</p> : <>
        <div className="history-mobile"><ul>{history.data.transactions.map((row) => <li key={row.id}>
          <div className="history-card-heading"><MerchantMark row={row} /><div><Link href={`/transactions/${row.id}`}>{counterparty(row)}</Link><p><DateLabel value={row.occurred_on} /></p></div><TransactionStatus status={row.status} /></div>
          <p><Money amount={row.amount} currency={row.currency} direction={row.transaction_kind === "transfer" ? "neutral" : row.direction} /></p>
          <div className="history-card-meta"><p>{row.direction === "outflow" ? "Money out" : "Money in"} · {kinds[row.transaction_kind]}</p><p>{payment(row)}</p></div>
        </li>)}</ul></div>
        <div className="history-desktop"><table><caption className="sr-only">Transaction history</caption>
          <colgroup><col className="date-column" /><col className="merchant-column" /><col className="amount-column" /><col /><col /><col className="payment-column" /><col /></colgroup>
          <thead><tr><th scope="col">Date</th><th scope="col">Merchant / Source</th><th scope="col" className="money">Amount</th><th scope="col">Direction</th><th scope="col">Kind</th><th scope="col">Payment</th><th scope="col">Status</th></tr></thead>
          <tbody>{history.data.transactions.map((row) => <tr key={row.id}>
            <td><Link className="date-link" href={`/transactions/${row.id}`}><DateLabel value={row.occurred_on} /></Link></td>
            <td><span className="merchant-cell"><MerchantMark row={row} /><span>{counterparty(row)}</span></span></td>
            <td><Money amount={row.amount} currency={row.currency} direction={row.transaction_kind === "transfer" ? "neutral" : row.direction} /></td>
            <td>{row.direction === "outflow" ? "Money out" : "Money in"}</td><td>{kinds[row.transaction_kind]}</td><td>{payment(row)}</td><td><TransactionStatus status={row.status} /></td>
          </tr>)}</tbody>
        </table></div>
      </>}
      <div className="history-footer"><nav aria-label="History pages">
        <button type="button" aria-label="Newest page" disabled={state.historyPage === 0} onClick={() => { void loadHistory(); }}>Newest</button>
        <button type="button" aria-label="Previous page" disabled={state.historyPage === 0} onClick={() => { void previousHistory(); }}>Previous</button>
        <button type="button" aria-label="Next page" disabled={!history.data.next_cursor} onClick={() => { void nextHistory(); }}>Next</button>
        <span className="page-number">Page {state.historyPage + 1}</span>
      </nav><details className="history-help"><summary>About this history</summary><p>Pages can change when transactions are added or edited. Refresh to return to the newest page. Payment method names are current labels, not historical snapshots.</p></details></div>
    </>}
    {state.refs.methods.tag === "failed" && <p className="field-help">Payment methods could not be loaded. <button className="text-button" type="button" disabled={methodsCooling} onClick={refreshMethods}>Retry payment methods</button></p>}
  </section>;
}
