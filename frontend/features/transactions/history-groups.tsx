"use client";

import Link from "next/link";
import { Component, createRef, type MouseEvent } from "react";
import type { TransactionSummary } from "./contracts";
import { Money } from "../../components/ui/money";
import { Tag } from "../../components/ui/tag";
import { prefersReducedMotion, springLinear, springSettle, springs } from "../../lib/motion";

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
  selectedId?: string;
  payment?: (row: TransactionSummary) => string | null;
  onOpen?: (event: MouseEvent<HTMLAnchorElement>, id: string) => void;
};

type RowPositions = Map<string, DOMRect>;

// React's pre-commit snapshot captures the old geometry before rows change (FLIP with WAAPI).
export class HistoryGroups extends Component<HistoryGroupsProps> {
  private list = createRef<HTMLDivElement>();
  private animations: Animation[] = [];
  private pending: RowPositions | null = null;
  private motionPreference?: MediaQueryList;

  private finishAnimations = () => {
    for (const animation of this.animations) animation.finish();
    this.animations = [];
  };

  private rows() {
    return Array.from(this.list.current?.querySelectorAll<HTMLElement>(".history-row") ?? []);
  }

  componentDidMount() {
    this.motionPreference = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    this.motionPreference?.addEventListener?.("change", this.finishAnimations);
  }

  private positions(): RowPositions {
    return new Map(this.rows().map((row) => [row.dataset.flipId!, row.getBoundingClientRect()]));
  }

  getSnapshotBeforeUpdate(previous: HistoryGroupsProps): RowPositions | null {
    this.finishAnimations();
    if (previous.rows === this.props.rows || prefersReducedMotion()) return null;
    // A reload passes through an empty list; keep the old layout so replaced rows still settle.
    if (this.props.rows.length === 0) {
      this.pending = previous.rows.length > 0 ? this.positions() : this.pending;
      return null;
    }
    // The first load never animates.
    if (previous.rows.length === 0) {
      const pending = this.pending;
      this.pending = null;
      return pending;
    }
    return this.positions();
  }

  componentDidUpdate(_previous: HistoryGroupsProps, _state: unknown, before: RowPositions | null) {
    if (!before || typeof Element.prototype.animate !== "function") return;
    // Duration is derived from the gentle spring's settle time, not hand-picked.
    const timing = {
      duration: springSettle(springs.gentle) * 1000,
      easing: springLinear(springs.gentle),
    };
    for (const row of this.rows()) {
      const old = before.get(row.dataset.flipId!);
      const now = row.getBoundingClientRect();
      const frames = old
        ? [
            { transform: `translate(${old.left - now.left}px, ${old.top - now.top}px)` },
            { transform: "none" },
          ]
        : [
            { transform: "translateY(8px)", opacity: 0 },
            { transform: "none", opacity: 1 },
          ];
      if (old && old.left === now.left && old.top === now.top) continue;
      this.animations.push(row.animate(frames, timing));
    }
  }

  componentWillUnmount() {
    this.motionPreference?.removeEventListener?.("change", this.finishAnimations);
    for (const animation of this.animations) animation.cancel();
  }

  render() {
    const { rows, timezone, selectedId, payment, onOpen } = this.props;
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
                      data-flip-id={row.id}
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
                              <Tag>{kinds[row.transaction_kind]}</Tag>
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
