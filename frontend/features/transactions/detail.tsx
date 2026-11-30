"use client";
import { TransactionSuggestions } from "./suggestions";
import { AddToClaim } from "../reimbursements/add-to-claim";
import { TransactionLink } from "./transaction-link";
import { TransactionEvidenceSection } from "../evidence/transaction-evidence";
import { Money } from "../../components/ui/money";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { TransactionDetail } from "./contracts";
import { washSavedTransaction } from "./saved-wash";
import { useReadCooldown, useTransactionWorkspace } from "./workspace";
import { ConfirmDialog } from "./confirm-dialog";
import { TransactionHeading } from "./page-heading";
import { Tag } from "../../components/ui/tag";
import { Button } from "../../components/ui/button";
import { ListRow } from "../../components/ui/list-row";
import { paymentLabel } from "./references";
import { allocationBalance } from "./money";
import { Chip } from "../../components/ui/chip";
import { ItemsSection } from "./items-section";
type DetailProps = {
  transactionId: string;
  onBack?: () => void;
  onEdit?: () => void;
};

/** Loads a transaction into the workspace for a detail surface: the morph target, ready once
    its read lands, washed when the controller has just saved it. Spread onto the surface. */
export function useDetailSurface(transactionId: string) {
  const { state, loadDetail } = useTransactionWorkspace();
  const ledgerId = state.ledger?.id;
  const [loaded, setLoaded] = useState<string | null>(null);
  useEffect(() => {
    let current = true;
    if (state.tag === "ready" && ledgerId)
      void loadDetail(transactionId).then(() => {
        if (current) setLoaded(`${ledgerId}/${transactionId}`);
      });
    return () => {
      current = false;
    };
  }, [state.tag, ledgerId, transactionId, loadDetail]);
  const ready = loaded === `${ledgerId}/${transactionId}`;
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (
      ready &&
      state.ledger &&
      state.detail.tag === "ready" &&
      state.detail.data.id === transactionId &&
      ref.current
    )
      return washSavedTransaction(state.ledger.id, transactionId, ref.current);
  }, [state.ledger, state.detail, transactionId, ready]);
  return { ref, "data-transaction-surface": transactionId, "data-transition-ready": ready };
}

export function TransactionDetailView(props: DetailProps) {
  const { state, loadDetail } = useTransactionWorkspace();
  const ledgerId = state.ledger?.id;
  const [suggestionStatus, setSuggestionStatus] = useState<{ key: string; message: string } | null>(
    null,
  );
  const focusSuggestion = useRef(false);
  const suggestionNotice = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (focusSuggestion.current && state.detail.tag === "ready" && suggestionNotice.current) {
      suggestionNotice.current.focus();
      focusSuggestion.current = false;
    }
  }, [suggestionStatus, state.detail]);
  const surface = useDetailSurface(props.transactionId);
  return (
    <div {...surface} className={props.onBack ? undefined : "detail-standalone glass glass-strong"}>
      <p ref={suggestionNotice} tabIndex={-1} role="status" aria-live="polite">
        {suggestionStatus?.key === `${ledgerId}/${props.transactionId}`
          ? suggestionStatus.message
          : ""}
      </p>
      <DetailContent
        {...props}
        onSuggestionChanged={async (message) => {
          focusSuggestion.current = Boolean(message);
          setSuggestionStatus({ key: `${ledgerId}/${props.transactionId}`, message });
          await loadDetail(props.transactionId);
        }}
      />
    </div>
  );
}

