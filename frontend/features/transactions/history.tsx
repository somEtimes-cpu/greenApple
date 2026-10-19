"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useReadCooldown, useTransactionWorkspace } from "./workspace";
import type { TransactionSummary } from "./contracts";
import type { HistoryFilterDraft } from "./history-filters";
import { TransactionHeading } from "./page-heading";
import { paymentLabel } from "./references";
import { Button } from "../../components/ui/button";
import { EmptyState } from "../../components/ui/empty-state";
import { ListRow } from "../../components/ui/list-row";
import { Tag } from "../../components/ui/tag";
import { Sheet } from "../../components/ui/dialog";
import { TransactionDetailView } from "./detail";
import { Money } from "../../components/ui/money";

const kinds = {
  purchase: "Purchase",
  income: "Income",
  refund: "Refund",
  reimbursement: "Reimbursement",
  transfer: "Transfer",
  adjustment: "Adjustment",
};
const businessDate = new Intl.DateTimeFormat("en-US", {
  weekday: "short",
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});
function counterparty(row: TransactionSummary) {
  return (
    (row.direction === "outflow" ? row.merchant_display_name : row.source_name) ??
    kinds[row.transaction_kind]
  );
}
function dayLabel(value: string, timezone: string) {
  const today = new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  const yesterday = new Date(`${today}T12:00:00Z`);
  yesterday.setUTCDate(yesterday.getUTCDate() - 1);
  return value === today
    ? "Today"
    : value === yesterday.toISOString().slice(0, 10)
      ? "Yesterday"
      : businessDate.format(new Date(`${value}T12:00:00Z`));
}

