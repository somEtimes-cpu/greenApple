"use client";
import Link from "next/link";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { FigureMoney, Money } from "../../components/ui/money";
import { Tag } from "../../components/ui/tag";
import { EvidenceImage, ImageViewer } from "../evidence/evidence-view";
import { EvidenceProvider, useEvidence } from "../evidence/provider";
import type { TransactionDetail } from "./contracts";
import { DetailActions, VoidNotices, useDetailSurface } from "./detail";
import { useReadCooldown, useTransactionWorkspace } from "./workspace";

const kinds = {
  purchase: "Purchase",
  income: "Income",
  refund: "Refund",
  reimbursement: "Reimbursement",
  transfer: "Transfer",
  adjustment: "Adjustment",
};
const shortDate = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  timeZone: "UTC",
});

type ReceiptProps = { transactionId: string; onBack?: () => void; onEdit?: () => void };

/** History at phone width: the payment unrolled as a paper receipt, with a folded corner
    that turns it over to the saved photo. The same sheet as the iPhone app's. */
export function ReceiptDetail(props: ReceiptProps) {
  const ledgerId = useTransactionWorkspace().state.ledger?.id;
  return (
    <div className="receipt-detail" {...useDetailSurface(props.transactionId)}>
      <EvidenceProvider
        key={`${ledgerId}/${props.transactionId}`}
        transactionId={props.transactionId}
      >
        <Receipt {...props} />
      </EvidenceProvider>
    </div>
  );
}

