"use client";
import Link from "next/link";
import { useEffect, useState, useSyncExternalStore } from "react";
import { useReadCooldown, useTransactionWorkspace } from "./workspace";
import type { TransactionSummary } from "./contracts";
import { historyFilterDraft, selectedHistoryIds, type HistoryFilterField } from "./history-filters";
import { HistoryFilterForm } from "./history-filter-form";
import { useHistoryUrl } from "./use-history-url";
import { TransactionHeading } from "./page-heading";
import { paymentLabel } from "./references";
import { Icon } from "../../components/icon";
import { Button } from "../../components/ui/button";
import { EmptyState } from "../../components/ui/empty-state";
import { HistoryGroups } from "./history-groups";
import { Sheet } from "../../components/ui/dialog";
import { TransactionDetailView } from "./detail";
import { ReceiptDetail } from "./receipt-detail";
import { InstrumentPanel } from "../../components/ui/instrument-panel";
import { otherCurrenciesLabel, useMonthSummary } from "../reports/use-month-summary";
import { useNavigationTransition, withViewTransition } from "../../lib/navigation-transition";
import { useWideLayout } from "../../lib/use-wide-layout";
import { historyCapture } from "./history-motion";
import { TransactionForm } from "./transaction-form";

const noRows: TransactionSummary[] = [];
const phoneWidth = "(max-width: 767px)";
/** History's phone layout, shared with the iPhone app: slips that open as a receipt. */
function usePhoneWidth() {
  return useSyncExternalStore(
    (changed) => {
      const query = window.matchMedia?.(phoneWidth);
      query?.addEventListener?.("change", changed);
      return () => query?.removeEventListener?.("change", changed);
    },
    () => !!window.matchMedia?.(phoneWidth).matches,
    () => false,
  );
}

