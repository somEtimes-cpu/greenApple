"use client";
import Link from "next/link";
import { TransactionEvidenceSection } from "../evidence/transaction-evidence";
import { Money } from "../../components/ui/money";
import { useEffect, useState } from "react";
import { useReadCooldown, useTransactionWorkspace } from "./workspace";
import { ConfirmDialog } from "./confirm-dialog";
import { TransactionHeading } from "./page-heading";
import { Tag } from "../../components/ui/tag";
import { Button } from "../../components/ui/button";
import { ListRow } from "../../components/ui/list-row";
import { paymentLabel } from "./references";
import { allocationBalance } from "./money";
import { Chip } from "../../components/ui/chip";
export function TransactionDetailView({
  transactionId,
  onBack,
}: {
  transactionId: string;
  onBack?: () => void;
}) {
  const { state, loadDetail, voidDetail } = useTransactionWorkspace();
  const [confirm, setConfirm] = useState(false);
  const [trigger, setTrigger] = useState<{
    button: HTMLElement;
    heading: HTMLElement | null;
  } | null>(null);
  const ledgerId = state.ledger?.id;
  const cooling = useReadCooldown(state.detail.tag === "failed" ? state.detail.retryAt : 0);
  useEffect(() => {
    if (state.tag === "ready" && ledgerId) void loadDetail(transactionId);
  }, [state.tag, ledgerId, transactionId, loadDetail]);
  if (state.tag !== "ready" || !state.ledger)
    return <p>Select an available ledger to see this transaction.</p>;
  const resource = state.detail;
  if (resource.tag === "failed")
    return (
      <div role="alert">
        <p>{resource.error}</p>
        {cooling && <p>Wait briefly before retrying this read.</p>}
        <button
          type="button"
          disabled={cooling}
          onClick={() => {
            void loadDetail(transactionId);
          }}
        >
          Review latest saved version
        </button>
      </div>
    );
  if (resource.tag !== "ready") return <p role="status">Loading transaction…</p>;
  const detail = resource.data;
  if (detail.id !== transactionId) return <p role="status">Loading transaction…</p>;
  const kindLabel =
    detail.transaction_kind.charAt(0).toUpperCase() + detail.transaction_kind.slice(1);
  const method =
    state.refs.methods.tag === "ready" &&
    state.refs.methods.data.find((row) => row.id === detail.payment_method_id);
  const balance = allocationBalance(
    detail.amount,
    detail.allocations.map((row) => row.amount),
  );
  const attempt: typeof state.voidAttempt =
    state.voidAttempt.transactionId === transactionId ? state.voidAttempt : { tag: "idle" };
  const counterparty =
    (detail.direction === "outflow" ? detail.merchant_display_name : detail.source_name) ??
    detail.transaction_kind;
  return (
    <section
      className={`transaction-detail${onBack ? "" : " detail-standalone glass glass-strong"}`}
      aria-labelledby="detail-heading"
    >
      <div className="detail-scroll">
        <TransactionHeading id="detail-heading">Transaction</TransactionHeading>
        <div className="detail-hero">
          <span className="merchant-mark" aria-hidden="true">
            {counterparty.slice(0, 1)}
          </span>
          <Money
            amount={detail.amount}
            currency={detail.currency}
            direction={detail.transaction_kind === "transfer" ? "neutral" : detail.direction}
          />
          <p className="detail-counterparty">{counterparty}</p>
          <time dateTime={detail.occurred_on}>
            {new Intl.DateTimeFormat("en-US", {
              month: "short",
              day: "numeric",
              year: "numeric",
              timeZone: "UTC",
            }).format(new Date(`${detail.occurred_on}T12:00:00Z`))}
          </time>
          <div className="transaction-tags">
            {detail.transaction_kind !== "purchase" && <Tag>{kindLabel}</Tag>}
            {detail.status !== "confirmed" && <Tag>Voided</Tag>}
          </div>
        </div>
        <dl>
          <dt>Direction</dt>
          <dd>{detail.direction === "outflow" ? "Money out" : "Money in"}</dd>
          <dt>Kind</dt>
          <dd>{kindLabel}</dd>
          <dt>Currency</dt>
          <dd>{detail.currency}</dd>
          {detail.occurred_at && (
            <>
              <dt>Local time</dt>
              <dd>
                <time dateTime={detail.occurred_at}>
                  {new Intl.DateTimeFormat("en-US", {
                    timeZone: state.ledger.timezone,
                    year: "numeric",
                    month: "short",
                    day: "numeric",
                    hour: "numeric",
                    minute: "2-digit",
                    timeZoneName: "short",
                  }).format(new Date(detail.occurred_at))}
                </time>
              </dd>
            </>
          )}
          {detail.merchant_display_name && (
            <>
              <dt>Merchant</dt>
              <dd>{detail.merchant_display_name}</dd>
            </>
          )}
          {detail.source_name && (
            <>
              <dt>Source</dt>
              <dd>{detail.source_name}</dd>
            </>
          )}
          {detail.payment_method_id && (
            <>
              <dt>Payment method</dt>
              <dd>{method ? paymentLabel(method) : "Payment method unavailable"}</dd>
            </>
          )}
          {detail.notes && (
            <>
              <dt>Notes</dt>
              <dd className="transaction-notes">{detail.notes}</dd>
            </>
          )}
        </dl>
        <div className="section-heading">
          <h2>Allocations</h2>
          {balance.tag === "balanced" && <Chip>Balanced</Chip>}
        </div>
        {detail.allocations.length === 0 ? (
          <p>No recorded allocations.</p>
        ) : (
          <ul className="allocation-list">
            {detail.allocations.map((row, index) => {
              const category =
                state.refs.categories.tag === "ready" &&
                state.refs.categories.data.find((item) => item.id === row.category_id);
              return (
                <li key={`${row.category_id}-${index}`}>
                  <ListRow
                    title={
                      <span
                        className={
                          category && category.name === "Unclassified" ? "unclassified" : undefined
                        }
                      >
                        {category
                          ? `${category.name}${category.is_active ? "" : " — Inactive"}`
                          : "Category unavailable"}
                      </span>
                    }
                    trailing={<Money amount={row.amount} currency={detail.currency} />}
                  />
                </li>
              );
            })}
          </ul>
        )}
        {balance.tag !== "balanced" && (
          <p>
            Recorded allocations do not match the total. This saved history needs attention before
            editing.
          </p>
        )}
        <TransactionEvidenceSection
          key={`${ledgerId}/${detail.id}`}
          transactionId={detail.id}
          editable={!state.readOnly && detail.status === "confirmed"}
        />
        {detail.status === "voided" && (
          <p>
            This transaction remains in history. It cannot be restored or edited through this app.
          </p>
        )}
        {attempt.error && <p role="alert">{attempt.error}</p>}
        {attempt.tag === "uncertain" && (
          <p role="alert">
            The void outcome is unknown. Read the latest saved version before deciding on another
            attempt.
          </p>
        )}
        <button
          className="text-button"
          type="button"
          disabled={attempt.tag === "submitting"}
          onClick={() => {
            void loadDetail(transactionId);
          }}
        >
          Review latest saved version
        </button>
      </div>
      <ConfirmDialog
        open={confirm}
        intent="void"
        returnFocus={trigger?.button}
        fallbackFocus={trigger?.heading}
        onCancel={() => setConfirm(false)}
        onConfirm={async () => {
          await voidDetail(transactionId, detail);
          setConfirm(false);
        }}
      />
      <footer className="detail-footer">
        {!state.readOnly && detail.status === "confirmed" && (
          <div className="detail-actions">
            <Link className="ui-button ui-button-primary" href={`/transactions/${detail.id}/edit`}>
              Edit transaction
            </Link>
            <Button
              variant="danger"
              disabled={attempt.tag === "submitting" || attempt.tag === "uncertain"}
              onClick={(event) => {
                setTrigger({
                  button: event.currentTarget,
                  heading:
                    event.currentTarget.closest("section")?.querySelector<HTMLElement>("h1") ??
                    null,
                });
                setConfirm(true);
              }}
            >
              Void transaction
            </Button>
          </div>
        )}
        <Link
          href="/transactions"
          onClick={
            onBack
              ? (event) => {
                  event.preventDefault();
                  onBack();
                }
              : undefined
          }
        >
          Back to history
        </Link>
      </footer>
    </section>
  );
}
