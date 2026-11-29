"use client";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { useReadCooldown, useTransactionWorkspace } from "./workspace";
import { isDirty, validateDraft, type Draft, type DraftErrors, type DraftFields } from "./draft";
import { ConfirmDialog } from "./confirm-dialog";
import { paymentLabel } from "./references";
import type { TransactionDetail } from "./contracts";
import { Button } from "../../components/ui/button";
import { TransactionDraftForm, labels } from "./transaction-draft-form";
import { useNavigationTransition } from "../../lib/navigation-transition";
import { historyCapture } from "./history-motion";
import { markSavedTransaction } from "./saved-wash";
import { InlineNotice } from "../../components/ui/inline-notice";
import { ItemsSection } from "./items-section";

type FormActions = {
  onSaved?: (id: string) => void;
  onDiscard?: () => void;
  onHistory?: () => void;
};
export function TransactionForm({
  transactionId,
  ...actions
}: { transactionId?: string } & FormActions) {
  const { state } = useTransactionWorkspace();
  const ready =
    !!state.draft ||
    state.detail.tag === "failed" ||
    (state.detail.tag === "ready" && state.detail.data.status === "voided");
  return (
    <div data-transaction-surface={transactionId ?? "new"} data-transition-ready={ready}>
      <TransactionFormContent transactionId={transactionId} {...actions} />
    </div>
  );
}
function TransactionFormContent({
  transactionId,
  ...actions
}: { transactionId?: string } & FormActions) {
  const workspace = useTransactionWorkspace();
  const { state, beginCreate, beginEdit } = workspace;
  const ledgerId = state.ledger?.id;
  useEffect(() => {
    if (state.tag !== "ready" || !ledgerId || state.readOnly) return;
    if (transactionId) void beginEdit(transactionId);
    else beginCreate();
  }, [state.tag, state.readOnly, ledgerId, transactionId, beginCreate, beginEdit]);
  if (state.tag !== "ready" || !state.ledger) return <p>Choose a ledger to continue.</p>;
  if (state.readOnly && !state.draft) return <p>This ledger is read-only.</p>;
  if (!state.draft)
    return transactionId ? (
      <InitialEditState transactionId={transactionId} />
    ) : (
      <p>{state.save.tag === "succeeded" ? "Transaction saved." : "Getting things ready…"}</p>
    );
  if ((state.draft.baseline?.id ?? undefined) !== transactionId)
    return <RetainedDraft transactionId={transactionId} />;
  return <ManualForm draft={state.draft} {...actions} />;
}
function InitialEditState({ transactionId }: { transactionId: string }) {
  const { state, beginEdit } = useTransactionWorkspace();
  const message = useRef<HTMLDivElement>(null);
  const failed = state.detail.tag === "failed" ? state.detail : null;
  const voided =
    state.detail.tag === "ready" &&
    state.detail.data.id === transactionId &&
    state.detail.data.status === "voided";
  const cooling = useReadCooldown(failed?.retryAt);
  useLayoutEffect(() => {
    if (failed || voided) message.current?.focus();
  }, [failed, voided]);
  if (failed || voided)
    return (
      <div
        ref={message}
        tabIndex={-1}
        role={failed ? "alert" : "status"}
        aria-label="Edit unavailable"
      >
        <p>{failed ? failed.error : "This transaction is voided and cannot be edited."}</p>
        {failed?.retryable && (
          <button
            type="button"
            disabled={cooling}
            onClick={() => {
              void beginEdit(transactionId);
            }}
          >
            Retry loading transaction
          </button>
        )}
        {voided && <Link href={`/transactions/${transactionId}`}>View read-only detail</Link>}
      </div>
    );
  return <p role="status">Loading transaction…</p>;
}
function ManualForm({ draft, onSaved, onDiscard, onHistory }: { draft: Draft } & FormActions) {
  const workspace = useTransactionWorkspace();
  const { state, updateDraft } = workspace;
  const router = useRouter();
  const navigate = useNavigationTransition();
  const [localErrors, setErrors] = useState<DraftErrors>({});
  const errors = state.save.errors ?? localErrors;
  const [replace, setReplace] = useState(false);
  const [trigger, setTrigger] = useState<HTMLElement | null>(null);
  const [action, setAction] = useState<"discard" | "resend" | "patch" | null>(null);
  const voided =
    state.save.code === "transaction_voided" ||
    (draft.baseline &&
      state.detail.tag === "ready" &&
      state.detail.data.id === draft.baseline.id &&
      state.detail.data.status === "voided");
  const disabled = state.readOnly || state.save.tag === "submitting" || !!voided;
  const detailCooling = useReadCooldown(state.detail.tag === "failed" ? state.detail.retryAt : 0);
  async function submit(confirmed = false, attempt = workspace.getSnapshot()) {
    const reviewed = attempt.draft;
    // Blur normalization can commit before React Hook Form's asynchronous submit callback.
    if (!reviewed || reviewed.initialFields !== draft.initialFields) return;
    const found = validateDraft(reviewed, attempt.refs).errors;
    setErrors(found);
    if (Object.keys(found).length) return;
    const result = await workspace.saveDraft(confirmed, reviewed);
    if (result?.navigate) {
      markSavedTransaction(state.ledger!.id, result.detail.id);
      if (onSaved) onSaved(result.detail.id);
      else if (navigate)
        navigate(
          `/transactions/${result.detail.id}`,
          undefined,
          historyCapture({
            id: draft.baseline?.id ?? "new",
            destination: "surface",
            targetId: result.detail.id,
          }),
        );
      else router.push(`/transactions/${result.detail.id}`);
    }
  }
  return (
    <TransactionDraftForm
      draft={draft}
      refs={state.refs}
      errors={errors}
      disabled={disabled}
      busy={state.save.tag === "submitting"}
      label="Manual transaction"
      getDraft={() => workspace.getSnapshot().draft}
      onChange={updateDraft}
      onSubmit={(reviewed) => submit(false, { ...workspace.getSnapshot(), draft: reviewed })}
      onRetryCategories={workspace.refreshCategories}
      onRetryMethods={workspace.refreshMethods}
      afterAllocations={
        draft.baseline && (
          // Item categories save on their own and can re-split categories, so they
          // stay on the transaction page instead of joining this draft.
          <ItemsSection
            items={draft.baseline.items ?? []}
            currency={draft.baseline.currency}
            categories={state.refs.categories}
            disabled
            note="To change an item’s category, save or discard this edit, then open the transaction."
          />
        )
      }
    >
      {draft.baseline &&
        (state.save.tag === "uncertain" ||
          state.save.code === "transaction_state_conflict" ||
          state.save.code === "allocation_state_conflict") && (
          <InlineNotice tone="warn">
            Review the latest saved version before continuing.{" "}
            <Button
              variant="quiet"
              disabled={disabled}
              onClick={(event) => {
                if (isDirty(draft) || state.save.tag === "uncertain") {
                  setTrigger(event.currentTarget);
                  setReplace(true);
                } else void workspace.beginEdit(draft.baseline!.id, true);
              }}
            >
              Load latest saved version
            </Button>
          </InlineNotice>
        )}
      <ConfirmDialog
        open={replace}
        intent="discard"
        returnFocus={trigger}
        onCancel={() => setReplace(false)}
        onConfirm={async () => {
          await workspace.beginEdit(draft.baseline!.id, true);
          setReplace(false);
        }}
      />
      {state.save.error && <InlineNotice tone="error">{state.save.error}</InlineNotice>}
      {state.readOnly && (
        <InlineNotice tone="error">
          This ledger is read-only. Your draft is kept so you can review or discard it.
        </InlineNotice>
      )}
      {voided && draft.baseline && (
        <InlineNotice tone="warn">
          This transaction is voided.{" "}
          <Link href={`/transactions/${draft.baseline.id}`}>View it</Link>
        </InlineNotice>
      )}
      {state.save.tag === "uncertain" && (
        <>
          <InlineNotice tone="error">
            {draft.baseline
              ? "We couldn’t confirm the save. Check the latest saved version before saving again."
              : "The save may have gone through, but we couldn’t confirm it. Don’t save again yet: check History first. A matching entry there may have come from an earlier save."}
          </InlineNotice>
          <Link
            href="/transactions"
            onClick={
              onHistory
                ? (event) => {
                    if (
                      event.button !== 0 ||
                      event.metaKey ||
                      event.ctrlKey ||
                      event.shiftKey ||
                      event.altKey
                    )
                      return;
                    event.preventDefault();
                    onHistory();
                  }
                : undefined
            }
          >
            View history
          </Link>
          {state.save.submitted && (
            <details>
              <summary>Submitted draft values</summary>
              <ReviewValues
                fields={state.save.submitted.fields}
                allocations={state.save.submitted.rows}
              />
            </details>
          )}
          {draft.baseline ? (
            <>
              <button
                type="button"
                disabled={disabled || detailCooling || state.detail.tag === "loading"}
                onClick={() => {
                  void workspace.loadDetail(draft.baseline!.id);
                }}
              >
                Check latest saved version
              </button>
              {state.detail.tag === "failed" && <p role="alert">{state.detail.error}</p>}
              {state.save.reviewed &&
                state.detail.tag === "ready" &&
                state.detail.data.id === draft.baseline.id && (
                  <section aria-label="Latest saved version">
                    <h2>Latest saved version</h2>
                    <p>{state.detail.data.status}</p>
                    <ReviewValues
                      fields={state.detail.data}
                      allocations={state.detail.data.allocations}
                    />
                  </section>
                )}
              <button
                type="button"
                disabled={
                  disabled ||
                  !state.save.reviewed ||
                  (state.detail.tag === "ready" && state.detail.data.status === "voided")
                }
                onClick={(event) => {
                  setTrigger(event.currentTarget);
                  setAction("patch");
                }}
              >
                Save reviewed changes
              </button>
            </>
          ) : (
            <button
              type="button"
              disabled={disabled}
              onClick={(event) => {
                setTrigger(event.currentTarget);
                setAction("resend");
              }}
            >
              Save as another transaction
            </button>
          )}
        </>
      )}
      <div className="transaction-form-actions glass">
        <Button
          variant="primary"
          size="lg"
          type="submit"
          disabled={disabled || state.save.tag === "uncertain"}
        >
          {state.save.tag === "submitting" ? "Saving…" : "Save"}
        </Button>
        <Button
          variant="quiet"
          size="lg"
          data-discard-transaction
          onClick={(event) => {
            if (
              isDirty(draft) ||
              state.save.tag === "uncertain" ||
              state.save.tag === "submitting"
            ) {
              setTrigger(event.currentTarget);
              setAction("discard");
            } else {
              workspace.discardDraft();
              if (onDiscard) onDiscard();
              else router.push("/transactions");
            }
          }}
        >
          Discard
        </Button>
      </div>
      <ConfirmDialog
        open={action !== null}
        intent={action ?? "discard"}
        returnFocus={trigger}
        onCancel={() => setAction(null)}
        onConfirm={async () => {
          if (action === "discard") {
            workspace.discardDraft();
            if (onDiscard) onDiscard();
            else router.push("/transactions");
          } else await submit(true);
          setAction(null);
        }}
      />
    </TransactionDraftForm>
  );
}

