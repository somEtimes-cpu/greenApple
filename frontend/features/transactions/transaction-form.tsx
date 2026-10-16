"use client";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { useForm } from "react-hook-form";
import { useReadCooldown, useTransactionWorkspace } from "./workspace";
import { AllocationEditor, describeBalance } from "./allocation-editor";
import { PaymentMethodSelector } from "./reference-selectors";
import { parseDraftMoney } from "./money";
import { isDirty, validateDraft, type Draft, type DraftErrors, type DraftFields } from "./draft";
import { ConfirmDialog } from "./confirm-dialog";
import { paymentLabel } from "./references";
import type { TransactionDetail } from "./contracts";

const messages: Record<string, string> = {
  required: "Enter an amount.", money: "Use a non-negative decimal with at most four decimal places and fifteen whole digits.",
  direction_kind: "Choose a transaction kind compatible with the direction.", currency: "Use a three-letter currency code.",
  date: "Enter a valid business date.", instant: "Use a valid date and time with seconds and an explicit UTC offset or Z, up to six fractional digits.",
  text: "Review this text for length and unsupported characters.", method: "Choose an available payment method or leave it blank.",
  rows: "Each allocation needs a unique Category and a positive exact amount.", balance: "Allocations must equal the total exactly. Zero amounts need no allocations.",
  category: "Review unavailable or incompatible Categories.", categories_unavailable: "Reload Categories before saving a positive amount.",
  row_limit: "Use at most 100 allocations for a replacement.", body_size: "Reduce the transaction text before saving.", voided: "A voided transaction cannot be edited.",
};
const labels: Record<keyof DraftErrors, string> = { amount: "Amount", currency: "Currency", direction: "Direction", transaction_kind: "Transaction kind", occurred_on: "Business date", occurred_at: "Exact time", merchant_display_name: "Merchant", source_name: "Source", payment_method_id: "Payment method", notes: "Notes", allocations: "Allocations", body: "Transaction" };

