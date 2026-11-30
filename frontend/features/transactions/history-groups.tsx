"use client";

import Link from "next/link";
import { Component, createRef, type MouseEvent } from "react";
import type { TransactionSummary } from "./contracts";
import { Money } from "../../components/ui/money";
import { Tag } from "../../components/ui/tag";
import { prefersReducedMotion } from "../../lib/motion";
import { withViewTransition } from "../../lib/navigation-transition";
import { historyCapture, historyMorphing } from "./history-motion";
import { washSavedTransaction } from "./saved-wash";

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

type HistoryGroupsProps = {
  rows: TransactionSummary[];
  timezone: string;
  ledgerId?: string;
  voidedId?: string;
  selectedId?: string;
  /** False while a sheet covers the list: the sheet shows the saved transaction instead. */
  washes?: boolean;
  payment?: (row: TransactionSummary) => string | null;
  onOpen?: (event: MouseEvent<HTMLAnchorElement>, id: string) => void;
};

// Keep only the rendered list until the native old snapshot is captured; controller state
// and request scheduling stay synchronous and authoritative.
export class HistoryGroups extends Component<HistoryGroupsProps, { rows: TransactionSummary[] }> {
  state = { rows: this.props.rows };
  private list = createRef<HTMLDivElement>();
  private transition?: ViewTransition;
  private capture?: ReturnType<typeof historyCapture>;
  private revision = 0;
  private presenting = false;
  private loaded = this.props.rows.length > 0;
  private wash?: () => void;
  private motionPreference?: MediaQueryList;

  private cancel = () => {
    this.transition?.skipTransition();
    this.capture?.cleanup();
  };

  private savedWash() {
    if (!this.props.ledgerId || this.props.washes === false || this.state.rows !== this.props.rows)
      return;
    for (const row of this.list.current?.querySelectorAll<HTMLElement>(".history-row") ?? []) {
      const cleanup = washSavedTransaction(this.props.ledgerId, row.dataset.transactionId!, row);
      if (cleanup) {
        this.wash?.();
        this.wash = cleanup;
      }
    }
  }

  componentDidMount() {
    this.motionPreference = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    this.motionPreference?.addEventListener?.("change", this.cancel);
    this.savedWash();
  }

  componentDidUpdate(previous: HistoryGroupsProps) {
    this.savedWash();
    if (previous.rows === this.props.rows) return;
    // The server still returns the voided audit row under the existing status=all query.
    const removingVoid =
      !!this.props.voidedId && previous.voidedId !== this.props.voidedId && !this.props.rows.length;
    if (this.presenting && !removingVoid) return;
    this.present(
      removingVoid
        ? this.state.rows.filter((row) => row.id !== this.props.voidedId)
        : this.props.rows,
      removingVoid,
    );
  }

  private present(rows: TransactionSummary[], removingVoid = false) {
    this.cancel();
    const revision = ++this.revision;
    if (
      !document.startViewTransition ||
      prefersReducedMotion() ||
      !this.loaded ||
      document.documentElement.dataset.navigationTransition ||
      historyMorphing()
    ) {
      this.presenting = false;
      this.loaded ||= rows.length > 0;
      this.setState({ rows: removingVoid ? this.props.rows : rows });
      return;
    }
    this.presenting = true;
    const capture = historyCapture({ list: this.list.current });
    this.capture = capture;
    this.transition = withViewTransition(() => {
      // Coalesce fast reads before capture; later reads wait for this snapshot to finish.
      if (revision === this.revision)
        this.setState({ rows: removingVoid ? rows : this.props.rows });
    }, capture);
    const settled = () => {
      if (revision !== this.revision) return;
      this.presenting = false;
      if (this.state.rows !== this.props.rows) this.present(this.props.rows);
    };
    if (this.transition) void this.transition.finished.then(settled, settled);
    else settled();
  }

  componentWillUnmount() {
    ++this.revision;
    this.cancel();
    this.wash?.();
    this.motionPreference?.removeEventListener?.("change", this.cancel);
  }

  render() {
    const { timezone, selectedId, payment, onOpen } = this.props;
    const { rows } = this.state;
    const groups = new Map<string, TransactionSummary[]>();
    for (const row of rows) {
      const group = groups.get(row.occurred_on);
      if (group) group.push(row);
      else groups.set(row.occurred_on, [row]);
    }
    return (
      <div className="history-days" ref={this.list} hidden={rows.length === 0}>
        {Array.from(groups, ([day, entries]) => (
          <section className="history-day" key={day} aria-label={dayLabel(day, timezone)}>
            <h2>
              <time dateTime={day}>{dayLabel(day, timezone)}</time>
            </h2>
            <ul>
              {entries.map((row) => (
                <li key={row.id}>
                  <div className="ui-list-leading">
                    <Link
                      className="history-row"
                      data-transaction-id={row.id}
                      data-inflow={
                        row.direction === "inflow" && row.transaction_kind !== "transfer"
                          ? ""
                          : undefined
                      }
                      href={`/transactions/${row.id}`}
                      aria-label={counterparty(row)}
                      aria-describedby={`history-meta-${row.id} history-amount-${row.id}`}
                      aria-current={selectedId === row.id ? "true" : undefined}
                      onClick={(event) => onOpen?.(event, row.id)}
                    >
                      <span className="merchant-mark" aria-hidden="true">
                        {counterparty(row).slice(0, 1)}
                      </span>
                      <span className="history-row-text">
                        <span>{counterparty(row)}</span>
                        <span className="field-help" id={`history-meta-${row.id}`}>
                          <span>{payment?.(row)}</span>{" "}
                          <span className="transaction-tags">
                            {row.transaction_kind !== "purchase" && (
                              <span className="history-kind">{kinds[row.transaction_kind]}</span>
                            )}{" "}
                            {row.status !== "confirmed" && <Tag>Voided</Tag>}
                          </span>
                        </span>
                      </span>
                      <span className="ui-list-trailing" id={`history-amount-${row.id}`}>
                        <Money
                          amount={row.amount}
                          currency={row.currency}
                          direction={
                            row.transaction_kind === "transfer" ? "neutral" : row.direction
                          }
                        />
                      </span>
                    </Link>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    );
  }
}