export function TransactionHistory() {
  const {
    state,
    getSnapshot,
    loadHistory,
    loadMoreHistory,
    updateHistoryFilterDraft,
    applyHistoryFilters,
    clearHistoryFilters,
    refreshCategories,
    refreshMethods,
    closeDetail,
  } = useTransactionWorkspace();
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [selected, setSelected] = useState<{ id: string; ledgerId: string } | null>(null);
  const ledgerId = state.ledger?.id;
  const cooling = useReadCooldown(
    state.history.tag === "failed"
      ? state.history.retryAt
      : state.historyMore.tag === "failed"
        ? state.historyMore.retryAt
        : 0,
  );

  const methodsCooling = useReadCooldown(
    state.refs.methods.tag === "failed" ? state.refs.methods.retryAt : 0,
  );
  const categoriesCooling = useReadCooldown(
    state.refs.categories.tag === "failed" ? state.refs.categories.retryAt : 0,
  );
  useEffect(() => {
    if (state.tag === "ready" && ledgerId && state.history.tag === "idle") void loadHistory();
  }, [state.tag, state.history.tag, ledgerId, loadHistory]);
  if (state.tag !== "ready" || !state.ledger)
    return <p>Select an available ledger to see transactions.</p>;
  const history = state.history;
  const draft = state.historyFilterDraft;
  const errors = state.historyFilterErrors;
  const filters = state.historyFilters;
  const filtered = Object.values(filters).some((value) => value !== undefined);
  const categories = state.refs.categories.tag === "ready" ? state.refs.categories.data : [];
  const categoryLabel = (id: string) =>
    state.historyCategoryLabels[id.toLowerCase()] ?? "Selected category unavailable";
  const methods = new Map(
    state.refs.methods.tag === "ready"
      ? state.refs.methods.data.map((method) => [method.id.toLowerCase(), method])
      : [],
  );
  function payment(row: TransactionSummary) {
    if (row.payment_method_id === null) return null;
    const method = methods.get(row.payment_method_id.toLowerCase());
    return method
      ? paymentLabel(method)
      : state.refs.methods.tag === "loading"
        ? "Loading payment method…"
        : "Payment method unavailable";
  }
  const groups = new Map<string, TransactionSummary[]>();
  if (history.tag === "ready")
    for (const row of history.data.transactions) {
      const group = groups.get(row.occurred_on);
      if (group) group.push(row);
      else groups.set(row.occurred_on, [row]);
    }
  async function removeFilter(field: keyof HistoryFilterDraft) {
    if (cooling) return;
    updateHistoryFilterDraft({
      date_from: filters.date_from ?? "",
      date_to: filters.date_to ?? "",
      direction: filters.direction ?? "",
      category_id: filters.category_id ?? "",
      [field]: "",
    });
    await applyHistoryFilters();
  }
  function closePanel() {
    closeDetail();
    setSelected(null);
  }
  const filterForm = (
    <form
      className="history-filters"
      aria-label="Filter transaction history"
      autoComplete="off"
      noValidate
      onSubmit={async (event) => {
        event.preventDefault();
        if (cooling) return;
        const read = applyHistoryFilters();
        const currentErrors = getSnapshot().historyFilterErrors;
        const first = (["date_from", "date_to", "direction", "category_id"] as const).find(
          (field) => currentErrors[field],
        );
        if (first) document.getElementById(`history-${first}`)?.focus();
        else setFiltersOpen(false);
        await read;
      }}
    >
      <fieldset>
        <legend>Filter history</legend>
        <div className="history-filter-fields">
          {(["date_from", "date_to"] as const).map((field) => (
            <div className="form-field" key={field}>
              <label htmlFor={`history-${field}`}>
                {field === "date_from" ? "From date" : "To date"}
              </label>
              <input
                id={`history-${field}`}
                type="date"
                min="0001-01-01"
                max="9999-12-31"
                value={draft[field]}
                aria-invalid={!!errors[field]}
                aria-describedby={errors[field] ? `history-${field}-error` : undefined}
                onChange={(event) =>
                  updateHistoryFilterDraft({ ...draft, [field]: event.target.value })
                }
              />
              {errors[field] && (
                <p className="field-help" id={`history-${field}-error`}>
                  {errors[field]}
                </p>
              )}
            </div>
          ))}
          <div className="form-field">
            <label htmlFor="history-direction">Direction</label>
            <select
              id="history-direction"
              value={draft.direction}
              aria-invalid={!!errors.direction}
              aria-describedby={errors.direction ? "history-direction-error" : undefined}
              onChange={(event) =>
                updateHistoryFilterDraft({
                  ...draft,
                  direction: event.target.value as HistoryFilterDraft["direction"],
                })
              }
            >
              <option value="">All directions</option>
              <option value="outflow">Money out</option>
              <option value="inflow">Money in</option>
            </select>
            {errors.direction && (
              <p className="field-help" id="history-direction-error">
                {errors.direction}
              </p>
            )}
          </div>
          <div className="form-field">
            <label htmlFor="history-category_id">Category</label>
            <select
              id="history-category_id"
              value={draft.category_id}
              disabled={state.refs.categories.tag !== "ready"}
              aria-invalid={!!errors.category_id}
              aria-describedby={errors.category_id ? "history-category_id-error" : undefined}
              onChange={(event) =>
                updateHistoryFilterDraft({ ...draft, category_id: event.target.value })
              }
            >
              <option value="">All categories</option>
              {draft.category_id &&
                !categories.some(
                  (category) => category.id.toLowerCase() === draft.category_id.toLowerCase(),
                ) && <option value={draft.category_id}>{categoryLabel(draft.category_id)}</option>}
              {categories.map((category) => (
                <option key={category.id} value={category.id}>
                  {categoryLabel(category.id)}
                </option>
              ))}
            </select>
            {errors.category_id && (
              <p className="field-help" id="history-category_id-error">
                {errors.category_id}
              </p>
            )}
          </div>
        </div>
      </fieldset>
      {state.refs.categories.tag !== "ready" && (
        <p className="field-help" role="status">
          {state.refs.categories.tag === "loading" ? (
            "Loading categories…"
          ) : (
            <>
              Categories could not be loaded. Category selections are kept; date and direction
              filters remain available.{" "}
              <button
                className="text-button"
                type="button"
                disabled={categoriesCooling}
                onClick={refreshCategories}
              >
                Retry categories
              </button>
            </>
          )}
        </p>
      )}
      {Object.keys(errors).length > 0 && (
        <p role="alert">
          Review the filter fields. The applied filters and results have not changed.
        </p>
      )}
      <div className="history-filter-actions">
        <button className="button-primary" type="submit" aria-disabled={cooling}>
          Apply filters
        </button>
        <button
          type="button"
          aria-disabled={cooling}
          onClick={() => {
            if (!cooling) void clearHistoryFilters();
          }}
        >
          Clear filters
        </button>
      </div>
    </form>
  );
  return (
    <section className="transaction-history" aria-labelledby="history-heading">
      <div className="page-toolbar">
        <TransactionHeading id="history-heading">History</TransactionHeading>
        <Button className="mobile-filter-trigger" onClick={() => setFiltersOpen(true)}>
          Filter
        </Button>
      </div>
      <div className="history-filter-bar">{!filtersOpen && filterForm}</div>
      {filtersOpen && (
        <Sheet open title="Filter history" onClose={() => setFiltersOpen(false)}>
          {filterForm}
        </Sheet>
      )}
      {filtered && (
        <ul className="filter-chips" aria-label="Applied filters">
          {(Object.keys(filters) as (keyof HistoryFilterDraft)[]).map((field) => {
            const value = filters[field];
            const label =
              field === "category_id"
                ? categoryLabel(value!)
                : field === "direction"
                  ? value === "inflow"
                    ? "Money in"
                    : "Money out"
                  : `${field === "date_from" ? "From" : "To"} ${value}`;
            return (
              <li key={field}>
                <Button
                  variant="quiet"
                  aria-label={`Remove ${label} filter`}
                  aria-disabled={cooling}
                  onClick={() => {
                    void removeFilter(field);
                  }}
                >
                  {label}
                  <span aria-hidden="true"> ×</span>
                </Button>
              </li>
            );
          })}
        </ul>
      )}
      {filtered && (
        <p className="field-help history-result-status" role="status" aria-atomic="true">
          {history.tag === "ready"
            ? `${history.data.transactions.length} ${filtered ? "matching " : ""}transaction${history.data.transactions.length === 1 ? "" : "s"}${state.historyMore.tag === "loading" ? " Loading more…" : ""}`
            : history.tag === "failed"
              ? "History could not be loaded."
              : "Loading transactions…"}
        </p>
      )}
      {(history.tag === "loading" || history.tag === "idle") && (
        <p className="empty-state">Loading transactions…</p>
      )}
      {history.tag === "failed" && (
        <div role="alert">
          <p>{history.error}</p>
          {cooling && <p>Wait briefly before retrying this read.</p>}
          <Button
            disabled={cooling}
            onClick={() => {
              void loadHistory();
            }}
          >
            Start over at newest
          </Button>
        </div>
      )}
      {history.tag === "ready" && (
        <>
          {history.data.transactions.length === 0 ? (
            <EmptyState
              action={
                filtered ? (
                  <Button
                    variant="quiet"
                    aria-label="Show all transactions"
                    aria-disabled={cooling}
                    onClick={() => {
                      if (!cooling) void clearHistoryFilters();
                    }}
                  >
                    Clear filters
                  </Button>
                ) : !state.readOnly ? (
                  <Link className="ui-button ui-button-primary" href="/transactions/new">
                    New transaction
                  </Link>
                ) : null
              }
            >
              {filtered ? "No transactions match these filters." : "No transactions yet"}
            </EmptyState>
          ) : (
            <div className="history-days">
              {Array.from(groups, ([day, rows]) => (
                <section
                  className="history-day"
                  key={day}
                  aria-label={dayLabel(day, state.ledger!.timezone)}
                >
                  <h2>
                    <time dateTime={day}>{dayLabel(day, state.ledger!.timezone)}</time>
                  </h2>
                  <ul>
                    {rows.map((row) => (
                      <li key={row.id}>
                        <ListRow
                          title={
                            <Link
                              href={`/transactions/${row.id}`}
                              onClick={(event) => {
                                if (
                                  event.button === 0 &&
                                  !event.metaKey &&
                                  !event.ctrlKey &&
                                  !event.shiftKey &&
                                  !event.altKey &&
                                  window.matchMedia("(min-width: 1024px)").matches
                                ) {
                                  event.preventDefault();
                                  setSelected({ id: row.id, ledgerId: state.ledger!.id });
                                }
                              }}
                            >
                              {counterparty(row)}
                            </Link>
                          }
                          meta={
                            <>
                              <span>{payment(row)}</span>
                              <span className="transaction-tags">
                                {row.transaction_kind !== "purchase" && (
                                  <Tag>{kinds[row.transaction_kind]}</Tag>
                                )}
                                {row.status !== "confirmed" && <Tag>Voided</Tag>}
                              </span>
                            </>
                          }
                          trailing={
                            <Money
                              amount={row.amount}
                              currency={row.currency}
                              direction={
                                row.transaction_kind === "transfer" ? "neutral" : row.direction
                              }
                            />
                          }
                        />
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
            </div>
          )}
          {state.historyMore.tag === "failed" && (
            <div role="alert">
              <p>{state.historyMore.error}</p>
              {cooling && <p>Wait briefly before loading more.</p>}
            </div>
          )}
          {(history.data.next_cursor || state.historyPage > 0) && (
            <div className="history-footer">
              <Button
                aria-busy={state.historyMore.tag === "loading"}
                aria-disabled={
                  !history.data.next_cursor || state.historyMore.tag === "loading" || cooling
                }
                onClick={() => {
                  void loadMoreHistory();
                }}
              >
                Load more
              </Button>
            </div>
          )}
        </>
      )}
      {state.refs.methods.tag === "failed" && (
        <p className="field-help">
          Payment methods could not be loaded.{" "}
          <button
            className="text-button"
            type="button"
            disabled={methodsCooling}
            onClick={refreshMethods}
          >
            Retry payment methods
          </button>
        </p>
      )}
      {selected && selected.ledgerId === ledgerId && (
        <Sheet
          open
          hideTitle
          title="Transaction detail"
          onClose={closePanel}
          fallbackFocus={document.getElementById("history-heading")}
        >
          <TransactionDetailView transactionId={selected.id} onBack={closePanel} />
        </Sheet>
      )}
    </section>
  );
}