export function TransactionHistory() {
  const navigate = useNavigationTransition();
  const wide = useWideLayout();
  useHistoryUrl();
  const {
    state,
    loadHistory,
    loadMoreHistory,
    updateHistoryFilterDraft,
    applyHistoryFilters,
    clearHistoryFilters,
    refreshMethods,
    closeDetail,
  } = useTransactionWorkspace();
  const [filtersOpen, setFiltersOpen] = useState(false);
  const phone = usePhoneWidth();
  const [selected, setSelected] = useState<{
    id: string;
    ledgerId: string;
    editing?: boolean;
  } | null>(null);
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
  useEffect(() => {
    if (state.tag === "ready" && ledgerId && state.history.tag === "idle") void loadHistory();
  }, [state.tag, state.history.tag, ledgerId, loadHistory]);
  if (state.tag !== "ready" || !state.ledger)
    return <p>Select an available ledger to see transactions.</p>;
  const history = state.history;
  const filters = state.historyFilters;
  const filtered = Object.values(filters).some((value) => value !== undefined);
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
  function filterLabel(field: HistoryFilterField, value: string): string {
    if (field === "category_id") return categoryLabel(value);
    if (field === "merchant_id")
      return state.historyMerchantLabels[value] ?? "Selected merchant unavailable";
    if (field === "payment_method_id")
      return methods.has(value)
        ? paymentLabel(methods.get(value)!)
        : "Selected payment method unavailable";
    if (field === "direction") return value === "inflow" ? "Money in" : "Money out";
    if (field === "date_from" || field === "date_to")
      return `${field === "date_from" ? "From" : "To"} ${value}`;
    if (field === "has_evidence") return value === "true" ? "Has a receipt" : "No receipt";
    if (field === "refund_linked") return value === "true" ? "Refund linked" : "No refund linked";
    if (field === "status")
      return value === "voided" ? "Voided only" : value === "all" ? "Including voided" : "Active";
    const labels: Partial<Record<HistoryFilterField, string>> = {
      merchant_q: "Name contains",
      amount_min: "Minimum amount",
      amount_max: "Maximum amount",
      reimbursement: "Reimbursement",
      kind: "Type",
    };
    const shown =
      field === "reimbursement"
        ? value.replaceAll("_", " ")
        : field === "kind"
          ? value[0].toUpperCase() + value.slice(1)
          : value;
    return `${labels[field]}: ${shown}`;
  }
  async function removeFilter(field: HistoryFilterField, value: string) {
    if (cooling) return;
    const next = historyFilterDraft(filters);
    const current = filters[field];
    updateHistoryFilterDraft({
      ...next,
      [field]: Array.isArray(current) ? current.filter((id) => id !== value) : "",
    });
    await applyHistoryFilters();
  }
  function editSelected() {
    if (!selected) return;
    withViewTransition(
      () => setSelected({ ...selected, editing: true }),
      historyCapture({ id: selected.id, destination: "surface" }),
    );
  }
  function closePanel() {
    if (!selected) return;
    if (selected.editing) {
      const discard = document.querySelector<HTMLButtonElement>(
        ".transaction-sheet [data-discard-transaction]",
      );
      if (discard) discard.click();
      else
        withViewTransition(
          () => {
            closeDetail();
            setSelected({ ...selected, editing: false });
          },
          historyCapture({ id: selected.id, destination: "surface" }),
        );
      return;
    }
    const id = selected.id;
    withViewTransition(
      () => {
        closeDetail();
        setSelected(null);
      },
      historyCapture({ id, destination: "row", returnFocus: true }),
    );
  }
  const filterForm = (
    <HistoryFilterForm
      cooling={cooling}
      expanded={filtersOpen}
      onApplied={() => setFiltersOpen(false)}
      onInvalid={() => setFiltersOpen(true)}
    />
  );
  return (
    <section
      className="transaction-history"
      aria-labelledby="history-heading"
      data-history-ready={history.tag === "ready" || history.tag === "failed"}
    >
      <div className="page-toolbar page-band">
        <TransactionHeading id="history-heading">History</TransactionHeading>
        <Button className="history-filter-trigger" onClick={() => setFiltersOpen(true)}>
          <Icon name="filter" />
          <span>Filter</span>
        </Button>
      </div>
      {/* Phones keep History for finding a payment; totals live in Reports. */}
      {history.tag !== "idle" && wide && (
        <HistoryMonthSummary currency={state.ledger.base_currency} />
      )}
      <div className="history-filter-bar">{!filtersOpen && filterForm}</div>
      {filtersOpen && (
        <Sheet
          open
          title="Filter history"
          className="history-filter-sheet"
          onClose={() => setFiltersOpen(false)}
        >
          {filterForm}
        </Sheet>
      )}
      {filtered && (
        <ul className="filter-chips" aria-label="Applied filters">
          {(Object.keys(filters) as HistoryFilterField[]).flatMap((field) =>
            selectedHistoryIds(filters[field]).map((value) => {
              const label = filterLabel(field, value);
              return (
                <li key={`${field}:${value}`}>
                  <Button
                    variant="quiet"
                    aria-label={`Remove ${label} filter`}
                    aria-disabled={cooling}
                    onClick={() => {
                      void removeFilter(field, value);
                    }}
                  >
                    {label}
                    <span aria-hidden="true"> ×</span>
                  </Button>
                </li>
              );
            }),
          )}
        </ul>
      )}
      {filtered && (
        <p className="field-help history-result-status" role="status" aria-atomic="true">
          {history.tag === "ready"
            ? `${history.data.transactions.length} ${filtered ? "matching " : ""}transaction${history.data.transactions.length === 1 ? "" : "s"}${state.historyMore.tag === "loading" ? " Loading more…" : ""}`
            : history.tag === "failed"
              ? "Couldn’t load history."
              : "Loading transactions…"}
        </p>
      )}
      {(history.tag === "loading" || history.tag === "idle") && (
        <p className="empty-state">Loading transactions…</p>
      )}
      {history.tag === "failed" && (
        <div role="alert">
          <p>{history.error}</p>
          {cooling && <p>Give it a moment, then try again.</p>}
          <Button
            disabled={cooling}
            onClick={() => {
              void loadHistory();
            }}
          >
            Reload from newest
          </Button>
        </div>
      )}
      <HistoryGroups
        key={ledgerId}
        rows={history.tag === "ready" ? history.data.transactions : noRows}
        timezone={state.ledger.timezone}
        ledgerId={ledgerId}
        voidedId={
          state.detail.tag === "ready" && state.detail.data.status === "voided"
            ? state.detail.data.id
            : undefined
        }
        selectedId={selected && selected.ledgerId === ledgerId ? selected.id : undefined}
        washes={!(phone && selected)}
        payment={payment}
        onOpen={(event, id) => {
          if (
            event.button === 0 &&
            !event.metaKey &&
            !event.ctrlKey &&
            !event.shiftKey &&
            !event.altKey
          ) {
            if (phone || window.matchMedia("(min-width: 1024px)").matches) {
              event.preventDefault();
              withViewTransition(
                () => setSelected({ id, ledgerId: state.ledger!.id }),
                historyCapture({ id, destination: "surface" }),
              );
            } else if (navigate) {
              event.preventDefault();
              navigate(
                `/transactions/${id}`,
                undefined,
                historyCapture({ id, destination: "surface" }),
              );
            }
          }
        }}
      />

      {history.tag === "ready" && (
        <>
          {history.data.transactions.length === 0 && (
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
                    Add a payment
                  </Link>
                ) : null
              }
            >
              {filtered
                ? "Nothing matches these filters."
                : "No transactions yet. Add one, or add a receipt and we’ll draft it."}
            </EmptyState>
          )}
          {state.historyMore.tag === "failed" && (
            <div role="alert">
              <p>{state.historyMore.error}</p>
              {cooling && <p>Give it a moment before loading more.</p>}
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
          Couldn’t load payment methods.{" "}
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
          title={selected.editing ? "Edit transaction" : "Transaction detail"}
          className={`transaction-sheet ${phone && !selected.editing ? "receipt-sheet" : "glass glass-strong"}`}
          onClose={closePanel}
          fallbackFocus={document.getElementById("history-heading")}
        >
          {selected.editing ? (
            <>
              <TransactionHeading>Edit transaction</TransactionHeading>
              <TransactionForm
                transactionId={selected.id}
                onHistory={() => {
                  withViewTransition(
                    () => {
                      closeDetail();
                      setSelected(null);
                    },
                    historyCapture({ id: selected.id, destination: "row", returnFocus: true }),
                  );
                }}
                onSaved={() => {
                  withViewTransition(
                    () => setSelected({ ...selected, editing: false }),
                    historyCapture({ id: selected.id, destination: "surface" }),
                  );
                }}
                onDiscard={() => {
                  withViewTransition(
                    () => setSelected({ ...selected, editing: false }),
                    historyCapture({ id: selected.id, destination: "surface" }),
                  );
                }}
              />
            </>
          ) : phone ? (
            <ReceiptDetail transactionId={selected.id} onBack={closePanel} onEdit={editSelected} />
          ) : (
            <TransactionDetailView
              transactionId={selected.id}
              onBack={closePanel}
              onEdit={editSelected}
            />
          )}
        </Sheet>
      )}
    </section>
  );
}