function DetailContent({
  transactionId,
  onBack,
  onEdit,
  onSuggestionChanged,
}: DetailProps & { onSuggestionChanged: (message: string) => Promise<void> }) {
  const { state, loadDetail, updateItem, removeItem } = useTransactionWorkspace();
  const ledgerId = state.ledger?.id;
  const cooling = useReadCooldown(state.detail.tag === "failed" ? state.detail.retryAt : 0);
  if (state.tag !== "ready" || !state.ledger)
    return <p>Choose a ledger to see this transaction.</p>;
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
          Check latest saved version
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
    <section className="transaction-detail" aria-labelledby="detail-heading">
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
              <dt>Time</dt>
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
          {/* The hero already names the counterparty; list only the other party, if any. */}
          {detail.merchant_display_name && detail.direction !== "outflow" && (
            <>
              <dt>Merchant</dt>
              <dd>{detail.merchant_display_name}</dd>
            </>
          )}
          {detail.source_name && detail.direction === "outflow" && (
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
          <h2>Categories</h2>
          {balance.tag === "balanced" && <Chip>Balanced</Chip>}
        </div>
        {detail.allocations.length === 0 ? (
          <p>No categories recorded.</p>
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
                          ? `${category.name}${category.is_active ? "" : ", Inactive"}`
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
          <p>The category amounts don’t add up to the total. Fix this before editing.</p>
        )}
        <ItemsSection
          items={detail.items ?? []}
          currency={detail.currency}
          categories={state.refs.categories}
          disabled={
            state.readOnly ||
            detail.status !== "confirmed" ||
            state.itemAttempt.tag === "submitting" ||
            state.itemAttempt.tag === "uncertain" ||
            attempt.tag === "submitting"
          }
          onChange={(order, categoryId) => {
            const item = detail.items.find((row) => row.item_order === order);
            if (item) void updateItem(detail.id, item.id, categoryId);
          }}
          editMode
          onRemove={(order) => {
            const item = detail.items.find((row) => row.item_order === order);
            if (item) void removeItem(detail.id, item.id);
          }}
        />
        <p role="status" aria-live="polite">
          {state.itemAttempt.tag === "submitting"
            ? state.itemAttempt.action === "remove"
              ? "Removing item…"
              : "Saving item…"
            : state.itemAttempt.tag === "succeeded"
              ? state.itemAttempt.action === "remove"
                ? "Item removed."
                : "Item saved."
              : ""}
        </p>
        {state.itemAttempt.error && <p role="alert">{state.itemAttempt.error}</p>}
        <TransactionSuggestions transaction={detail} onChanged={onSuggestionChanged} />
        <TransactionEvidenceSection
          key={`${ledgerId}/${detail.id}`}
          transactionId={detail.id}
          editable={!state.readOnly && detail.status === "confirmed"}
        />
        {detail.status === "voided" && (
          <p>
            This transaction is voided. It stays in your history but can’t be edited or restored.
          </p>
        )}
        <VoidNotices transactionId={transactionId} />
        <button
          className="text-button"
          type="button"
          disabled={attempt.tag === "submitting" || state.itemAttempt.tag === "submitting"}
          onClick={() => {
            void loadDetail(transactionId);
          }}
        >
          Check latest saved version
        </button>
      </div>
      <DetailActions detail={detail} onEdit={onEdit} onBack={onBack} />
    </section>
  );
}

/** The void outcome a detail view must show, wherever its actions sit. */
export function VoidNotices({ transactionId }: { transactionId: string }) {
  const { state } = useTransactionWorkspace();
  const attempt = state.voidAttempt.transactionId === transactionId ? state.voidAttempt : null;
  if (!attempt) return null;
  return (
    <>
      {attempt.error && <p role="alert">{attempt.error}</p>}
      {attempt.tag === "uncertain" && (
        <p role="alert">
          We couldn’t confirm whether it was voided. Check the latest saved version before trying
          again.
        </p>
      )}
    </>
  );
}

/** Edit, add to a claim, void and back: the one set of detail actions, shared by the full
    detail and the phone receipt sheet. */
export function DetailActions({
  detail,
  onEdit,
  onBack,
  children,
}: {
  detail: TransactionDetail;
  onEdit?: () => void;
  onBack?: () => void;
  children?: ReactNode;
}) {
  const { state, voidDetail } = useTransactionWorkspace();
  const [confirm, setConfirm] = useState(false);
  const [trigger, setTrigger] = useState<{
    button: HTMLElement;
    heading: HTMLElement | null;
  } | null>(null);
  const transactionId = detail.id;
  const attempt: typeof state.voidAttempt =
    state.voidAttempt.transactionId === transactionId ? state.voidAttempt : { tag: "idle" };
  return (
    <>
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
            <TransactionLink
              transactionId={detail.id}
              className="ui-button ui-button-primary"
              href={`/transactions/${detail.id}/edit`}
              aria-disabled={state.itemAttempt.tag === "submitting" || undefined}
              onClick={(event) => {
                if (state.itemAttempt.tag === "submitting") event.preventDefault();
                else if (onEdit) {
                  event.preventDefault();
                  onEdit();
                }
              }}
            >
              Edit transaction
            </TransactionLink>
            <AddToClaim
              transaction={detail}
              disabled={
                attempt.tag === "submitting" ||
                attempt.tag === "uncertain" ||
                state.itemAttempt.tag === "submitting"
              }
            />
            <Button
              variant="danger"
              disabled={
                attempt.tag === "submitting" ||
                attempt.tag === "uncertain" ||
                state.itemAttempt.tag === "submitting"
              }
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
        <TransactionLink
          transactionId={detail.id}
          destination="row"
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
        </TransactionLink>
        {children}
      </footer>
    </>
  );
}