function RetainedDraft({ transactionId }: { transactionId?: string }) {
  const workspace = useTransactionWorkspace();
  const [confirm, setConfirm] = useState(false);
  const [trigger, setTrigger] = useState<HTMLElement | null>(null);
  const draft = workspace.state.draft!;
  return (
    <>
      <InlineNotice>
        You have another unsaved draft. Finish or discard it before starting a new one.
      </InlineNotice>
      <Link href={draft.baseline ? `/transactions/${draft.baseline.id}/edit` : "/transactions/new"}>
        Resume draft
      </Link>
      <button
        type="button"
        onClick={(event) => {
          setTrigger(event.currentTarget);
          setConfirm(true);
        }}
      >
        Discard it and continue
      </button>
      <ConfirmDialog
        open={confirm}
        intent="discard"
        returnFocus={trigger}
        onCancel={() => setConfirm(false)}
        onConfirm={async () => {
          workspace.discardDraft();
          if (transactionId) await workspace.beginEdit(transactionId);
          else workspace.beginCreate();
          setConfirm(false);
        }}
      />
    </>
  );
}
function ReviewValues({
  fields,
  allocations,
}: {
  fields: DraftFields | Pick<TransactionDetail, keyof DraftFields>;
  allocations: { category_id: string; amount: string }[];
}) {
  const { state } = useTransactionWorkspace();
  const method =
    state.refs.methods.tag === "ready" &&
    state.refs.methods.data.find((row) => row.id === fields.payment_method_id);
  return (
    <>
      <dl>
        {(
          Object.keys(fields).filter(
            (key) => key !== "allocations" && key !== "body" && Object.hasOwn(labels, key),
          ) as (keyof DraftFields)[]
        ).map((key) => (
          <div key={key}>
            <dt>{labels[key]}</dt>
            <dd className={key === "notes" ? "transaction-notes" : undefined}>
              {key === "payment_method_id"
                ? fields[key]
                  ? method
                    ? paymentLabel(method)
                    : "Payment method unavailable"
                  : "No payment method recorded"
                : fields[key] || "Not recorded"}
            </dd>
          </div>
        ))}
      </dl>
      <p>Categories</p>
      <ul>
        {allocations.map((row, index) => {
          const category =
            state.refs.categories.tag === "ready" &&
            state.refs.categories.data.find((item) => item.id === row.category_id);
          return (
            <li key={index}>
              {category ? category.name : "Category unavailable"}, {fields.currency} {row.amount}
            </li>
          );
        })}
      </ul>
    </>
  );
}
