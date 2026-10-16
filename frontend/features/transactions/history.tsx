"use client";
import Link from "next/link";
import { useEffect } from "react";
import { useReadCooldown, useTransactionWorkspace } from "./workspace";
import type { TransactionSummary } from "./contracts";
import { TransactionHeading } from "./page-heading";
import { paymentLabel } from "./references";
import { Icon } from "../../components/icon";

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
  const { state, loadHistory, nextHistory, previousHistory, refreshMethods } = useTransactionWorkspace();
  const ledgerId = state.ledger?.id;
  const cooling = useReadCooldown(state.history.tag === "failed" ? state.history.retryAt : 0);
  const methodsCooling = useReadCooldown(state.refs.methods.tag === "failed" ? state.refs.methods.retryAt : 0);
  useEffect(() => { if (state.tag === "ready" && ledgerId && state.history.tag === "idle") void loadHistory(); }, [state.tag, state.history.tag, ledgerId, loadHistory]);
  if (state.tag !== "ready" || !state.ledger) return <p>Select an available ledger to see transactions.</p>;
  const history = state.history;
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
        <button className="button" type="button" aria-label="Refresh history" onClick={() => { void loadHistory(); }} disabled={history.tag === "loading" || cooling}><Icon name="refresh" />Refresh</button>
        {!state.readOnly && <Link className="button button-primary" href="/transactions/new"><Icon name="plus" />New transaction</Link>}
      </div>
    </div>
    {(history.tag === "loading" || history.tag === "idle") && <p className="empty-state" role="status">Loading transactions…</p>}
    {history.tag === "failed" && <div role="alert"><p>{history.error}</p>{cooling && <p>Wait briefly before retrying this read.</p>}<button type="button" disabled={cooling} onClick={() => { void loadHistory(); }}>Start over at newest</button></div>}
    {history.tag === "ready" && <>
      {history.data.transactions.length === 0 ? <p className="empty-state">No transactions recorded.</p> : <>
        <div className="history-mobile"><ul>{history.data.transactions.map((row) => <li key={row.id}>
          <div className="history-card-heading"><MerchantMark row={row} /><div><Link href={`/transactions/${row.id}`}>{counterparty(row)}</Link><p><DateLabel value={row.occurred_on} /></p></div><TransactionStatus status={row.status} /></div>
          <p className={`money money-${row.direction}`}>{row.currency} {row.amount}</p>
          <div className="history-card-meta"><p>{row.direction === "outflow" ? "Money out" : "Money in"} · {kinds[row.transaction_kind]}</p><p>{payment(row)}</p></div>
        </li>)}</ul></div>
        <div className="history-desktop"><table><caption className="sr-only">Transaction history</caption>
          <colgroup><col className="date-column" /><col className="merchant-column" /><col className="amount-column" /><col /><col /><col className="payment-column" /><col /></colgroup>
          <thead><tr><th scope="col">Date</th><th scope="col">Merchant / Source</th><th scope="col" className="money">Amount</th><th scope="col">Direction</th><th scope="col">Kind</th><th scope="col">Payment</th><th scope="col">Status</th></tr></thead>
          <tbody>{history.data.transactions.map((row) => <tr key={row.id}>
            <td><Link className="date-link" href={`/transactions/${row.id}`}><DateLabel value={row.occurred_on} /></Link></td>
            <td><span className="merchant-cell"><MerchantMark row={row} /><span>{counterparty(row)}</span></span></td>
            <td className={`money money-${row.direction}`}>{row.currency} {row.amount}</td>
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
