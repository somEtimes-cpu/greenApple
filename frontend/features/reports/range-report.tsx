"use client";

import { useId, useState, type ReactNode } from "react";
import Link from "next/link";
import { BarFill, BarList, categoryBarValue } from "../../components/ui/bar-list";
import { Button } from "../../components/ui/button";
import { RollingMoney } from "../../components/ui/rolling-money";
import { isZeroMoney } from "../../components/ui/format-money";
import { InstrumentPanel } from "../../components/ui/instrument-panel";
import { useReadCooldown } from "../transactions/workspace";
import { useRangeReport } from "./use-range-report";
import { GroupPayments } from "./group-payments";
import type {
  CashFlow,
  PersonalSpending,
  MerchantSpending,
  ReportSelection,
} from "./range-contracts";

function Figure({ amount, currency, name }: { amount: string; currency: string; name: string }) {
  return (
    <RollingMoney memoryKey={`analysis:${currency}:${name}`} amount={amount} currency={currency} />
  );
}
function TableRegion({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="report-table-scroll" role="region" aria-label={label} tabIndex={0}>
      {children}
    </div>
  );
}
export function CashFlowDetails({
  report,
  summary = true,
  bars,
}: {
  report: CashFlow;
  summary?: boolean;
  bars: Map<string, number>;
}) {
  return (
    <>
      {report.currencies.map((c) => {
        // Scale geometry only; the table renders the server amounts unchanged.
        const maximum = c.months.reduce(
          (max, month) =>
            [month.inflows, month.outflows].reduce((largest, amount) => {
              const units = BigInt(amount.replace(".", ""));
              return units > largest ? units : largest;
            }, max),
          BigInt(0),
        );
        return (
          <section
            key={c.currency}
            aria-label={`${c.currency} monthly cash flow details`}
            className="report-analysis-section"
          >
            <h2>{c.currency} cash flow by month</h2>
            {summary && (
              <InstrumentPanel
                memoryKey="range-cash"
                label={`${c.currency} cash flow totals`}
                readouts={[
                  { label: "Inflows", amount: c.inflows, currency: c.currency },
                  { label: "Outflows", amount: c.outflows, currency: c.currency },
                  { label: "Net cash flow", amount: c.net, currency: c.currency, signed: true },
                ]}
              />
            )}
            <div className="report-analysis-grid">
              <ul className="cash-month-bars" aria-label={`${c.currency} inflow and outflow chart`}>
                {c.months.map((month, index) => (
                  <li key={month.month}>
                    <h3>{month.month}</h3>
                    {(["inflows", "outflows"] as const).map((field) => (
                      <div key={field} className={`cash-bar cash-bar-${field}`}>
                        <span>{field === "inflows" ? "Inflows" : "Outflows"}</span>
                        <BarFill
                          value={categoryBarValue(month[field], maximum)}
                          index={index}
                          memoryKey={`${c.currency}:${month.month}:${field}`}
                          previousValues={bars}
                        />
                      </div>
                    ))}
                  </li>
                ))}
              </ul>
              <TableRegion label={`${c.currency} cash flow table`}>
                <table className="report-table">
                  <caption>{c.currency} cash flow: actual payment dates</caption>
                  <thead>
                    <tr>
                      <th scope="col">Month</th>
                      <th scope="col">Inflows</th>
                      <th scope="col">Outflows</th>
                      <th scope="col">Net</th>
                    </tr>
                  </thead>
                  <tbody>
                    {c.months.map((month) => (
                      <tr key={month.month}>
                        <th scope="row">{month.month}</th>
                        {(["inflows", "outflows", "net"] as const).map((field) => (
                          <td key={field}>
                            <Figure
                              amount={month[field]}
                              currency={c.currency}
                              name={`cash:${month.month}:${field}`}
                            />
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
                <table className="report-table">
                  <caption>{c.currency} transfers — not counted in cash flow</caption>
                  <thead>
                    <tr>
                      <th scope="col">Month</th>
                      <th scope="col">Transfers in</th>
                      <th scope="col">Transfers out</th>
                    </tr>
                  </thead>
                  <tbody>
                    {c.months.map((month) => (
                      <tr key={month.month}>
                        <th scope="row">{month.month}</th>
                        {(["transfers_in", "transfers_out"] as const).map((field) => (
                          <td key={field}>
                            <Figure
                              amount={month[field]}
                              currency={c.currency}
                              name={`${month.month}:${field}`}
                            />
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                  <tfoot>
                    <tr>
                      <th scope="row">Total, not counted</th>
                      <td>
                        <Figure amount={c.transfers_in} currency={c.currency} name="transfers-in" />
                      </td>
                      <td>
                        <Figure
                          amount={c.transfers_out}
                          currency={c.currency}
                          name="transfers-out"
                        />
                      </td>
                    </tr>
                  </tfoot>
                </table>
              </TableRegion>
            </div>
          </section>
        );
      })}
    </>
  );
}
export function PersonalSpendingDetails({
  report,
  merchants,
  bars,
}: {
  report: PersonalSpending;
  merchants: MerchantSpending;
  bars: Map<string, number>;
}) {
  const [adjustmentsOpen, setAdjustmentsOpen] = useState(false);
  const adjustmentsId = useId();
  return (
    <>
      <p className="field-help">
        Linked refunds and reimbursements adjust the original expense period, even when paid later.
      </p>
      {report.currencies.map((c) => (
        <section
          key={c.currency}
          aria-label={`${c.currency} personal spending`}
          className="report-analysis-section"
        >
          <h2>{c.currency} personal spending</h2>
          <InstrumentPanel
            memoryKey="range-personal"
            label={`${c.currency} personal spending totals`}
            readouts={[
              { label: "Gross spending", amount: c.gross, currency: c.currency },
              { label: "Refunds", amount: c.refunds, currency: c.currency },
              { label: "Reimbursements", amount: c.reimbursements, currency: c.currency },
              { label: "Personal spending net", amount: c.net, currency: c.currency },
            ]}
          />
          {c.over_adjusted && (
            <p className="field-help">
              Credits exceed gross spending in one or more categories; negative net amounts are
              retained.
            </p>
          )}
          {!isZeroMoney(c.unattributed_reimbursement) && (
            <p>
              Over-payment, not attributed to spending:{" "}
              <Figure
                amount={c.unattributed_reimbursement}
                currency={c.currency}
                name="overpayment"
              />
              . This is the excess for the linked groups, not an amount to add across periods.
            </p>
          )}
          <div className="report-analysis-grid">
            <BarList
              label={`${c.currency} category personal spending net`}
              amountLabel="Net"
              currency={c.currency}
              previousValues={bars}
              items={c.categories.map((row) => ({
                id: row.category_id,
                label: (
                  <span className={row.is_unclassified ? "unclassified" : undefined}>
                    {row.is_unclassified ? "Unclassified" : row.name}
                  </span>
                ),
                amount: row.net,
                detail: row.net.startsWith("-") ? "Credit exceeds spending" : undefined,
              }))}
            />
            <TableRegion label={`${c.currency} personal spending table`}>
              <table className="report-table">
                <caption>{c.currency} personal spending by category</caption>
                <thead>
                  <tr>
                    <th scope="col">Category</th>
                    {["Gross", "Refunds", "Reimbursements", "Net"].map((label) => (
                      <th scope="col" key={label}>
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {c.categories.map((row) => (
                    <tr key={row.category_id}>
                      <th scope="row" className={row.is_unclassified ? "unclassified" : undefined}>
                        {row.is_unclassified ? "Unclassified" : row.name}
                      </th>
                      {(["gross", "refunds", "reimbursements", "net"] as const).map((field) => (
                        <td key={field}>
                          <Figure
                            amount={row[field]}
                            currency={c.currency}
                            name={`${row.category_id}:${field}`}
                          />
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr>
                    <th scope="row">Total</th>
                    {(["gross", "refunds", "reimbursements", "net"] as const).map((field) => (
                      <td key={field}>
                        <Figure
                          amount={c[field]}
                          currency={c.currency}
                          name={`spending-total:${field}`}
                        />
                      </td>
                    ))}
                  </tr>
                </tfoot>
              </table>
              {!c.categories.some((row) => row.is_unclassified) && (
                <p>No Unclassified spending in this range.</p>
              )}
            </TableRegion>
          </div>
        </section>
      ))}
      <div className="report-adjustments">
        <Button
          variant="quiet"
          className="report-disclosure"
          aria-expanded={adjustmentsOpen}
          aria-controls={adjustmentsId}
          onClick={() => setAdjustmentsOpen((open) => !open)}
        >
          <span aria-hidden="true">{adjustmentsOpen ? "▾" : "▸"}</span>
          Adjustments
        </Button>
        <div id={adjustmentsId} hidden={!adjustmentsOpen}>
          {report.truncated && (
            <p>Showing the first 200 adjustments. Totals include all adjustments.</p>
          )}
          {report.adjustments.length === 0 ? (
            <p>No linked adjustments in this range.</p>
          ) : (
            <ul className="report-adjustment-list" aria-label="Linked adjustments">
              {report.adjustments.map((a) => (
                <li key={`${a.original_transaction_id}:${a.relation_id ?? a.group_id}`}>
                  <h3>
                    {a.relation_id ? "Refund" : "Reimbursement"}{" "}
                    <Figure
                      amount={a.amount}
                      currency={a.currency}
                      name={`adjustment:${a.original_transaction_id}:${a.relation_id ?? a.group_id}`}
                    />
                  </h3>
                  <p>
                    <Link href={`/transactions/${a.original_transaction_id}`}>
                      Original expense, {a.original_date}
                    </Link>
                  </p>
                  {a.counterpart_transaction_id ? (
                    <p>
                      <Link href={`/transactions/${a.counterpart_transaction_id}`}>
                        Refund transaction, {a.counterpart_date}
                      </Link>
                    </p>
                  ) : (
                    <p>
                      Latest payment: {a.counterpart_date}. Pooled across the{" "}
                      <Link href={`/reimbursements/${a.group_id}`}>reimbursement group</Link>.
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
          {[...new Set(report.adjustments.flatMap((a) => (a.group_id ? [a.group_id] : [])))].map(
            (id) => (
              <GroupPayments key={id} groupId={id} />
            ),
          )}
        </div>
      </div>
      {merchants.currencies.map((c) => (
        <section
          key={c.currency}
          aria-label={`${c.currency} merchants`}
          className="report-analysis-section"
        >
          <h2>Top merchants by personal spending ({c.currency})</h2>
          <BarList
            label={`${c.currency} merchant personal spending net`}
            amountLabel="Net"
            currency={c.currency}
            previousValues={bars}
            items={c.merchants.map((m) => ({
              id: `merchant:${m.merchant_id ?? m.name}`,
              label: m.name,
              amount: m.net,
              detail: m.over_adjusted ? "Credit exceeds spending" : undefined,
            }))}
          />
          {c.truncated && <p>Showing the top 20 merchants for this currency.</p>}
        </section>
      ))}
    </>
  );
}
export function RangeReport({
  selection,
  summary = true,
  retry = 0,
  controls,
}: {
  selection: ReportSelection;
  summary?: boolean;
  retry?: number;
  controls?: (cooling: boolean) => ReactNode;
}) {
  const [attempt, setAttempt] = useState(0);
  const state = useRangeReport(selection, retry + attempt);
  const cooling = useReadCooldown(state.retryAt);
  const [bars] = useState(() => new Map<string, number>());
  const currencies =
    state.tag === "ready"
      ? state.data.view === "cash-flow"
        ? state.data.cash.currencies
        : state.data.spending.currencies
      : [];
  return (
    <>
      {controls?.(cooling)}
      <div className="report-analysis">
        {state.tag === "loading" && <p aria-live="polite">Loading analysis…</p>}
        {state.tag === "failed" && (
          <div role="alert">
            <p>{state.error}</p>
            <button
              type="button"
              aria-disabled={cooling}
              onClick={() => {
                if (!cooling) setAttempt((n) => n + 1);
              }}
            >
              Retry analysis
            </button>
          </div>
        )}
        {state.tag === "ready" && (
          <>
            {currencies.length > 1 && summary && <p>Currencies are shown separately.</p>}
            {currencies.length === 0 && <p>No contributing transactions in this range.</p>}
            {state.data.view === "cash-flow" ? (
              <CashFlowDetails report={state.data.cash} summary={summary} bars={bars} />
            ) : (
              <PersonalSpendingDetails
                report={state.data.spending}
                merchants={state.data.merchants}
                bars={bars}
              />
            )}
          </>
        )}
      </div>
    </>
  );
}
