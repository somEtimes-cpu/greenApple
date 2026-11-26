"use client";

import { useState } from "react";
import { Button } from "../../components/ui/button";
import { Field, Select } from "../../components/ui/field";
import { Money } from "../../components/ui/money";
import { MoneyInput } from "../../components/ui/money-input";
import { NavigationLink } from "../../components/ui/navigation";
import { InlineNotice } from "../../components/ui/inline-notice";
import {
  ClaimStatusSchema,
  ExpenseInputSchema,
  PaymentInputSchema,
  statusLabel,
  type Expense,
  type Payment,
  type MemberKind,
} from "./contracts";

export function MemberRow({
  member,
  kind,
  currency,
  editable,
  disabled,
  onSave,
  onRemove,
}: {
  member: Expense | Payment;
  kind: MemberKind;
  currency: string;
  editable: boolean;
  disabled: boolean;
  onSave: (input: unknown) => void;
  onRemove?: () => void;
}) {
  const tx = member.counterpart;
  return (
    <li className="claim-member">
      <div className="claim-heading">
        <NavigationLink activePath="/reimbursements" href={`/transactions/${tx.id}`}>
          {tx.merchant_display_name ?? statusLabel(tx.transaction_kind)}
        </NavigationLink>
        <Money amount={tx.amount} currency={tx.currency} />
      </div>
      <p className="claim-meta">
        <time dateTime={tx.occurred_on}>{tx.occurred_on}</time>
        <span>{statusLabel(tx.status)}</span>
      </p>
      <div className="claim-heading">
        <span>{kind === "expenses" ? "Reimbursable" : "Applied"}</span>
        <Money
          amount={
            "reimbursable_amount" in member ? member.reimbursable_amount : member.applied_amount
          }
          currency={currency}
        />
      </div>
      {"claim_status" in member && <p>{statusLabel(member.claim_status)}</p>}
      {"kind_warning" in member && member.kind_warning && (
        <p className="field-help">
          This payment is recorded as {statusLabel(tx.transaction_kind).toLowerCase()}.
        </p>
      )}
      {!member.active && (
        <p className="field-help">Voided transactions don’t count toward claim totals.</p>
      )}
      {editable && member.active && (
        <MemberAmountForm
          kind={kind}
          currency={currency}
          initialAmount={
            "reimbursable_amount" in member ? member.reimbursable_amount : member.applied_amount
          }
          initialStatus={"claim_status" in member ? member.claim_status : "planned"}
          disabled={disabled}
          onSave={onSave}
          label="Save amount"
        />
      )}
      {onRemove && (
        <Button variant="quiet" disabled={disabled} onClick={onRemove}>
          Remove {kind === "expenses" ? "expense" : "payment"}
        </Button>
      )}
    </li>
  );
}
export function MemberAmountForm({
  kind,
  currency,
  initialAmount,
  initialStatus = "planned",
  disabled,
  onSave,
  label = "Add to claim",
}: {
  kind: MemberKind;
  currency: string;
  initialAmount: string;
  initialStatus?: Expense["claim_status"];
  disabled: boolean;
  onSave: (input: unknown) => void;
  label?: string;
}) {
  const [amount, setAmount] = useState(initialAmount);
  const [status, setStatus] = useState(initialStatus);
  const [invalid, setInvalid] = useState(false);
  return (
    <form
      className="claim-form"
      aria-label={kind === "expenses" ? "Expense amount" : "Reimbursement amount"}
      onSubmit={(event) => {
        event.preventDefault();
        const input =
          kind === "expenses"
            ? { reimbursable_amount: amount, claim_status: status }
            : { applied_amount: amount };
        const valid = (kind === "expenses" ? ExpenseInputSchema : PaymentInputSchema).safeParse(
          input,
        ).success;
        setInvalid(!valid);
        if (valid) onSave(input);
      }}
    >
      <fieldset disabled={disabled}>
        <div className="claim-columns">
          <Field label={kind === "expenses" ? "Reimbursable amount" : "Applied amount"} required>
            <MoneyInput
              currency={currency}
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
            />
          </Field>
          {kind === "expenses" && (
            <Field label="Claim status">
              <Select
                value={status}
                onChange={(event) => setStatus(event.target.value as typeof status)}
              >
                {ClaimStatusSchema.options.map((value) => (
                  <option key={value} value={value}>
                    {statusLabel(value)}
                  </option>
                ))}
              </Select>
            </Field>
          )}
        </div>
        <Button type="submit" variant="secondary">
          {label}
        </Button>
      </fieldset>
      {invalid && (
        <InlineNotice tone="error">
          Enter {kind === "payments" ? "a positive" : "a non-negative"} amount with up to four
          decimal places.
        </InlineNotice>
      )}
    </form>
  );
}
