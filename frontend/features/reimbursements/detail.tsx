"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Button } from "../../components/ui/button";
import { Chip } from "../../components/ui/chip";
import { Sheet } from "../../components/ui/dialog";
import { Field } from "../../components/ui/field";
import { MoneyInput } from "../../components/ui/money-input";
import { InlineNotice } from "../../components/ui/inline-notice";
import { NavigationLink } from "../../components/ui/navigation";
import { useNavigationTransition } from "../../lib/navigation-transition";
import { ApiFailure } from "../../lib/api";
import { changeStatus, claimError, deleteClaim, getClaim, putMember, removeMember } from "./api";
import {
  amountInput,
  isEmpty,
  lifecycle,
  statusLabel,
  type GroupDetail,
  type MemberKind,
} from "./contracts";
import { ClaimEditor } from "./editor";
import { ClaimFigures } from "./figures";
import { MemberRow } from "./members";
import { TransactionPicker } from "./transaction-picker";
import { useClaims, useClaimWrite } from "./session";

type Action = "submit" | "approve" | "close" | "cancel" | "delete";
const actionLabels = {
  submit: "Submit claim",
  approve: "Set approved amount",
  close: "Close claim",
  cancel: "Cancel claim",
  delete: "Delete empty claim",
};
const memberLabels = { expenses: "Expenses", payments: "Reimbursements" } as const;

