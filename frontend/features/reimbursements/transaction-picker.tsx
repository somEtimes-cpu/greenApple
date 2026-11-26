"use client";

import { useEffect, useState } from "react";
import { Button } from "../../components/ui/button";
import { Sheet } from "../../components/ui/dialog";
import { Field, Input } from "../../components/ui/field";
import { InlineNotice } from "../../components/ui/inline-notice";
import { Money } from "../../components/ui/money";
import { listTransactions } from "../transactions/api";
import { HistoryFiltersSchema, type HistoryFilters } from "../transactions/history-filters";
import type { TransactionList, TransactionSummary } from "../transactions/contracts";
import { ApiFailure } from "../../lib/api";
import { claimError } from "./api";
import type { MemberKind } from "./contracts";
import { MemberAmountForm } from "./members";
import { useClaims } from "./session";

export function TransactionPicker({
  kind,
  currency,
  disabled,
  error,
  onAdd,
  onClose,
}: {
  kind: MemberKind;
  currency: string;
  disabled: boolean;
  error: string;
  onAdd: (id: string, input: unknown) => void;
  onClose: () => void;
}) {
  const { request, ledger } = useClaims();
  const [dates, setDates] = useState({ date_from: "", date_to: "" });
  const [filters, setFilters] = useState<HistoryFilters>({
    direction: kind === "expenses" ? "outflow" : "inflow",
  });
  const [merchant, setMerchant] = useState("");
  const [cursor, setCursor] = useState<string>();
  const [page, setPage] = useState<TransactionList | null>(null);
  const [selected, setSelected] = useState<TransactionSummary | null>(null);
  const [readError, setReadError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    void listTransactions(request, ledger.id, controller.signal, cursor, filters)
      .then((value) => {
        if (!controller.signal.aborted) setPage(value);
      })
      .catch((failure: unknown) => {
        if (
          !controller.signal.aborted &&
          !(failure instanceof ApiFailure && failure.kind === "cancelled")
        )
          setReadError(claimError(failure));
      });
    return () => controller.abort();
  }, [request, ledger.id, cursor, filters, revision]);
  function read(next?: string) {
    setPage(null);
    setSelected(null);
    setReadError("");
    setCursor(next);
    setRevision((value) => value + 1);
  }
  const rows =
    page?.transactions.filter(
      (tx) =>
        tx.status === "confirmed" &&
        tx.currency === currency &&
        tx.direction === filters.direction &&
        (tx.merchant_display_name ?? tx.source_name ?? tx.transaction_kind)
          .toLowerCase()
          .includes(merchant.trim().toLowerCase()),
    ) ?? [];
  return (
    <Sheet
      open
      title={kind === "expenses" ? "Add expenses" : "Add reimbursement"}
      onClose={onClose}
    >
      <form
        className="claim-form"
        aria-label="Find transactions"
        onSubmit={(event) => {
          event.preventDefault();
          const parsed = HistoryFiltersSchema.safeParse({
            direction: filters.direction,
            ...(dates.date_from ? { date_from: dates.date_from } : {}),
            ...(dates.date_to ? { date_to: dates.date_to } : {}),
          });
          if (!parsed.success) {
            setReadError("Choose a valid date range.");
            return;
          }
          read();
          setFilters(parsed.data);
        }}
      >
        <fieldset disabled={disabled}>
          <div className="claim-columns">
            {(["date_from", "date_to"] as const).map((field) => (
              <Field key={field} label={field === "date_from" ? "From date" : "To date"}>
                <Input
                  type="date"
                  value={dates[field]}
                  onChange={(event) => setDates({ ...dates, [field]: event.target.value })}
                />
              </Field>
            ))}
          </div>
          <Button variant="secondary" type="submit">
            Apply dates
          </Button>
        </fieldset>
      </form>
      <Field label="Merchant" hint="Searches this page only. Use Next transactions to see more.">
        <Input
          type="search"
          value={merchant}
          disabled={disabled}
          onChange={(event) => {
            setMerchant(event.target.value);
            setSelected(null);
          }}
        />
      </Field>
      {readError ? (
        <InlineNotice tone="error">
          {readError}
          <Button variant="quiet" onClick={() => read(cursor)}>
            Retry
          </Button>
        </InlineNotice>
      ) : !page ? (
        <p role="status">Loading transactions…</p>
      ) : (
        <>
          <ul className="claim-picker-list">
            {rows.map((tx) => (
              <li key={tx.id}>
                <Button
                  variant="quiet"
                  disabled={disabled}
                  aria-pressed={selected?.id === tx.id}
                  onClick={() => setSelected(tx)}
                >
                  <span>
                    {tx.merchant_display_name ?? tx.source_name ?? tx.transaction_kind}
                    <time dateTime={tx.occurred_on}>{tx.occurred_on}</time>
                  </span>
                  <Money amount={tx.amount} currency={tx.currency} />
                </Button>
              </li>
            ))}
          </ul>
          {!rows.length && <p>No matching transactions on this page.</p>}
          <div className="claim-actions">
            {cursor && (
              <Button variant="quiet" disabled={disabled} onClick={() => read()}>
                First transactions
              </Button>
            )}
            {page.next_cursor && (
              <Button
                variant="secondary"
                disabled={disabled}
                onClick={() => read(page.next_cursor!)}
              >
                Next transactions
              </Button>
            )}
          </div>
        </>
      )}
      {selected && (
        <section aria-label="Selected transaction">
          <h3>
            {selected.merchant_display_name ?? selected.source_name ?? selected.transaction_kind}
          </h3>
          <MemberAmountForm
            key={selected.id}
            kind={kind}
            currency={currency}
            initialAmount={selected.amount}
            disabled={disabled}
            onSave={(input) => onAdd(selected.id, input)}
          />
        </section>
      )}
      {error && <InlineNotice tone="error">{error}</InlineNotice>}
    </Sheet>
  );
}