export function TransactionForm({ transactionId }: { transactionId?: string }) {
  const workspace = useTransactionWorkspace();
  const { state, beginCreate, beginEdit } = workspace;
  const ledgerId = state.ledger?.id;
  useEffect(() => {
    if (state.tag !== "ready" || !ledgerId || state.readOnly) return;
    if (transactionId) void beginEdit(transactionId); else beginCreate();
  }, [state.tag, state.readOnly, ledgerId, transactionId, beginCreate, beginEdit]);
  if (state.tag !== "ready" || !state.ledger) return <p>Select an available ledger to continue.</p>;
  if (state.readOnly && !state.draft) return <p>This ledger is read-only.</p>;
  if (!state.draft) return transactionId ? <InitialEditState transactionId={transactionId} /> : <p>{state.save.tag === "succeeded" ? "Transaction saved." : "Preparing transaction…"}</p>;
  if ((state.draft.baseline?.id ?? undefined) !== transactionId) return <RetainedDraft transactionId={transactionId} />;
  return <ManualForm draft={state.draft} />;
}
function InitialEditState({ transactionId }: { transactionId: string }) {
  const { state, beginEdit } = useTransactionWorkspace();
  const message = useRef<HTMLDivElement>(null);
  const failed = state.detail.tag === "failed" ? state.detail : null;
  const voided = state.detail.tag === "ready" && state.detail.data.id === transactionId && state.detail.data.status === "voided";
  const cooling = useReadCooldown(failed?.retryAt);
  useLayoutEffect(() => { if (failed || voided) message.current?.focus(); }, [failed, voided]);
  if (failed || voided) return <div ref={message} tabIndex={-1} role={failed ? "alert" : "status"} aria-label="Edit unavailable">
    <p>{failed ? failed.error : "This transaction is voided and cannot be edited."}</p>
    {failed?.retryable && <button type="button" disabled={cooling} onClick={() => { void beginEdit(transactionId); }}>Retry loading transaction</button>}
    {voided && <Link href={`/transactions/${transactionId}`}>View read-only detail</Link>}
  </div>;
  return <p role="status">Loading transaction for editing…</p>;
}
function ManualForm({ draft }: { draft: Draft }) {
  const workspace = useTransactionWorkspace();
  const { state, updateDraft } = workspace;
  const router = useRouter();
  const id = useId();
  const summary = useRef<HTMLDivElement>(null);
  const details = useRef<HTMLDetailsElement>(null);
  const focusErrors = useRef(false);
  const [localErrors, setErrors] = useState<DraftErrors>({});
  const errors = state.save.errors ?? localErrors;
  const [announcement, setAnnouncement] = useState("");
  const [replace, setReplace] = useState(false);
  const [trigger, setTrigger] = useState<HTMLElement | null>(null);
  const [action, setAction] = useState<"discard" | "resend" | "patch" | null>(null);
  const { register, handleSubmit } = useForm<DraftFields>({ values: draft.fields, shouldUnregister: false });
  const voided = state.save.code === "transaction_voided" || (draft.baseline && state.detail.tag === "ready" && state.detail.data.id === draft.baseline.id && state.detail.data.status === "voided");
  const disabled = state.readOnly || state.save.tag === "submitting" || !!voided;
  const categoryCooling = useReadCooldown(state.refs.categories.tag === "failed" ? state.refs.categories.retryAt : 0);
  const detailCooling = useReadCooldown(state.detail.tag === "failed" ? state.detail.retryAt : 0);
  useLayoutEffect(() => {
    if (!focusErrors.current && !state.save.errors) return;
    focusErrors.current = false;
    if (details.current && ["occurred_at", draft.fields.direction === "outflow" ? "source_name" : "merchant_display_name"].some((key) => Object.hasOwn(errors, key))) details.current.open = true;
    summary.current?.focus();
  }, [errors, draft.fields.direction, state.save.errors]);
  function change<K extends keyof DraftFields>(key: K, value: DraftFields[K]) {
    let rows = draft.rows;
    if (key === "amount" && draft.mode === "single" && rows.length === 1 && state.refs.categories.tag === "ready") {
      const category = state.refs.categories.data.find((item) => item.id === rows[0].category_id);
      const amount = parseDraftMoney(value);
      if (category?.is_active && (category.direction_scope === "both" || category.direction_scope === draft.fields.direction) && amount.tag === "valid" && amount.units > BigInt("0")) rows = [{ ...rows[0], amount: amount.canonical }];
    }
    updateDraft({ ...draft, fields: { ...draft.fields, [key]: value }, rows });
  }
  const fieldId = (key: keyof DraftErrors) => `${id}-${key}`;
  function text(key: keyof DraftFields, label: string, type = "text", help?: string) {
    return <div className="form-field">
      <label htmlFor={fieldId(key)}>{label.replace("Business date", "Date").replace(/ \(required\)| \(optional\)/g, "")}</label>
      <input {...register(key, { onChange: (event) => change(key, event.target.value) })} id={fieldId(key)} aria-label={label} type={type} inputMode={key === "amount" ? "decimal" : undefined} aria-required={["amount", "currency", "occurred_on"].includes(key)} value={draft.fields[key]} disabled={disabled} aria-invalid={!!errors[key]} aria-describedby={`${fieldId(key)}-help`} onBlur={() => {
        if (key === "amount") { const amount = parseDraftMoney(draft.fields.amount); if (amount.tag === "valid") change(key, amount.canonical); setAnnouncement(describeBalance(draft)); }
        if (key === "currency") change(key, draft.fields.currency.replace(/[a-z]/g, (letter) => letter.toUpperCase()));
      }} />
      <p className={errors[key] || key === "occurred_at" ? "field-help" : "sr-only"} id={`${fieldId(key)}-help`}>{errors[key] ? messages[errors[key]!] : help}</p>
    </div>;
  }
  async function submit(confirmed = false, attempt = workspace.getSnapshot()) {
    const reviewed = attempt.draft;
    // Blur normalization can commit before React Hook Form's asynchronous submit callback.
    if (!reviewed || reviewed.initialFields !== draft.initialFields) return;
    const found = validateDraft(reviewed, attempt.refs).errors;
    setAnnouncement(describeBalance(reviewed));
    focusErrors.current = Object.keys(found).length > 0;
    setErrors(found);
    if (focusErrors.current) return;
    const result = await workspace.saveDraft(confirmed, reviewed);
    if (result?.navigate) router.push(`/transactions/${result.detail.id}`);
  }
  return <form className="transaction-form" aria-label="Manual transaction" noValidate aria-busy={state.save.tag === "submitting"} onSubmit={(event) => { const attempt = workspace.getSnapshot(); void handleSubmit(() => submit(false, attempt))(event); }}>
    {Object.keys(errors).length > 0 && <div role="alert" aria-label="Review transaction" tabIndex={-1} ref={summary}>
      <p>Review the transaction before saving.</p>
      <ul>{(Object.entries(errors) as [keyof DraftErrors, string][]).map(([key, code]) => <li key={key}><a href={`#${fieldId(key)}`} onClick={(event) => {
        event.preventDefault();
        if (details.current && ["occurred_at", "source_name", "merchant_display_name"].includes(key)) details.current.open = true;
        const target = document.getElementById(fieldId(key));
        const control = target?.matches("input,select,textarea") ? target : target?.querySelector<HTMLElement>("input:not(:disabled),select:not(:disabled),textarea:not(:disabled)") ?? target;
        control?.focus();
      }}>{labels[key]}: {messages[code]}</a></li>)}</ul>
    </div>}
    <fieldset className="direction-choices" disabled={disabled} id={fieldId("direction")} aria-invalid={!!errors.direction} aria-describedby={`${fieldId("direction")}-help`}>
      <legend>Direction</legend>
      {(["outflow", "inflow"] as const).map((value) => <label className="direction-choice" key={value}><input {...register("direction")} type="radio" value={value} checked={draft.fields.direction === value} onChange={() => change("direction", value)} />{value === "outflow" ? "Money out" : "Money in"}</label>)}
      <p id={`${fieldId("direction")}-help`}>{errors.direction && messages[errors.direction]}</p>
    </fieldset>
    <div className="form-field"><label htmlFor={fieldId("transaction_kind")}>Transaction kind</label>
    <select {...register("transaction_kind")} id={fieldId("transaction_kind")} value={draft.fields.transaction_kind} disabled={disabled} aria-invalid={!!errors.transaction_kind} aria-describedby={`${fieldId("transaction_kind")}-help`} onChange={(event) => change("transaction_kind", event.target.value as DraftFields["transaction_kind"])}>
      {["purchase", "income", "refund", "reimbursement", "transfer", "adjustment"].map((kind) => <option key={kind} value={kind}>{kind[0].toUpperCase() + kind.slice(1)}</option>)}
    </select>
    <p className={errors.transaction_kind ? "field-help" : "sr-only"} id={`${fieldId("transaction_kind")}-help`}>{errors.transaction_kind ? messages[errors.transaction_kind] : "Refund and reimbursement are separate kinds. Transfers stay transfers."}</p></div>
    <div className="money-fields">{text("amount", "Amount (required)")}
    {text("currency", "Currency (required)")}</div>
    {text("occurred_on", "Business date (required)", "date", `Business date uses ledger timezone ${state.ledger?.timezone}. No exact time is inferred.`)}
    {draft.dateUnavailable && <p>Automatic ledger date is unavailable. Enter the business date explicitly.</p>}
    {draft.fields.direction === "outflow" ? text("merchant_display_name", "Merchant (optional)") : text("source_name", "Source (optional)")}
    <div id={fieldId("allocations")} tabIndex={-1}><AllocationEditor draft={draft} categories={state.refs.categories} onChange={updateDraft} onRetry={workspace.refreshCategories} announcement={announcement} onAnnounce={(next) => setAnnouncement(describeBalance(next))} disabled={disabled} error={!!errors.allocations} /></div>
    <button className="text-button refresh-categories" type="button" disabled={disabled || categoryCooling} onClick={workspace.refreshCategories}>Refresh Categories</button>
    <div id={fieldId("payment_method_id")}><PaymentMethodSelector value={draft.fields.payment_method_id} originalId={draft.baseline?.payment_method_id ?? null} load={state.refs.methods} onChange={(value) => change("payment_method_id", value)} onRetry={workspace.refreshMethods} disabled={disabled} error={!!errors.payment_method_id} /></div>
    <div className="form-field">
      <label htmlFor={fieldId("notes")}>Notes (optional)</label>
      <textarea {...register("notes")} id={fieldId("notes")} placeholder="Add a note…" rows={3} value={draft.fields.notes} disabled={disabled} aria-invalid={!!errors.notes} aria-describedby={`${fieldId("notes")}-help`} onChange={(event) => change("notes", event.target.value)} />
      <p className={errors.notes ? "field-help" : "sr-only"} id={`${fieldId("notes")}-help`}>{errors.notes ? messages[errors.notes] : "Do not enter full card or account credentials, passwords, or secrets."}</p>
    </div>
    <details className="more-details" ref={details}>
      <summary>More details</summary>
      <p className="field-help">Business date uses ledger timezone {state.ledger?.timezone}. No exact time is inferred.</p>
      {draft.fields.direction === "outflow" ? text("source_name", "Source (optional)") : text("merchant_display_name", "Merchant (optional)")}
      {text("occurred_at", "Exact time (optional, with UTC offset)", "text", "For example 2026-10-08T12:30:00-05:00. Blank means no exact time recorded.")}
    </details>
    <p className="field-help" id={fieldId("body")} tabIndex={-1}>{errors.body ? messages[errors.body] : draft.baseline ? "Editing replaces the fields you change; concurrent edits may be overwritten." : ""}</p>
    {draft.baseline && <button type="button" disabled={disabled} onClick={(event) => {
      if (isDirty(draft) || state.save.tag === "uncertain") { setTrigger(event.currentTarget); setReplace(true); }
      else void workspace.beginEdit(draft.baseline!.id, true);
    }}>Load latest saved version</button>}
    <ConfirmDialog open={replace} intent="discard" returnFocus={trigger} onCancel={() => setReplace(false)} onConfirm={async () => { await workspace.beginEdit(draft.baseline!.id, true); setReplace(false); }} />
    {state.save.error && <p role="alert">{state.save.error}</p>}
    {state.readOnly && <p role="alert">This ledger is read-only. Your same-ledger draft is kept for review or deliberate discard.</p>}
    {voided && draft.baseline && <p>This transaction is voided. <Link href={`/transactions/${draft.baseline.id}`}>View current read-only detail</Link></p>}
    {state.save.tag === "uncertain" && <>
      <p role="alert">{draft.baseline ? "The save outcome is unknown. Review the latest saved version before deciding to save reviewed changes." : "Saving may have succeeded, but we could not confirm it. Do not save again yet. Check your transaction history. A matching entry is not proof that this attempt created it."}</p>
      <Link href="/transactions">View history</Link>
      {state.save.submitted && <details><summary>Submitted draft values</summary><ReviewValues fields={state.save.submitted.fields} allocations={state.save.submitted.rows} /></details>}
      {draft.baseline ? <>
        <button type="button" disabled={disabled || detailCooling || state.detail.tag === "loading"} onClick={() => { void workspace.loadDetail(draft.baseline!.id); }}>Review latest saved version</button>
        {state.detail.tag === "failed" && <p role="alert">{state.detail.error}</p>}
        {state.save.reviewed && state.detail.tag === "ready" && state.detail.data.id === draft.baseline.id && <section aria-label="Latest saved version"><h2>Latest saved version</h2><p>{state.detail.data.status}</p><ReviewValues fields={state.detail.data} allocations={state.detail.data.allocations} /></section>}
        <button type="button" disabled={disabled || !state.save.reviewed || (state.detail.tag === "ready" && state.detail.data.status === "voided")} onClick={(event) => { setTrigger(event.currentTarget); setAction("patch"); }}>Save reviewed changes</button>
      </> : <button type="button" disabled={disabled} onClick={(event) => { setTrigger(event.currentTarget); setAction("resend"); }}>Save as another transaction</button>}
    </>}
    <button className="button button-primary save-transaction" type="submit" disabled={disabled || state.save.tag === "uncertain"}>{state.save.tag === "submitting" ? "Saving…" : "Save transaction"}</button>
    <button className="text-button discard-draft" type="button" onClick={(event) => {
      if (isDirty(draft) || state.save.tag === "uncertain" || state.save.tag === "submitting") { setTrigger(event.currentTarget); setAction("discard"); }
      else { workspace.discardDraft(); router.push("/transactions"); }
    }}>Discard draft</button>
    <p className="field-help draft-lifetime">Your draft stays only in memory in this tab. Reloading or signing out clears it.</p>
    <ConfirmDialog open={action !== null} intent={action ?? "discard"} returnFocus={trigger} onCancel={() => setAction(null)} onConfirm={async () => { if (action === "discard") { workspace.discardDraft(); router.push("/transactions"); } else await submit(true); setAction(null); }} />
  </form>;
}

