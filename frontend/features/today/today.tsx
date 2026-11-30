"use client";

import { useEffect, useState, type ReactNode } from "react";
import { Button } from "../../components/ui/button";
import { InstrumentPanel } from "../../components/ui/instrument-panel";
import { NavigationLink } from "../../components/ui/navigation";
import { RollingMoney } from "../../components/ui/rolling-money";
import type { MeResponse } from "../../lib/me";
import { DescribeIt } from "../proposals/describe-it";
import { monthForLedger } from "../reports/contracts";
import { otherCurrenciesLabel, useMonthSummary } from "../reports/use-month-summary";
import { HistoryGroups } from "../transactions/history-groups";
import { paymentLabel } from "../transactions/references";
import { useReadCooldown, useTransactionWorkspace } from "../transactions/workspace";
import { ReceiptCard, receiptStage } from "./receipt-card";
import { useTodayReceipts, useTodayTarget } from "./use-today-reads";

type Ledger = MeResponse["ledgers"][number];

function TodayLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <NavigationLink activePath="/" href={href} className="ui-button ui-button-quiet">
      {children}
    </NavigationLink>
  );
}

function Loading({
  shape,
  label,
}: {
  shape: "instrument" | "receipts" | "latest" | "target";
  label: string;
}) {
  return (
    <div className={`today-skeleton today-skeleton-${shape}`} role="status">
      <span className="sr-only">{label}</span>
      {Array.from({ length: shape === "latest" ? 5 : 3 }, (_, index) => (
        <span aria-hidden="true" key={index} />
      ))}
    </div>
  );
}

function Failure({
  children,
  retry,
  cooling = false,
}: {
  children: ReactNode;
  retry: () => unknown;
  cooling?: boolean;
}) {
  return (
    <div className="today-empty" role="alert">
      <p>{children}</p>
      <Button disabled={cooling} onClick={() => void retry()}>
        Retry
      </Button>
    </div>
  );
}

function Empty({
  children,
  href,
  action,
}: {
  children: ReactNode;
  href?: string;
  action?: string;
}) {
  return (
    <div className="today-empty">
      <p>{children}</p>
      {href && action && <TodayLink href={href}>{action}</TodayLink>}
    </div>
  );
}