function Receipt({ transactionId, onBack, onEdit }: ReceiptProps) {
  const { state, loadDetail } = useTransactionWorkspace();
  const evidence = useEvidence();
  const [flipped, setFlipped] = useState(false);
  const card = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const ready = state.detail.tag === "ready" && state.detail.data.id === transactionId;
  // As the full detail's page heading does, the receipt takes focus once it has loaded.
  useEffect(() => {
    if (ready) heading.current?.focus();
  }, [ready]);
  const cooling = useReadCooldown(state.detail.tag === "failed" ? state.detail.retryAt : 0);
  const resource = state.detail;
  if (resource.tag === "failed")
    return (
      <div role="alert">
        <p>{resource.error}</p>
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
  if (!ready || resource.tag !== "ready") return <p role="status">Loading transaction…</p>;
  const detail = resource.data;
  const attachments = evidence.state.attachments;
  // The photos on the back come from the first attached receipt with any files.
  const receipt =
    attachments.tag === "ready"
      ? attachments.data.items.find((bundle) => bundle.file_count > 0)
      : undefined;
  function turn() {
    if (!flipped && receipt && evidence.state.bundle.tag === "idle")
      // The first turn is what fetches the files and, from them, the photo.
      void evidence.openBundle(receipt.id);
    setFlipped(!flipped);
    // The side turned away goes inert, so focus follows to the other side's corner, and
    // either side starts at its top, as on the iPhone.
    requestAnimationFrame(() => {
      card.current
        ?.querySelector<HTMLElement>(`.receipt-${flipped ? "front" : "back"} .receipt-corner`)
        ?.focus({ preventScroll: true });
      card.current?.scrollIntoView({ block: "start" });
    });
  }
  const corner = (label: string) =>
    receipt && (
      <button type="button" className="receipt-corner" aria-label={label} onClick={turn}>
        {/* The turned-up flap: the lower right half of a square. */}
        <svg viewBox="0 0 26 26" aria-hidden="true">
          <path d="M25.5 0.5V25.5H0.5Z" />
        </svg>
      </button>
    );
  return (
    <div ref={card} className="receipt-flip" data-flipped={flipped ? "" : undefined}>
      <section
        className="receipt-face receipt-front"
        aria-labelledby="receipt-heading"
        inert={flipped}
      >
        <header className="receipt-head">
          <h1 id="receipt-heading" ref={heading} tabIndex={-1}>
            {counterparty(detail)}
          </h1>
          <time dateTime={detail.occurred_on}>
            {shortDate.format(new Date(`${detail.occurred_on}T12:00:00Z`))}
          </time>
          {(detail.transaction_kind !== "purchase" || detail.status !== "confirmed") && (
            <p className="transaction-tags">
              {detail.transaction_kind !== "purchase" && (
                <span className="history-kind">{kinds[detail.transaction_kind]}</span>
              )}
              {detail.status !== "confirmed" && <Tag>Voided</Tag>}
            </p>
          )}
          <FigureMoney
            className="receipt-amount"
            amount={detail.amount}
            currency={detail.currency}
            direction={detail.transaction_kind === "transfer" ? "neutral" : detail.direction}
          />
        </header>
        <ReceiptSection title="Categories">
          {detail.allocations.length === 0 ? (
            <p className="receipt-muted">No categories recorded.</p>
          ) : (
            <ul>
              {detail.allocations.map((row, index) => {
                const category =
                  state.refs.categories.tag === "ready"
                    ? state.refs.categories.data.find((item) => item.id === row.category_id)
                    : undefined;
                return (
                  <li
                    key={`${row.category_id}-${index}`}
                    className={category?.name === "Unclassified" ? "receipt-muted" : undefined}
                  >
                    <span>
                      {category
                        ? `${category.name}${category.is_active ? "" : ", Inactive"}`
                        : "Category unavailable"}
                    </span>
                    <Money amount={row.amount} currency={detail.currency} />
                  </li>
                );
              })}
            </ul>
          )}
        </ReceiptSection>
        <ReceiptSection title="Items">
          {detail.items.length === 0 ? (
            <p className="receipt-muted">No items read from this receipt</p>
          ) : (
            <ul>
              {detail.items.map((item) => (
                <li key={item.id}>
                  <span>
                    {quantity(item) && `${quantity(item)} × `}
                    {item.display_name ?? item.raw_description}
                  </span>
                  {item.total_amount !== null && (
                    <Money amount={item.total_amount} currency={detail.currency} />
                  )}
                </li>
              ))}
            </ul>
          )}
        </ReceiptSection>
        {(detail.notes || otherParty(detail)) && (
          <ReceiptSection title={detail.notes ? "Notes" : otherParty(detail)!.label}>
            {detail.notes && <p className="transaction-notes">{detail.notes}</p>}
            {otherParty(detail) && (
              <p className={detail.notes ? "receipt-muted" : undefined}>
                {detail.notes
                  ? `${otherParty(detail)!.label}: ${otherParty(detail)!.name}`
                  : otherParty(detail)!.name}
              </p>
            )}
          </ReceiptSection>
        )}
        <VoidNotices transactionId={transactionId} />
        <DetailActions detail={detail} onEdit={onEdit} onBack={onBack}>
          <Link className="ui-button ui-button-secondary" href={`/transactions/${detail.id}`}>
            All details
          </Link>
        </DetailActions>
        {corner("Show photo")}
      </section>
      {receipt && (
        <section className="receipt-face receipt-back" aria-label="Receipt photo" inert={!flipped}>
          {flipped || evidence.state.bundle.tag !== "idle" ? <PhotoSide /> : null}
          {corner("Show details")}
        </section>
      )}
    </div>
  );
}

/** The back: one saved photo at a time, dots to page, and a tap to open it full size. */
function PhotoSide() {
  const { state, select } = useEvidence();
  const [page, setPage] = useState(0);
  if (state.bundle.tag === "failed") return <p className="receipt-muted">{state.bundle.error}</p>;
  if (state.bundle.tag !== "ready") return <p role="status">Loading photo…</p>;
  const files = state.bundle.data.files;
  const file = files[Math.min(page, files.length - 1)];
  if (!file) return <p className="receipt-muted">Preview unavailable</p>;
  return (
    <div className="receipt-photos">
      <button
        type="button"
        className="receipt-photo"
        aria-label={
          files.length > 1
            ? `Open receipt photo ${page + 1} of ${files.length}`
            : "Open receipt photo"
        }
        onClick={() => select(page)}
      >
        <EvidenceImage key={file.id} file={file} eager />
      </button>
      {files.length > 1 && (
        <div className="receipt-dots">
          {files.map((other, index) => (
            <button
              key={other.id}
              type="button"
              aria-label={`Photo ${index + 1}`}
              aria-current={index === page || undefined}
              onClick={() => setPage(index)}
            />
          ))}
        </div>
      )}
      <ImageViewer />
    </div>
  );
}

function ReceiptSection({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section className="receipt-section" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      {children}
    </section>
  );
}

/** Merchant for money out, source for money in, else the kind: the History slip's name. */
function counterparty(detail: TransactionDetail) {
  return (
    (detail.direction === "outflow" ? detail.merchant_display_name : detail.source_name) ??
    kinds[detail.transaction_kind]
  );
}

/** The other party, when there is one: the source of money out, the merchant of money in. */
function otherParty(detail: TransactionDetail) {
  if (detail.direction === "outflow")
    return detail.source_name ? { label: "Source", name: detail.source_name } : null;
  return detail.merchant_display_name
    ? { label: "Merchant", name: detail.merchant_display_name }
    : null;
}

/** A quantity worth showing: known and not one. Display only; nothing is computed. */
function quantity(item: TransactionDetail["items"][number]) {
  if (item.quantity === null || Number(item.quantity) === 1) return null;
  return item.quantity.replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "");
}