export function ClaimDetail({ id }: { id: string }) {
  const { request, ledger, readOnly } = useClaims();
  const write = useClaimWrite(id);
  const reviewed = write.reviewed;
  const navigate = useNavigationTransition();
  const router = useRouter();
  const [group, setGroup] = useState<GroupDetail | null>(null);
  const [page, setPage] = useState<GroupDetail | null>(null);
  const [cursors, setCursors] = useState<{ expense_cursor?: string; payment_cursor?: string }>({});
  const [readError, setReadError] = useState("");
  const [missing, setMissing] = useState(false);
  const [loading, setLoading] = useState(false);
  const [editing, setEditing] = useState(false);
  const [picker, setPicker] = useState<MemberKind | null>(null);
  const [action, setAction] = useState<Action | null>(null);
  const [revision, setRevision] = useState(0);
  const [paymentWarning, setPaymentWarning] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const failedRead = useCallback(
    (failure: unknown) => {
      if (failure instanceof ApiFailure && failure.kind === "cancelled") return;
      if (failure instanceof ApiFailure && failure.kind === "http" && failure.status === 404) {
        setGroup(null);
        setPage(null);
        setMissing(true);
        reviewed();
      } else setReadError(claimError(failure));
      setLoading(false);
    },
    [reviewed],
  );
  useEffect(() => {
    let current = true;
    void getClaim(request, ledger.id, id)
      .then((value) => {
        if (!current) return;
        setPage(value);
        setGroup(value);
        setLoading(false);
      })
      .catch((failure: unknown) => {
        if (current) failedRead(failure);
      });
    return () => {
      current = false;
    };
  }, [request, ledger.id, id, revision, failedRead]);
  function saved(value: GroupDetail) {
    setMissing(false);
    setPaymentWarning("kind_warning" in value && value.kind_warning === true);
    setGroup(value);
    setPage(value);
    setCursors({});
    setPicker(null);
    setEditing(false);
    setAction(null);
  }
  async function refresh() {
    setLoading(true);
    setReadError("");
    try {
      const value = await getClaim(request, ledger.id, id);
      saved(value);
      reviewed();
    } catch (failure) {
      failedRead(failure);
    } finally {
      setLoading(false);
    }
  }
  async function readPage(next: typeof cursors) {
    setLoading(true);
    setReadError("");
    try {
      const value = await getClaim(request, ledger.id, id, next);
      setPage(value);
      setCursors(next);
    } catch (failure) {
      failedRead(failure);
    } finally {
      setLoading(false);
    }
  }
  const disabled = write.disabled || loading;
  const shown = page ?? group;
  return (
    <section className="claims-view" aria-label="Claim detail">
      <NavigationLink activePath={`/reimbursements/${id}`} href="/reimbursements">
        Back to claims
      </NavigationLink>
      {readError && <InlineNotice tone="error">{readError}</InlineNotice>}
      {!group || !shown ? (
        <>
          <p role="status">
            {missing
              ? "This claim isn’t available."
              : readError
                ? "Couldn’t load this claim."
                : "Loading claim…"}
          </p>
          {!missing && (
            <Button
              variant="quiet"
              onClick={() => {
                setReadError("");
                setRevision((value) => value + 1);
              }}
            >
              Retry
            </Button>
          )}
        </>
      ) : (
        <>
          <div className="page-title claim-heading">
            <h1 ref={heading} tabIndex={-1}>
              {group.name}
            </h1>
            <Chip>{statusLabel(shown.status)}</Chip>
          </div>
          <p className="claim-meta">
            {group.start_date && <time dateTime={group.start_date}>{group.start_date}</time>}
            {group.end_date && (
              <span>
                to <time dateTime={group.end_date}>{group.end_date}</time>
              </span>
            )}
          </p>
          {group.description && <p className="transaction-notes">{group.description}</p>}
          <ClaimFigures group={shown} detailed />
          <div className="claim-actions">
            <Button variant="quiet" disabled={write.busy || loading} onClick={() => void refresh()}>
              Refresh
            </Button>
            {!readOnly && (
              <Button variant="secondary" disabled={disabled} onClick={() => setEditing(true)}>
                Edit claim
              </Button>
            )}
          </div>
          {readOnly && <p>You have view-only access to this ledger.</p>}
          {paymentWarning && (
            <p className="field-help">This payment wasn’t recorded as a reimbursement.</p>
          )}
          {write.error && <InlineNotice tone="error">{write.error}</InlineNotice>}
          {write.uncertain && (
            <p role="alert">
              The save outcome is unknown.{" "}
              {write.uncertainTarget === id ? (
                "Refresh the claim before doing anything else."
              ) : (
                <NavigationLink
                  activePath={`/reimbursements/${id}`}
                  href={
                    write.uncertainTarget === "create"
                      ? "/reimbursements"
                      : `/reimbursements/${write.uncertainTarget}`
                  }
                >
                  Check the claim
                </NavigationLink>
              )}
            </p>
          )}
          {write.busy && <p role="status">Saving claim…</p>}
          {(["expenses", "payments"] as const).map((kind) => (
            <section className="claim-members" key={kind} aria-label={memberLabels[kind]}>
              <div className="claim-heading">
                <h2>{memberLabels[kind]}</h2>
                {!readOnly && lifecycle(shown.status).putMember && (
                  <Button variant="secondary" disabled={disabled} onClick={() => setPicker(kind)}>
                    {kind === "expenses" ? "Add expenses" : "Add reimbursement"}
                  </Button>
                )}
              </div>
              {!shown[kind].length && (
                <p className="field-help">
                  {cursors[`${kind === "expenses" ? "expense" : "payment"}_cursor`]
                    ? "Nothing on this page."
                    : kind === "expenses"
                      ? "No expenses added yet."
                      : "No reimbursements recorded yet."}
                </p>
              )}
              <ul className="claim-list">
                {shown[kind].map((member) => (
                  <MemberRow
                    key={`${member.transaction_id}/${group.updated_at}/${"reimbursable_amount" in member ? member.reimbursable_amount + member.claim_status : member.applied_amount}`}
                    member={member}
                    kind={kind}
                    currency={shown.currency}
                    editable={!readOnly && lifecycle(shown.status).putMember}
                    disabled={disabled}
                    onSave={(input) =>
                      void write.run(
                        () => putMember(request, ledger.id, id, kind, member.transaction_id, input),
                        saved,
                      )
                    }
                    onRemove={
                      readOnly
                        ? undefined
                        : () =>
                            void write.run(
                              () =>
                                removeMember(request, ledger.id, id, kind, member.transaction_id),
                              (value) => {
                                saved(value);
                                heading.current?.focus();
                              },
                            )
                    }
                  />
                ))}
              </ul>
              <div className="claim-actions">
                {cursors[`${kind === "expenses" ? "expense" : "payment"}_cursor`] && (
                  <Button variant="quiet" disabled={disabled} onClick={() => void readPage({})}>
                    First {kind}
                  </Button>
                )}
                {shown[kind === "expenses" ? "next_expense_cursor" : "next_payment_cursor"] && (
                  <Button
                    variant="secondary"
                    disabled={disabled}
                    onClick={() =>
                      void readPage({
                        ...cursors,
                        [kind === "expenses" ? "expense_cursor" : "payment_cursor"]:
                          shown[
                            kind === "expenses" ? "next_expense_cursor" : "next_payment_cursor"
                          ]!,
                      })
                    }
                  >
                    Next {kind}
                  </Button>
                )}
              </div>
            </section>
          ))}
          {!readOnly && (
            <div className="claim-actions">
              {(["submit", "approve", "close", "cancel", "delete"] as const)
                .filter((item) =>
                  item === "delete"
                    ? isEmpty(group) && isEmpty(shown)
                    : lifecycle(shown.status)[item],
                )
                .map((item) => (
                  <Button
                    key={item}
                    variant={item === "cancel" || item === "delete" ? "danger" : "secondary"}
                    disabled={disabled}
                    onClick={() => setAction(item)}
                  >
                    {item === "submit" && shown.status !== "open"
                      ? "Update submitted amount"
                      : actionLabels[item]}
                  </Button>
                ))}
            </div>
          )}
          {editing && (
            <ClaimEditor group={group} onClose={() => setEditing(false)} onSaved={saved} />
          )}
          {picker && (
            <TransactionPicker
              kind={picker}
              currency={shown.currency}
              disabled={disabled}
              error={write.error}
              onClose={() => {
                if (!write.busy) setPicker(null);
              }}
              onAdd={(transactionId, input) =>
                void write.run(
                  () => putMember(request, ledger.id, id, picker, transactionId, input),
                  saved,
                )
              }
            />
          )}
          {action && (
            <LifecycleSheet
              action={action}
              group={shown}
              disabled={disabled}
              error={write.error}
              onClose={() => {
                if (!write.busy) setAction(null);
              }}
              onConfirm={(amount) => {
                if (action === "delete")
                  void write.run(
                    () => deleteClaim(request, ledger.id, id),
                    () => {
                      if (navigate) navigate("/reimbursements", "back");
                      else router.push("/reimbursements");
                    },
                  );
                else
                  void write.run(
                    () =>
                      changeStatus(
                        request,
                        ledger.id,
                        id,
                        action === "submit"
                          ? { status: "submitted", ...(amount ? { submitted_amount: amount } : {}) }
                          : action === "approve"
                            ? { status: "submitted", approved_amount: amount || null }
                            : { status: action === "close" ? "closed" : "cancelled" },
                      ),
                    saved,
                  );
              }}
            />
          )}
        </>
      )}
    </section>
  );
}
function LifecycleSheet({
  action,
  group,
  disabled,
  error,
  onClose,
  onConfirm,
}: {
  action: Action;
  group: GroupDetail;
  disabled: boolean;
  error: string;
  onClose: () => void;
  onConfirm: (amount: string) => void;
}) {
  const [amount, setAmount] = useState(action === "approve" ? (group.approved_amount ?? "") : "");
  const [invalid, setInvalid] = useState(false);
  return (
    <Sheet open title={actionLabels[action]} onClose={onClose}>
      <form
        className="claim-form"
        onSubmit={(event) => {
          event.preventDefault();
          const valid = !amount || amountInput.safeParse(amount).success;
          setInvalid(!valid);
          if (valid) onConfirm(amount);
        }}
      >
        <fieldset disabled={disabled}>
          {(action === "submit" || action === "approve") && (
            <Field
              label={action === "submit" ? "Submitted amount" : "Approved amount"}
              hint={
                action === "submit"
                  ? group.status === "open"
                    ? "Leave blank to use the expense total."
                    : "Leave blank to keep the submitted amount."
                  : "Leave blank to use the submitted amount."
              }
            >
              <MoneyInput
                currency={group.currency}
                value={amount}
                onChange={(event) => setAmount(event.target.value)}
              />
            </Field>
          )}
          {(action === "close" || action === "cancel") && (
            <p>A closed claim can’t be reopened. Its transactions stay in your history.</p>
          )}
          {action === "delete" && <p>Delete this empty claim?</p>}
          <Button
            type="submit"
            variant={action === "delete" || action === "cancel" ? "danger" : "primary"}
          >
            {action === "approve" ? "Save approved amount" : actionLabels[action]}
          </Button>
        </fieldset>
        {invalid && (
          <InlineNotice tone="error">
            Enter an amount like 120.50 (up to four decimal places).
          </InlineNotice>
        )}
        {error && <InlineNotice tone="error">{error}</InlineNotice>}
      </form>
    </Sheet>
  );
}