function HistoryMonthSummary({ currency }: { currency: string }) {
  const summary = useMonthSummary();
  return (
    <>
      {summary.tag === "ready" ? (
        <>
          <InstrumentPanel
            memoryKey="history-summary"
            label={`${new Intl.DateTimeFormat("en-US", { month: "long", timeZone: "UTC" }).format(new Date(`${summary.month}-01T12:00:00Z`))} summary`}
            readouts={[
              {
                label: "Money out",
                amount: summary.currency?.outflows ?? "0.0000",
                currency: currency,
              },
              {
                label: "Money in",
                amount: summary.currency?.inflows ?? "0.0000",
                currency: currency,
                signed: true,
              },
              {
                label: "Net",
                amount: summary.currency?.net ?? "0.0000",
                currency: currency,
                signed: true,
                tone:
                  summary.currency &&
                  !summary.currency.net.startsWith("-") &&
                  /[1-9]/.test(summary.currency.net)
                    ? "glow"
                    : undefined,
              },
            ]}
          />
          {summary.otherCurrencies > 0 && (
            <Link className="summary-caption" href="/reports">
              {otherCurrenciesLabel(summary.otherCurrencies)}
            </Link>
          )}
        </>
      ) : (
        <p className="summary-caption">
          {summary.tag === "unavailable"
            ? "Couldn’t load this month’s totals"
            : "Loading this month’s totals…"}
        </p>
      )}
    </>
  );
}