function TodayInstrument({
  ledger,
  monthName,
  readOnly,
}: {
  ledger: Ledger;
  monthName: string;
  readOnly: boolean;
}) {
  const [retry, setRetry] = useState(0);
  const summary = useMonthSummary(retry);
  return (
    <section className="today-instrument" aria-label={`${monthName} so far`}>
      {summary.tag === "loading" ? (
        <Loading shape="instrument" label="Loading monthly summary…" />
      ) : summary.tag === "unavailable" ? (
        <Failure retry={() => setRetry((value) => value + 1)}>
          Couldn’t load this month’s totals.
        </Failure>
      ) : (
        <>
          <InstrumentPanel
            memoryKey="today-summary"
            label={`${monthName} summary`}
            readouts={[
              {
                label: `Spent in ${monthName}`,
                amount: summary.currency?.outflows ?? "0.0000",
                currency: ledger.base_currency,
              },
              {
                label: "Money in",
                amount: summary.currency?.inflows ?? "0.0000",
                currency: ledger.base_currency,
                signed: true,
              },
              {
                label: "Net",
                amount: summary.currency?.net ?? "0.0000",
                currency: ledger.base_currency,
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
          {!summary.currency && (
            <Empty
              href={readOnly ? "/transactions" : "/transactions/new"}
              action={readOnly ? "Open history" : "Add a payment"}
            >
              Nothing in {ledger.base_currency} yet this month. Once you add payments, your totals
              show up here.
            </Empty>
          )}
          {summary.otherCurrencies > 0 && (
            <NavigationLink activePath="/" className="summary-caption" href="/reports">
              {otherCurrenciesLabel(summary.otherCurrencies)}
            </NavigationLink>
          )}
        </>
      )}
    </section>
  );
}

function Waiting({ readOnly }: { readOnly: boolean }) {
  const { resource, retry } = useTodayReceipts();
  const waiting =
    resource.tag === "ready"
      ? resource.data.items
          .filter((bundle) => receiptStage(bundle) !== null || bundle.pending_proposal_id)
          .slice(0, 3)
      : [];
  return (
    <section className="today-panel today-waiting" aria-labelledby="today-waiting-heading">
      <header>
        <h2 id="today-waiting-heading">Receipts in progress</h2>
        <TodayLink href="/evidence">All receipts</TodayLink>
      </header>
      {resource.tag === "idle" || resource.tag === "loading" ? (
        <Loading shape="receipts" label="Loading waiting receipts…" />
      ) : resource.tag === "failed" ? (
        <Failure retry={retry}>Couldn’t load your receipts.</Failure>
      ) : waiting.length ? (
        <div className="today-receipts">
          {waiting.map((bundle) => (
            <ReceiptCard key={bundle.id} bundle={bundle} />
          ))}
        </div>
      ) : (
        <Empty href={readOnly ? undefined : "/evidence"} action="Add a receipt">
          You’re all caught up. Receipts show up here while they’re read and when they need a look.
        </Empty>
      )}
    </section>
  );
}

function Latest({ ledger, readOnly }: { ledger: Ledger; readOnly: boolean }) {
  const { state, loadHistory } = useTransactionWorkspace();
  const history = state.history;
  const cooling = useReadCooldown(history.tag === "failed" ? history.retryAt : 0);
  useEffect(() => {
    void loadHistory();
  }, [ledger.id, loadHistory]);
  const methods = state.refs.methods;
  return (
    <section className="today-panel today-latest" aria-labelledby="today-latest-heading">
      <header>
        <h2 id="today-latest-heading">Recent payments</h2>
        <TodayLink href="/transactions">See all</TodayLink>
      </header>
      {history.tag === "idle" || history.tag === "loading" ? (
        <Loading shape="latest" label="Loading latest transactions…" />
      ) : history.tag === "failed" ? (
        <Failure retry={loadHistory} cooling={cooling}>
          Couldn’t load recent payments.
        </Failure>
      ) : history.tag === "ready" && history.data.transactions.length ? (
        <HistoryGroups
          rows={history.data.transactions.slice(0, 5)}
          timezone={ledger.timezone}
          payment={(row) => {
            if (!row.payment_method_id) return null;
            const method =
              methods.tag === "ready"
                ? methods.data.find(
                    (method) => method.id.toLowerCase() === row.payment_method_id!.toLowerCase(),
                  )
                : null;
            return method
              ? paymentLabel(method)
              : methods.tag === "loading"
                ? "Loading payment method…"
                : "Payment method unavailable";
          }}
        />
      ) : (
        <Empty href={readOnly ? undefined : "/transactions/new"} action="Add a payment">
          No payments yet. The last few you save show up here.
        </Empty>
      )}
    </section>
  );
}

function Target({ monthName, readOnly }: { monthName: string; readOnly: boolean }) {
  const { resource, retryAt, retry } = useTodayTarget();
  const cooling = useReadCooldown(retryAt);
  return (
    <section className="today-panel today-target" aria-labelledby="today-target-heading">
      <header>
        <h2 id="today-target-heading">{monthName} target</h2>
        <TodayLink href="/targets">Targets</TodayLink>
      </header>
      {resource.tag === "idle" || resource.tag === "loading" ? (
        <Loading shape="target" label="Loading monthly target…" />
      ) : resource.tag === "failed" ? (
        <Failure retry={retry} cooling={cooling}>
          Couldn’t load this month’s target.
        </Failure>
      ) : resource.tag === "ready" && resource.data.target ? (
        <>
          <p className="today-target-amount money">
            <RollingMoney
              memoryKey={`today-target:${resource.data.currency}`}
              amount={resource.data.target.target_amount}
              currency={resource.data.currency}
            />
          </p>
          <p className="field-help">
            A number to keep in mind for the month. It isn’t compared against your spending.
          </p>
        </>
      ) : (
        <Empty href={readOnly ? undefined : "/targets"} action="Set a target">
          No target set for {monthName}.
        </Empty>
      )}
    </section>
  );
}

export function Today({ ledger, readOnly }: { ledger: Ledger; readOnly: boolean }) {
  const now = new Date();
  const month = monthForLedger(now, ledger.timezone);
  const monthName = new Intl.DateTimeFormat("en-US", {
    month: "long",
    timeZone: ledger.timezone,
  }).format(now);
  const date = new Intl.DateTimeFormat("en-US", {
    weekday: "long",
    month: "long",
    day: "numeric",
    timeZone: ledger.timezone,
  }).format(now);
  return (
    <div className="today-workspace">
      <div className="page-title today-heading page-band">
        <h1>Today</h1>
        <time
          className="mono-label"
          dateTime={new Intl.DateTimeFormat("en-CA", {
            timeZone: ledger.timezone,
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
          }).format(now)}
        >
          {date}
        </time>
      </div>
      <div className="today-grid" data-month={month}>
        <TodayInstrument ledger={ledger} monthName={monthName} readOnly={readOnly} />
        {!readOnly && (
          <section className="today-panel today-composer" aria-label="Describe a payment">
            <h2 id="today-describe-heading">Quick add</h2>
            <DescribeIt labelledBy="today-describe-heading" />
          </section>
        )}
        <Waiting readOnly={readOnly} />
        <Latest ledger={ledger} readOnly={readOnly} />
        <Target monthName={monthName} readOnly={readOnly} />
      </div>
    </div>
  );
}
