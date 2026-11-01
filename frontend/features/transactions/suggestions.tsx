"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "../../components/ui/button";
import { Field, Select } from "../../components/ui/field";
import { Money } from "../../components/ui/money";
import { NavigationLink } from "../../components/ui/navigation";
import { MoneyInput } from "../../components/ui/money-input";
import { ApiFailure } from "../../lib/api";
import { definiteRejection, listClaims, putMember } from "../reimbursements/api";
import type { GroupPage } from "../reimbursements/contracts";
import { ClaimScope, useClaims } from "../reimbursements/session";
import type { TransactionDetail } from "./contracts";
import { parseDraftMoney } from "./money";
import {
  dismissSuggestion,
  getSuggestions,
  linkSuggestedRefund,
  reasonLabels,
  type Suggestions,
  type TransactionSuggestion,
  type GroupSuggestion,
  type SuggestionKind,
} from "./suggestions-api";

type Props = { transaction: TransactionDetail; onChanged: (message: string) => Promise<void> };
export function TransactionSuggestions(props: Props) {
  if (
    props.transaction.direction !== "inflow" ||
    props.transaction.status !== "confirmed" ||
    props.transaction.transaction_kind === "transfer"
  )
    return null;
  return (
    <ClaimScope>
      <PossibleMatches key={props.transaction.id} {...props} />
    </ClaimScope>
  );
}
function PossibleMatches({ transaction, onChanged }: Props) {
  const { request, ledger, readOnly } = useClaims();
  const [data, setData] = useState<Suggestions | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const [revision, setRevision] = useState(0);
  const lock = useRef(false);
  const summary = useRef<HTMLElement>(null);
  useEffect(() => {
    let current = true;
    void getSuggestions(request, ledger.id, transaction.id, transaction.currency)
      .then((value) => {
        if (current) {
          setData(value);
          setError("");
          setUncertain(false);
        }
      })
      .catch((failure: unknown) => {
        if (current && !(failure instanceof ApiFailure && failure.kind === "cancelled"))
          setError("Possible matches could not be loaded.");
      });
    return () => {
      current = false;
    };
  }, [request, ledger.id, transaction.id, transaction.currency, revision]);
  async function run(operation: () => Promise<unknown>, message: string) {
    if (lock.current || readOnly || uncertain) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      await operation();
      await onChanged(message);
      setRevision((value) => value + 1);
      summary.current?.focus();
    } catch (failure) {
      if (failure instanceof ApiFailure && failure.kind === "cancelled") return;
      setError("The change could not be confirmed. Review the latest matches before trying again.");
      if (!definiteRejection(failure)) setUncertain(true);
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  const disabled = busy || uncertain;
  function dismiss(kind: SuggestionKind, id: string) {
    void run(
      () => dismissSuggestion(request, ledger.id, transaction.id, kind, id),
      "Suggestion dismissed.",
    );
  }
  const matches = data
    ? [
        ...data.refund.map((row) => ({ kind: "refund" as const, row, score: Number(row.score) })),
        ...data.reimbursement_groups.map((row) => ({
          kind: "reimbursement_group" as const,
          row,
          score: Number(row.score),
        })),
        ...(data.forgotten_expenses.length
          ? [
              {
                kind: "forgotten_expense" as const,
                row: data.forgotten_expenses[0],
                score: Number(data.forgotten_expenses[0].score),
              },
            ]
          : []),
      ]
        .sort((a, b) => b.score - a.score || a.row.candidate_id.localeCompare(b.row.candidate_id))
        .slice(0, 3)
    : [];
  if (!matches.length && !error) return null;
  return (
    <section className="transaction-suggestions" aria-label="Possible match">
      <details open={matches.some((match) => match.score >= 0.6) || undefined}>
        <summary ref={summary}>Possible match</summary>
        {matches.map((match) =>
          match.kind === "forgotten_expense" && data ? (
            <ForgottenExpenses
              key="forgotten"
              rows={data.forgotten_expenses}
              disabled={disabled}
              onDismiss={(id) => dismiss("forgotten_expense", id)}
              run={run}
            />
          ) : match.kind !== "forgotten_expense" ? (
            <Match
              key={`${match.kind}/${match.row.candidate_id}`}
              row={match.row}
              kind={match.kind}
              transaction={transaction}
              disabled={disabled}
              onDismiss={() => dismiss(match.kind, match.row.candidate_id)}
              onLink={(amount) => {
                void run(
                  () =>
                    match.kind === "refund"
                      ? linkSuggestedRefund(
                          request,
                          ledger.id,
                          transaction.id,
                          match.row.candidate_id,
                          amount,
                        )
                      : putMember(
                          request,
                          ledger.id,
                          match.row.candidate_id,
                          "payments",
                          transaction.id,
                          { applied_amount: amount },
                        ),
                  match.kind === "refund" ? "Refund linked." : "Payment added to claim.",
                );
              }}
            />
          ) : null,
        )}
      </details>
      <p role="status" aria-live="polite">
        {busy ? "Saving match…" : ""}
      </p>
      {error && <p role="alert">{error}</p>}
      {error && (
        <Button
          variant="quiet"
          disabled={busy}
          onClick={() => {
            void onChanged("");
            setRevision((value) => value + 1);
          }}
        >
          Review latest matches
        </Button>
      )}
    </section>
  );
}
function Reasons({ row }: { row: TransactionSuggestion | GroupSuggestion }) {
  return (
    <p className="field-help">{row.reasons.map((reason) => reasonLabels[reason]).join(". ")}.</p>
  );
}
function Match({
  row,
  kind,
  transaction,
  disabled,
  onDismiss,
  onLink,
}: {
  row: TransactionSuggestion | GroupSuggestion;
  kind: "refund" | "reimbursement_group";
  transaction: TransactionDetail;
  disabled: boolean;
  onDismiss: () => void;
  onLink: (amount: string) => void;
}) {
  const { readOnly } = useClaims();
  const name =
    "name" in row.counterpart
      ? row.counterpart.name
      : (row.counterpart.merchant_display_name ?? "Purchase");
  return (
    <article className="suggestion-row" aria-label={name}>
      <h3>{name}</h3>
      <Money
        amount={"remaining" in row.counterpart ? row.counterpart.remaining : row.counterpart.amount}
        currency={row.counterpart.currency}
      />
      {"occurred_on" in row.counterpart && (
        <time dateTime={row.counterpart.occurred_on}>{row.counterpart.occurred_on}</time>
      )}
      <Reasons row={row} />
      {!readOnly && (
        <>
          <LinkAmount
            initialAmount={transaction.amount}
            currency={transaction.currency}
            disabled={disabled}
            onSave={onLink}
            label={kind === "refund" ? "Link as refund" : `Add to claim ${name}`}
          />
          <Button variant="quiet" disabled={disabled} onClick={onDismiss}>
            Dismiss
          </Button>
        </>
      )}
    </article>
  );
}
function LinkAmount({
  initialAmount,
  currency,
  disabled,
  onSave,
  label,
}: {
  initialAmount: string;
  currency: string;
  disabled: boolean;
  onSave: (amount: string) => void;
  label: string;
}) {
  const [amount, setAmount] = useState(initialAmount);
  const [invalid, setInvalid] = useState(false);
  return (
    <form
      className="suggestion-actions"
      onSubmit={(event) => {
        event.preventDefault();
        const parsed = parseDraftMoney(amount);
        if (parsed.tag !== "valid" || parsed.units === BigInt(0)) {
          setInvalid(true);
          return;
        }
        setInvalid(false);
        onSave(parsed.canonical);
      }}
    >
      <Field
        label="Amount to link"
        error={
          invalid ? "Enter an amount greater than zero, with up to four decimal places." : undefined
        }
      >
        <MoneyInput
          currency={currency}
          value={amount}
          onChange={(event) => setAmount(event.target.value)}
          disabled={disabled}
        />
      </Field>
      <Button type="submit" variant="secondary" disabled={disabled}>
        {label}
      </Button>
    </form>
  );
}
function ForgottenExpenses({
  rows,
  disabled,
  onDismiss,
  run,
}: {
  rows: TransactionSuggestion[];
  disabled: boolean;
  onDismiss: (id: string) => void;
  run: (operation: () => Promise<unknown>, message: string) => Promise<void>;
}) {
  const { request, ledger, readOnly } = useClaims();
  const [claims, setClaims] = useState<GroupPage | null>(null);
  const [selected, setSelected] = useState("");
  const [error, setError] = useState("");
  const [amounts, setAmounts] = useState(() =>
    Object.fromEntries(rows.map((row) => [row.candidate_id, row.counterpart.amount])),
  );
  const [confirmed, setConfirmed] = useState<string[]>([]);
  const [attempted, setAttempted] = useState(false);
  const [loadingClaims, setLoadingClaims] = useState(false);
  const claimRead = useRef(false);
  async function load(cursor?: string) {
    if (claimRead.current || attempted) return;
    claimRead.current = true;
    setLoadingClaims(true);
    try {
      const page = await listClaims(request, ledger.id, "open", cursor);
      setClaims(page);
      setSelected("");
      setError("");
    } catch (failure) {
      if (!(failure instanceof ApiFailure && failure.kind === "cancelled"))
        setError("Claims could not be loaded. Try again.");
    } finally {
      claimRead.current = false;
      setLoadingClaims(false);
    }
  }
  function addSet() {
    if (claimRead.current || !selected) return;
    const pending = rows
      .filter((row) => !confirmed.includes(row.candidate_id))
      .map((row) => ({ row, amount: parseDraftMoney(amounts[row.candidate_id]) }));
    if (pending.some(({ amount }) => amount.tag !== "valid" || amount.units === BigInt(0))) {
      setError("Enter amounts greater than zero, with up to four decimal places.");
      return;
    }
    setError("");
    setAttempted(true);
    void run(async () => {
      const completed = [...confirmed];
      try {
        for (const { row, amount } of pending) {
          if (amount.tag !== "valid") return;
          await putMember(request, ledger.id, selected, "expenses", row.candidate_id, {
            reimbursable_amount: amount.canonical,
            claim_status: "planned",
          });
          completed.push(row.candidate_id);
          setConfirmed([...completed]);
        }
      } catch (failure) {
        setError(
          `${completed.length} of ${rows.length} expenses confirmed added. Review the saved claim before continuing.`,
        );
        throw failure;
      }
    }, "Expenses added to claim.");
  }
  return (
    <article className="suggestion-row" aria-label="Possible forgotten expenses">
      <h3>Possible forgotten expenses</h3>
      <p className="field-help">
        These expenses together match this payment. Review them before adding to a claim.
      </p>
      {!readOnly && (
        <>
          <Button
            variant="quiet"
            disabled={disabled || attempted || loadingClaims}
            onClick={() => {
              void load();
            }}
          >
            Choose an open claim
          </Button>
          {claims && (
            <>
              <Field label="Claim">
                <Select
                  value={selected}
                  disabled={disabled || attempted || loadingClaims}
                  onChange={(event) => setSelected(event.target.value)}
                >
                  <option value="">Choose a claim</option>
                  {claims.items
                    .filter((claim) => claim.currency === rows[0].counterpart.currency)
                    .map((claim) => (
                      <option key={claim.id} value={claim.id}>
                        {claim.name}
                      </option>
                    ))}
                </Select>
              </Field>
              {claims.next_cursor && (
                <Button
                  variant="quiet"
                  disabled={disabled || attempted || loadingClaims}
                  onClick={() => {
                    void load(claims.next_cursor!);
                  }}
                >
                  More open claims
                </Button>
              )}
            </>
          )}
          <NavigationLink
            activePath="/transactions"
            href={attempted ? `/reimbursements/${selected}` : "/reimbursements"}
          >
            {attempted ? "Review saved claim" : "Create or review claims"}
          </NavigationLink>
        </>
      )}
      <ul>
        {rows.map((row) => (
          <li key={row.candidate_id}>
            <p>
              {row.counterpart.merchant_display_name ?? "Expense"}{" "}
              <Money amount={row.counterpart.amount} currency={row.counterpart.currency} />
            </p>
            <Reasons row={row} />
            {confirmed.includes(row.candidate_id) ? (
              <p role="status">Added to claim.</p>
            ) : (
              !readOnly && (
                <>
                  {selected && (
                    <Field
                      label={`Reimbursable amount for ${row.counterpart.merchant_display_name ?? "expense"}`}
                    >
                      <MoneyInput
                        currency={row.counterpart.currency}
                        value={amounts[row.candidate_id]}
                        disabled={disabled}
                        onChange={(event) =>
                          setAmounts({ ...amounts, [row.candidate_id]: event.target.value })
                        }
                      />
                    </Field>
                  )}
                  <Button
                    variant="quiet"
                    disabled={disabled || attempted || loadingClaims}
                    aria-label={`Dismiss ${row.counterpart.merchant_display_name ?? "expense"}`}
                    onClick={() => onDismiss(row.candidate_id)}
                  >
                    Dismiss
                  </Button>
                </>
              )
            )}
          </li>
        ))}
      </ul>
      {selected && !readOnly && (
        <Button variant="secondary" disabled={disabled || loadingClaims} onClick={addSet}>
          {confirmed.length
            ? "Add remaining expenses to claim"
            : `Add to claim ${claims?.items.find((claim) => claim.id === selected)?.name ?? ""}`}
        </Button>
      )}
      {error && <p role="alert">{error}</p>}
    </article>
  );
}
