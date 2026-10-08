"use client";
import Link from "next/link";
import { useEffect } from "react";
import { useReadCooldown, useTransactionWorkspace } from "./workspace";
import type { TransactionSummary } from "./contracts";
import { TransactionHeading } from "./page-heading";
const kinds = { purchase: "Purchase", income: "Income", refund: "Refund", reimbursement: "Reimbursement", transfer: "Transfer", adjustment: "Adjustment" };
function counterparty(row: TransactionSummary) { return (row.direction === "outflow" ? row.merchant_display_name : row.source_name) ?? "Not recorded"; }
export function TransactionHistory() {
  const { state, loadHistory, nextHistory, previousHistory } = useTransactionWorkspace();
  const ledgerId = state.ledger?.id;
  const cooling = useReadCooldown(state.history.tag === "failed" ? state.history.retryAt : 0);
  useEffect(() => { if (state.tag === "ready" && ledgerId && state.history.tag === "idle") void loadHistory(); }, [state.tag, state.history.tag, ledgerId, loadHistory]);
  if (state.tag !== "ready" || !state.ledger) return <p>Select an available ledger to see transactions.</p>;
  const history = state.history;
  return <section aria-labelledby="history-heading">
    <TransactionHeading id="history-heading">Transactions</TransactionHeading>
    {!state.readOnly && <Link href="/transactions/new">New transaction</Link>}
    <p>Pages can change when transactions are added or edited. Refresh to return to the newest page.</p>
    <button type="button" onClick={() => { void loadHistory(); }} disabled={history.tag === "loading" || cooling}>Refresh history</button>
    {(history.tag === "loading" || history.tag === "idle") && <p role="status">Loading transactions…</p>}
    {history.tag === "failed" && <div role="alert"><p>{history.error}</p>{cooling && <p>Wait briefly before retrying this read.</p>}<button type="button" disabled={cooling} onClick={() => { void loadHistory(); }}>Start over at newest</button></div>}
    {history.tag === "ready" && <>
      {history.data.transactions.length === 0 ? <p>No transactions recorded.</p> : <>
        <div className="history-mobile"><ul>{history.data.transactions.map((row) => <li key={row.id}>
          <Link href={`/transactions/${row.id}`}>{row.occurred_on} — {counterparty(row)}</Link>
          <p>{row.currency} {row.amount}</p><p>{row.direction === "outflow" ? "Money out" : "Money in"} · {kinds[row.transaction_kind]}</p>
          <p>{row.status === "voided" ? "Voided" : "Confirmed"}</p>
        </li>)}</ul></div>
        <div className="history-desktop"><table><caption>Transaction history</caption><thead><tr><th scope="col">Business date</th><th scope="col">Counterparty</th><th scope="col">Amount</th><th scope="col">Direction</th><th scope="col">Kind</th><th scope="col">Status</th></tr></thead>
          <tbody>{history.data.transactions.map((row) => <tr key={row.id}><td><Link href={`/transactions/${row.id}`}>{row.occurred_on}</Link></td><td>{counterparty(row)}</td><td>{row.currency} {row.amount}</td><td>{row.direction === "outflow" ? "Money out" : "Money in"}</td><td>{kinds[row.transaction_kind]}</td><td>{row.status === "voided" ? "Voided" : "Confirmed"}</td></tr>)}</tbody>
        </table></div>
      </>}
      <nav aria-label="History pages"><button type="button" disabled={state.historyPage === 0} onClick={() => { void previousHistory(); }}>Previous page</button><span>Page {state.historyPage + 1}</span><button type="button" disabled={!history.data.next_cursor} onClick={() => { void nextHistory(); }}>Next page</button><button type="button" disabled={state.historyPage === 0} onClick={() => { void loadHistory(); }}>Newest page</button></nav>
    </>}
  </section>;
}
