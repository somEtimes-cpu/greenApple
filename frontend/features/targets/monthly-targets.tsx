"use client";

import { formatMoney, Money } from "../../components/ui/money";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { useReadCooldown } from "../transactions/workspace";
import { TargetAmountInputSchema, TargetNotesSchema } from "./contracts";
import { targetNeedsReview, type TargetState } from "./controller";
import { TargetConfirmation } from "./confirmation";
import { useMonthlyTarget } from "./provider";

export function MonthlyTargetsView(): ReactNode {
  const target = useMonthlyTarget();
  const { state } = target;
  const cooling = useReadCooldown(state.retryAt);
  const summary = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [errors, setErrors] = useState<Partial<Record<"amount" | "notes", string>>>({});
  const [confirmation, setConfirmation] = useState<{
    intent: "clear" | "discard_selection" | "resume_reviewed";
    draft: TargetState["draft"]; applied: TargetState["applied"]; trigger: HTMLElement; fallback: HTMLElement | null;
  } | null>(null);
  useEffect(() => { if (Object.keys(errors).length) summary.current?.focus(); }, [errors]);
  const sameDraft = confirmation?.draft === state.draft && confirmation?.applied === state.applied;
  if (state.tag !== "ready") return <p role="status">Select an available ledger to see its reference targets.</p>;
  const submitting = state.mutation.tag === "submitting";
  const needsReview = targetNeedsReview(state);
  const frozen = submitting || state.mutation.tag === "uncertain";
  const resource = state.resource;
  const saved = resource.tag === "ready" ? resource.data.target : null;
  const confirm = (intent: NonNullable<typeof confirmation>["intent"], trigger: HTMLElement) => {
    setConfirmation({ intent, draft: state.draft, applied: state.applied, trigger, fallback: heading.current });
  };
  return <section className="monthly-targets" aria-label="Monthly reference targets">
    <div className="page-title"><h1 ref={heading} tabIndex={-1}>Monthly reference targets</h1><p className="report-introduction">An optional reference for one month and currency. It does not change your transactions.</p></div>
    <form className="report-controls" aria-label="Target selection" autoComplete="off" noValidate onSubmit={async (event) => {
      event.preventDefault();
      const trigger = event.currentTarget.querySelector<HTMLButtonElement>('button[type="submit"]')!;
      const result = await target.applySelection();
      if (result === "confirm_discard") confirm("discard_selection", trigger);
      if (result === "invalid") document.getElementById(target.getSnapshot().selectionErrors.month ? "target-month" : "target-currency")?.focus();
      if (result === "applied") setErrors({});
    }}>
      {(["month", "currency"] as const).map((field) => <div className="form-field" key={field}>
        <label htmlFor={`target-${field}`}>{field === "month" ? "Month" : "Currency"}</label>
        <input id={`target-${field}`} type={field === "month" ? "month" : "text"} min={field === "month" ? "0001-01" : undefined} max={field === "month" ? "9999-12" : undefined}
          value={state.selectionDraft[field]} disabled={submitting} aria-invalid={!!state.selectionErrors[field]} aria-describedby={`target-${field}-help`}
          onChange={(event) => target.updateSelectionDraft(field, event.target.value)} />
        <p id={`target-${field}-help`} className="field-help">{state.selectionErrors[field] ?? (field === "month" ? "Use YYYY-MM. Apply to load the selected pair." : "Use an uppercase three-letter currency code.")}</p>
      </div>)}
      <div className="report-actions"><button type="submit" className="button-primary" disabled={submitting || cooling}>Apply selection</button></div>
    </form>
    <p className="report-status" role="status" aria-atomic="true">{state.applied ? `Selected: ${state.applied.month} · ${state.applied.currency}. ` : "No applied selection. "}
      {submitting ? "Saving reference…" : resource.tag === "loading" ? "Loading reference…" : resource.tag === "ready" ? saved ? `Reference target: ${formatMoney(saved.target_amount, saved.currency)}` : "No reference set" : resource.tag === "failed" ? "Saved reference is unknown." : "Apply a selection or resume your target draft."}</p>
    {state.readOnly && <p className="draft-notice">Read-only membership. You can view reference targets; an editor or owner can change them.</p>}
    <p className="field-help">Your target draft stays only in memory. Reloading, signing out or changing account, ledger or role clears it. A close warning cannot guarantee preservation.</p>
    {resource.tag === "loading" && <p className="empty-state" aria-busy="true">Loading reference…</p>}
    {resource.tag === "failed" && <div role="alert"><p>{resource.error}</p><p>The saved value is unknown; this does not mean no reference is set.</p>
      <button type="button" disabled={cooling} onClick={() => { void (needsReview ? target.checkSaved() : target.refresh()); }}>Retry reading reference</button></div>}
    {resource.tag === "ready" && <section className="report-currency" aria-label="Saved reference">
      <h2>{needsReview ? "Latest saved reference" : "Saved reference"}</h2>
      {saved ? <><p className="target-value money"><Money amount={saved.target_amount} currency={saved.currency} /></p>{saved.notes && <p className="transaction-notes">{saved.notes}</p>}</> : <p>No reference set</p>}
      <button type="button" disabled={submitting || cooling} onClick={() => { void (needsReview ? target.checkSaved() : target.refresh()); }}>Refresh reference</button>
    </section>}
    {state.mutation.error && <p role="alert">{state.mutation.error}</p>}
    {needsReview && <section className="report-currency" aria-label="Review uncertain reference">
      <h2>Review before another action</h2><p>The earlier request may have succeeded. Another tab may have changed this reference; a matching value or absence does not prove what happened.</p>
      {state.submitted && <dl><dt>Submitted amount</dt><dd>{state.submitted.amount || "Not entered"}</dd><dt>Submitted note</dt><dd className="transaction-notes">{state.submitted.notes || "No note"}</dd></dl>}
      <div className="target-actions"><button type="button" disabled={cooling || resource.tag === "loading"} onClick={() => { void target.checkSaved(); }}>Check saved reference</button>
        <button type="button" disabled={!state.readbackReady || state.readOnly} onClick={(event) => confirm("resume_reviewed", event.currentTarget)}>Review and resume target draft</button></div>
    </section>}
    {resource.tag === "idle" && state.dirty && !needsReview && <button type="button" disabled={cooling} onClick={() => { void target.refresh(); }}>Resume target draft</button>}
    {!state.readOnly && state.draft && (resource.tag === "ready" || needsReview) && <form className="target-editor report-currency" aria-label="Reference editor" autoComplete="off" noValidate aria-busy={submitting} onSubmit={async (event) => {
      event.preventDefault();
      const draft = target.getSnapshot().draft;
      if (!draft || frozen || needsReview) return;
      const next: typeof errors = {};
      if (!TargetAmountInputSchema.safeParse(draft.amount).success) next.amount = "Enter a non-negative amount with up to 15 whole digits and four decimal places. Do not use signs, grouping or exponents.";
      if (!TargetNotesSchema.safeParse(draft.notes).success) next.notes = "Use at most 500 characters after trimming, without control characters.";
      setErrors(next);
      if (!Object.keys(next).length) await target.save();
    }}>
      <h2>{state.draft.baseline ? "Edit reference" : "Set a reference"}</h2>
      {Object.keys(errors).length > 0 && <div role="alert" aria-label="Review reference" tabIndex={-1} ref={summary}><p>Review the reference before saving.</p>
        <ul>{Object.entries(errors).map(([field, message]) => <li key={field}><a href={`#target-${field}`} onClick={(event) => { event.preventDefault(); document.getElementById(`target-${field}`)?.focus(); }}>{message}</a></li>)}</ul></div>}
      <div className="form-field"><label htmlFor="target-amount">Reference amount</label><input id="target-amount" type="text" inputMode="decimal" value={state.draft.amount} disabled={state.readOnly || frozen} aria-invalid={!!errors.amount} aria-describedby="target-amount-help" onChange={(event) => { setErrors({}); target.updateDraft("amount", event.target.value); }} />
        <p id="target-amount-help" className="field-help">{errors.amount ?? "Zero is a real reference. Amounts are saved with four decimal places; they are never rounded."}</p></div>
      <div className="form-field"><label htmlFor="target-notes">Note (optional)</label><textarea id="target-notes" value={state.draft.notes} disabled={state.readOnly || frozen} aria-invalid={!!errors.notes} aria-describedby="target-notes-help" onChange={(event) => { setErrors({}); target.updateDraft("notes", event.target.value); }} />
        <p id="target-notes-help" className="field-help">{errors.notes ?? "Up to 500 characters. Avoid sensitive identifiers."}</p></div>
      <div className="target-actions"><button type="submit" className="button-primary" disabled={frozen || needsReview || cooling || resource.tag !== "ready"}>{state.draft.baseline ? "Save changes" : "Set reference"}</button>
        {state.draft.baseline && !needsReview && <button type="button" disabled={frozen || cooling || resource.tag !== "ready"} onClick={(event) => confirm("clear", event.currentTarget)}>Clear reference</button>}</div>
    </form>}
    {(state.dirty || needsReview) && <button type="button" disabled={submitting} onClick={() => { setErrors({}); target.discardDraft(); }}>Discard target draft</button>}
    {confirmation !== null && sameDraft && <TargetConfirmation open intent={confirmation.intent} returnFocus={confirmation.trigger} fallbackFocus={confirmation.fallback} onCancel={() => setConfirmation(null)} onConfirm={async () => {
      const snapshot = target.getSnapshot();
      if (!confirmation || snapshot.draft !== confirmation.draft || snapshot.applied !== confirmation.applied) { setConfirmation(null); return; }
      if (confirmation.intent === "clear") await target.clear();
      else if (confirmation.intent === "discard_selection") { await target.applySelection(true); setErrors({}); }
      else target.resumeReviewedDraft();
      setConfirmation(null);
    }} />}
  </section>;
}
