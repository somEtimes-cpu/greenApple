"use client";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useForm } from "react-hook-form";
import { useTransactionWorkspace } from "./workspace";
import { AllocationEditor, describeBalance } from "./allocation-editor";
import { PaymentMethodSelector } from "./reference-selectors";
import { parseDraftMoney } from "./money";
import { isDirty, validateDraft, type Draft, type DraftErrors, type DraftFields } from "./draft";
import { ConfirmDialog } from "./confirm-dialog";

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
  if (state.readOnly) return <p>This ledger is read-only.</p>;
  if (!state.draft) return <p>{state.detail.tag === "failed" ? state.detail.error : state.save.tag === "succeeded" ? "Transaction saved." : "Preparing transaction…"}</p>;
  if ((state.draft.baseline?.id ?? undefined) !== transactionId) return <p>A different draft is kept in memory. Resume or discard it before starting another transaction.</p>;
  return <ManualForm draft={state.draft} />;
}
function ManualForm({ draft }: { draft: Draft }) {
  const workspace = useTransactionWorkspace();
  const { state, updateDraft } = workspace;
  const router = useRouter();
  const id = useId();
  const summary = useRef<HTMLDivElement>(null);
  const details = useRef<HTMLDetailsElement>(null);
  const focusErrors = useRef(false);
  const [errors, setErrors] = useState<DraftErrors>({});
  const [announcement, setAnnouncement] = useState("");
  const [replace, setReplace] = useState(false);
  const [trigger, setTrigger] = useState<HTMLElement | null>(null);
  const { register, handleSubmit } = useForm<DraftFields>({ values: draft.fields, shouldUnregister: false });
  const disabled = state.readOnly || state.save.tag === "submitting";
  useLayoutEffect(() => {
    if (!focusErrors.current) return;
    focusErrors.current = false;
    if (details.current && ["occurred_at", "notes", draft.fields.direction === "outflow" ? "source_name" : "merchant_display_name"].some((key) => Object.hasOwn(errors, key))) details.current.open = true;
    summary.current?.focus();
  }, [errors, draft.fields.direction]);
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
    return <div>
      <label htmlFor={fieldId(key)}>{label}</label>
      <input {...register(key, { onChange: (event) => change(key, event.target.value) })} id={fieldId(key)} type={type} inputMode={key === "amount" ? "decimal" : undefined} value={draft.fields[key]} disabled={disabled} aria-invalid={!!errors[key]} aria-describedby={`${fieldId(key)}-help`} onBlur={() => {
        if (key === "amount") { const amount = parseDraftMoney(draft.fields.amount); if (amount.tag === "valid") change(key, amount.canonical); setAnnouncement(describeBalance(draft)); }
        if (key === "currency") change(key, draft.fields.currency.replace(/[a-z]/g, (letter) => letter.toUpperCase()));
      }} />
      <p id={`${fieldId(key)}-help`}>{errors[key] ? messages[errors[key]!] : help}</p>
    </div>;
  }
  async function submit() {
    const found = validateDraft(draft, state.refs).errors;
    setAnnouncement(describeBalance(draft));
    focusErrors.current = Object.keys(found).length > 0;
    setErrors(found);
    if (focusErrors.current) return;
    const result = await workspace.saveDraft();
    if (result?.navigate) router.push(`/transactions/${result.detail.id}`);
  }
  return <form aria-label="Manual transaction" noValidate onSubmit={(event) => { void handleSubmit(submit)(event); }}>
    {Object.keys(errors).length > 0 && <div role="alert" aria-label="Review transaction" tabIndex={-1} ref={summary}>
      <p>Review the transaction before saving.</p>
      <ul>{(Object.entries(errors) as [keyof DraftErrors, string][]).map(([key, code]) => <li key={key}><a href={`#${fieldId(key)}`} onClick={() => { if (details.current && ["occurred_at", "notes", "source_name", "merchant_display_name"].includes(key)) details.current.open = true; }}>{labels[key]}: {messages[code]}</a></li>)}</ul>
    </div>}
    <p>Your draft stays only in memory in this tab. Reloading or signing out clears it.</p>
    <fieldset disabled={disabled} id={fieldId("direction")} aria-invalid={!!errors.direction} aria-describedby={`${fieldId("direction")}-help`}>
      <legend>Direction</legend>
      {(["outflow", "inflow"] as const).map((value) => <label key={value}><input {...register("direction")} type="radio" value={value} checked={draft.fields.direction === value} onChange={() => change("direction", value)} />{value === "outflow" ? "Money out" : "Money in"}</label>)}
      <p id={`${fieldId("direction")}-help`}>{errors.direction && messages[errors.direction]}</p>
    </fieldset>
    <label htmlFor={fieldId("transaction_kind")}>Transaction kind</label>
    <select {...register("transaction_kind")} id={fieldId("transaction_kind")} value={draft.fields.transaction_kind} disabled={disabled} aria-invalid={!!errors.transaction_kind} aria-describedby={`${fieldId("transaction_kind")}-help`} onChange={(event) => change("transaction_kind", event.target.value as DraftFields["transaction_kind"])}>
      {["purchase", "income", "refund", "reimbursement", "transfer"].map((kind) => <option key={kind} value={kind}>{kind[0].toUpperCase() + kind.slice(1)}</option>)}
    </select>
    <p id={`${fieldId("transaction_kind")}-help`}>{errors.transaction_kind ? messages[errors.transaction_kind] : "Refund and reimbursement are separate kinds. Transfers stay transfers."}</p>
    {text("amount", "Amount (required)")}
    {text("currency", "Currency (required)")}
    {text("occurred_on", "Business date (required)", "date", `Business date uses ledger timezone ${state.ledger?.timezone}. No exact time is inferred.`)}
    {draft.dateUnavailable && <p>Automatic ledger date is unavailable. Enter the business date explicitly.</p>}
    {draft.fields.direction === "outflow" ? text("merchant_display_name", "Merchant (optional)") : text("source_name", "Source (optional)")}
    <div id={fieldId("payment_method_id")}><PaymentMethodSelector value={draft.fields.payment_method_id} originalId={draft.baseline?.payment_method_id ?? null} load={state.refs.methods} onChange={(value) => change("payment_method_id", value)} onRetry={workspace.refreshMethods} disabled={disabled} error={!!errors.payment_method_id} /></div>
    <div id={fieldId("allocations")} tabIndex={-1}><AllocationEditor draft={draft} categories={state.refs.categories} onChange={updateDraft} onRetry={workspace.refreshCategories} announcement={announcement} onAnnounce={(next) => setAnnouncement(describeBalance(next))} disabled={disabled} error={!!errors.allocations} /></div>
    <button type="button" disabled={disabled} onClick={workspace.refreshCategories}>Refresh Categories</button>
    <details ref={details}>
      <summary>More details</summary>
      {draft.fields.direction === "outflow" ? text("source_name", "Source (optional)") : text("merchant_display_name", "Merchant (optional)")}
      {text("occurred_at", "Exact time (optional, with UTC offset)", "text", "For example 2026-10-08T12:30:00-05:00. Blank means no exact time recorded.")}
      <label htmlFor={fieldId("notes")}>Notes (optional)</label>
      <textarea {...register("notes")} id={fieldId("notes")} value={draft.fields.notes} disabled={disabled} aria-invalid={!!errors.notes} aria-describedby={`${fieldId("notes")}-help`} onChange={(event) => change("notes", event.target.value)} />
      <p id={`${fieldId("notes")}-help`}>{errors.notes ? messages[errors.notes] : "Do not enter full card or account credentials, passwords, or secrets."}</p>
    </details>
    <p id={fieldId("body")}>Editing replaces the fields you change; concurrent edits may be overwritten.</p>
    {draft.baseline && <button type="button" disabled={disabled} onClick={(event) => {
      if (isDirty(draft) || state.save.tag === "uncertain") { setTrigger(event.currentTarget); setReplace(true); }
      else void workspace.beginEdit(draft.baseline!.id, true);
    }}>Load latest saved version</button>}
    <ConfirmDialog open={replace} intent="discard" returnFocus={trigger} onCancel={() => setReplace(false)} onConfirm={async () => { await workspace.beginEdit(draft.baseline!.id, true); setReplace(false); }} />
    {state.save.error && <p role="alert">{state.save.error}</p>}
    {state.save.tag === "uncertain" && <p role="alert">The save outcome is unknown. Review history before deciding whether to send again.</p>}
    <button type="submit" disabled={disabled || state.save.tag === "uncertain"}>{state.save.tag === "submitting" ? "Saving…" : "Save transaction"}</button>
  </form>;
}