function RetainedDraft({ transactionId }: { transactionId?: string }) {
  const workspace = useTransactionWorkspace();
  const [confirm, setConfirm] = useState(false);
  const [trigger, setTrigger] = useState<HTMLElement | null>(null);
  const draft = workspace.state.draft!;
  return <><p>A different draft is kept in memory. Resume or discard it before starting another transaction.</p>
    <Link href={draft.baseline ? `/transactions/${draft.baseline.id}/edit` : "/transactions/new"}>Resume draft</Link>
    <button type="button" onClick={(event) => { setTrigger(event.currentTarget); setConfirm(true); }}>Discard draft and continue</button>
    <ConfirmDialog open={confirm} intent="discard" returnFocus={trigger} onCancel={() => setConfirm(false)} onConfirm={async () => { workspace.discardDraft(); if (transactionId) await workspace.beginEdit(transactionId); else workspace.beginCreate(); setConfirm(false); }} />
  </>;
}
function ReviewValues({ fields, allocations }: { fields: DraftFields | Pick<TransactionDetail, keyof DraftFields>; allocations: { category_id: string; amount: string }[] }) {
  const { state } = useTransactionWorkspace();
  const method = state.refs.methods.tag === "ready" && state.refs.methods.data.find((row) => row.id === fields.payment_method_id);
  return <><dl>{(Object.keys(fields).filter((key) => key !== "allocations" && key !== "body" && Object.hasOwn(labels, key)) as (keyof DraftFields)[]).map((key) => <div key={key}><dt>{labels[key]}</dt><dd className={key === "notes" ? "transaction-notes" : undefined}>{key === "payment_method_id" ? fields[key] ? method ? paymentLabel(method) : "Payment method unavailable" : "No payment method recorded" : fields[key] || "Not recorded"}</dd></div>)}</dl>
    <p>Allocations (current Category labels)</p><ul>{allocations.map((row, index) => {
      const category = state.refs.categories.tag === "ready" && state.refs.categories.data.find((item) => item.id === row.category_id);
      return <li key={index}>{category ? category.name : "Category unavailable"} · {fields.currency} {row.amount}</li>;
    })}</ul>
  </>;
}
