"use client";

import { Card } from "../../components/ui/card";
import { Button } from "../../components/ui/button";
import { CurrencySelect } from "../../components/ui/currency-select";
import { MoneyInput } from "../../components/ui/money-input";
import { Icon } from "../../components/icon";
import { formatMoney } from "../../components/ui/money";

import { RollingMoney } from "../../components/ui/rolling-money";
import { withViewTransition } from "../../lib/navigation-transition";

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { useReadCooldown, useWorkspaceScope } from "../transactions/workspace";
import { TargetAmountInputSchema, TargetNotesSchema } from "./contracts";
import { targetNeedsReview, type TargetState } from "./controller";
import { TargetConfirmation } from "./confirmation";
import { useMonthlyTarget } from "./provider";

export function MonthlyTargetsView(): ReactNode {
  const target = useMonthlyTarget();
  const scope = useWorkspaceScope();
  const reflow = useRef<ViewTransition | undefined>(undefined);
  useLayoutEffect(() => {
    const cancel = () => reflow.current?.skipTransition();
    const unsubscribe = scope.subscribe(cancel);
    const preference = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    const changed = () => {
      if (preference?.matches) cancel();
    };
    preference?.addEventListener?.("change", changed);
    return () => {
      cancel();
      unsubscribe();
      preference?.removeEventListener?.("change", changed);
    };
  }, [scope]);
  const { state } = target;
  const cooling = useReadCooldown(state.retryAt);
  const summary = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [editing, setEditing] = useState(false);
  const [errors, setErrors] = useState<Partial<Record<"amount" | "notes", string>>>({});
  const [confirmation, setConfirmation] = useState<{
    intent: "clear" | "discard_selection" | "resume_reviewed";
    draft: TargetState["draft"];
    applied: TargetState["applied"];
    trigger: HTMLElement;
    fallback: HTMLElement | null;
  } | null>(null);
  useEffect(() => {
    if (Object.keys(errors).length) summary.current?.focus();
  }, [errors]);
  const sameDraft = confirmation?.draft === state.draft && confirmation?.applied === state.applied;
  if (state.tag !== "ready") return <p role="status">Choose a ledger to see its targets.</p>;
  const submitting = state.mutation.tag === "submitting";
  const needsReview = targetNeedsReview(state);
  const frozen = submitting || state.mutation.tag === "uncertain";
  const resource = state.resource;
  const saved = resource.tag === "ready" ? resource.data.target : null;
  const confirm = (intent: NonNullable<typeof confirmation>["intent"], trigger: HTMLElement) => {
    setConfirmation({
      intent,
      draft: state.draft,
      applied: state.applied,
      trigger,
      fallback: heading.current,
    });
  };
  const showEditor = editing || state.dirty || needsReview;
  const monthName = state.applied
    ? new Intl.DateTimeFormat("en-US", { month: "long", timeZone: "UTC" }).format(
        new Date(`${state.applied.month}-01T12:00:00Z`),
      )
    : "this month";
  function selectionControl(field: "month" | "currency") {
    return {
      id: `target-${field}`,
      value: state.selectionDraft[field],
      disabled: submitting,
      "aria-invalid": !!state.selectionErrors[field],
      "aria-describedby": state.selectionErrors[field] ? `target-${field}-help` : undefined,
      onChange: (event: { currentTarget: HTMLInputElement | HTMLSelectElement }) => {
        const trigger = event.currentTarget;
        target.updateSelectionDraft(field, trigger.value);
        void applySelection(trigger);
      },
    };
  }
  async function applySelection(trigger: HTMLElement) {
    const result = await target.applySelection();
    if (result === "confirm_discard") confirm("discard_selection", trigger);
    if (result === "invalid")
      document
        .getElementById(
          target.getSnapshot().selectionErrors.month ? "target-month" : "target-currency",
        )
        ?.focus();
    if (result === "applied") {
      setErrors({});
      setEditing(false);
    }
  }
  return (
    <section className="monthly-targets" aria-label="Monthly targets">
      <div className="page-title">
        <h1 ref={heading} tabIndex={-1}>
          Monthly targets
        </h1>
        <p className="field-help">
          A number to keep in mind for each month. It isn’t compared against your spending.
        </p>
      </div>
      <Card className="target-card">
        <form
          className="report-controls target-group"
          aria-label="Target selection"
          autoComplete="off"
          noValidate
          onSubmit={async (event) => {
            event.preventDefault();
            await applySelection(event.currentTarget.querySelector<HTMLInputElement>("input")!);
          }}
        >
          {(["month", "currency"] as const).map((field) => (
            <div className="form-field" key={field}>
              <label htmlFor={`target-${field}`}>{field === "month" ? "Month" : "Currency"}</label>
              {field === "month" ? (
                <input
                  {...selectionControl(field)}
                  type="month"
                  min="0001-01"
                  max="9999-12"
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      void applySelection(event.currentTarget);
                    }
                  }}
                />
              ) : (
                <CurrencySelect {...selectionControl(field)} />
              )}
              {state.selectionErrors[field] && (
                <p id={`target-${field}-help`} className="field-help">
                  {state.selectionErrors[field]}
                </p>
              )}
            </div>
          ))}
          <Button
            variant="quiet"
            className="icon-button"
            aria-label="Refresh"
            title="Refresh"
            disabled={submitting || cooling || !state.applied}
            onClick={() => {
              void (needsReview ? target.checkSaved() : target.refresh());
            }}
          >
            <Icon name="refresh" />
          </Button>
        </form>
        <p className="report-status sr-only" role="status" aria-atomic="true">
          {state.applied
            ? `Selected: ${state.applied.month}, ${state.applied.currency}. `
            : "Nothing selected. "}
          {submitting
            ? "Saving target…"
            : resource.tag === "loading"
              ? "Loading target…"
              : resource.tag === "ready"
                ? saved
                  ? `Target: ${formatMoney(saved.target_amount, saved.currency)}`
                  : "No target set"
                : resource.tag === "failed"
                  ? "Couldn’t load the saved target."
                  : "Pick a month and currency, or finish your unsaved target."}
        </p>
        {state.readOnly && (
          <p className="draft-notice">
            Read-only membership. You can view reference targets; an editor or owner can change
            them.
          </p>
        )}
        {resource.tag === "loading" && (
          <p className="empty-state" aria-busy="true">
            Loading target…
          </p>
        )}
        {resource.tag === "failed" && (
          <div role="alert">
            <p>{resource.error}</p>
            <p>Couldn’t load the saved target. That doesn’t mean there isn’t one.</p>
            <button
              type="button"
              disabled={cooling}
              onClick={() => {
                void (needsReview ? target.checkSaved() : target.refresh());
              }}
            >
              Retry
            </button>
          </div>
        )}
        {resource.tag === "ready" && (!showEditor || needsReview) && (
          <section
            className={`target-saved target-group${!saved && !needsReview ? " target-unset" : ""}`}
            aria-label="Saved target"
          >
            {needsReview && <h2>Latest saved target</h2>}
            {saved ? (
              <>
                <div className="target-value">
                  <span className="money">
                    <RollingMoney
                      memoryKey={`target:${saved.month}:${saved.currency}`}
                      amount={saved.target_amount}
                      currency={saved.currency}
                    />
                  </span>
                </div>
                {saved.notes && <p className="transaction-notes">{saved.notes}</p>}
              </>
            ) : (
              <p className="target-empty">No target for {monthName}</p>
            )}
            {!state.readOnly && !needsReview && (
              <Button
                variant={saved ? "secondary" : "quiet"}
                onClick={() => {
                  setEditing(true);
                  requestAnimationFrame(() => document.getElementById("target-amount")?.focus());
                }}
              >
                {saved ? "Edit target" : "Set target"}
              </Button>
            )}
          </section>
        )}
        {state.mutation.error && <p role="alert">{state.mutation.error}</p>}
        {needsReview && (
          <section className="target-review" aria-label="Check the saved target">
            <h2>Check before doing anything else</h2>
            <p>
              The earlier request may have succeeded. Another tab may have changed this reference; a
              matching value or absence does not prove what happened.
            </p>
            {state.submitted && (
              <dl>
                <dt>Submitted amount</dt>
                <dd>{state.submitted.amount || "Not entered"}</dd>
                <dt>Submitted note</dt>
                <dd className="transaction-notes">{state.submitted.notes || "No note"}</dd>
              </dl>
            )}
            <div className="target-actions">
              <button
                type="button"
                disabled={cooling || resource.tag === "loading"}
                onClick={() => {
                  void target.checkSaved();
                }}
              >
                Check saved target
              </button>
              <button
                type="button"
                disabled={!state.readbackReady || state.readOnly}
                onClick={(event) => confirm("resume_reviewed", event.currentTarget)}
              >
                Check and resume your draft
              </button>
            </div>
          </section>
        )}
        {resource.tag === "idle" && state.dirty && !needsReview && (
          <button
            type="button"
            disabled={cooling}
            onClick={() => {
              void target.refresh();
            }}
          >
            Resume draft
          </button>
        )}
        {!state.readOnly && state.draft && (resource.tag === "ready" || needsReview) && (
          <form
            className="target-editor target-group target-reveal"
            data-open={showEditor}
            aria-hidden={!showEditor}
            inert={!showEditor}
            aria-label="Target editor"
            autoComplete="off"
            noValidate
            aria-busy={submitting}
            onSubmit={async (event) => {
              event.preventDefault();
              const draft = target.getSnapshot().draft;
              if (!draft || frozen || needsReview) return;
              const next: typeof errors = {};
              if (!TargetAmountInputSchema.safeParse(draft.amount).success)
                next.amount = "Enter an amount like 3600 or 3600.50, without commas or signs.";
              if (!TargetNotesSchema.safeParse(draft.notes).success)
                next.notes = "Keep the note under 500 characters.";
              setErrors(next);
              if (!Object.keys(next).length) {
                await target.save();
                if (target.getSnapshot().mutation.tag === "idle" && !target.getSnapshot().dirty) {
                  setEditing(false);
                  heading.current?.focus();
                }
              }
            }}
          >
            <div className="target-reveal-inner">
              <div className="target-editor-fields">
                {Object.keys(errors).length > 0 && (
                  <div role="alert" aria-label="Check target" tabIndex={-1} ref={summary}>
                    <p>Check the target before saving.</p>
                    <ul>
                      {Object.entries(errors).map(([field, message]) => (
                        <li key={field}>
                          <a
                            href={`#target-${field}`}
                            onClick={(event) => {
                              event.preventDefault();
                              document.getElementById(`target-${field}`)?.focus();
                            }}
                          >
                            {message}
                          </a>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                <div className="form-field">
                  <label htmlFor="target-amount">Amount</label>
                  <MoneyInput
                    currency={state.applied?.currency}
                    currencyPrefix
                    placeholder="0.00"
                    id="target-amount"
                    value={state.draft.amount}
                    disabled={state.readOnly || frozen}
                    aria-invalid={!!errors.amount}
                    aria-describedby={errors.amount ? "target-amount-help" : undefined}
                    onChange={(event) => {
                      setErrors({});
                      target.updateDraft("amount", event.target.value);
                    }}
                  />
                  {errors.amount && (
                    <p id="target-amount-help" className="field-help">
                      {errors.amount}
                    </p>
                  )}
                </div>
                <div className="form-field">
                  <label htmlFor="target-notes">Notes</label>
                  <textarea
                    id="target-notes"
                    value={state.draft.notes}
                    disabled={state.readOnly || frozen}
                    aria-invalid={!!errors.notes}
                    aria-describedby={errors.notes ? "target-notes-help" : undefined}
                    onChange={(event) => {
                      setErrors({});
                      target.updateDraft("notes", event.target.value);
                    }}
                  />
                  {errors.notes && (
                    <p id="target-notes-help" className="field-help">
                      {errors.notes}
                    </p>
                  )}
                </div>
                <div className="target-actions">
                  <button
                    type="submit"
                    className="ui-button ui-button-primary"
                    disabled={frozen || needsReview || cooling || resource.tag !== "ready"}
                  >
                    {state.draft.baseline ? "Save" : "Set target"}
                  </button>
                  {state.draft.baseline && !needsReview && (
                    <button
                      type="button"
                      disabled={frozen || cooling || resource.tag !== "ready"}
                      onClick={(event) => confirm("clear", event.currentTarget)}
                    >
                      Clear target
                    </button>
                  )}
                </div>
              </div>
            </div>
          </form>
        )}
        {(showEditor || state.dirty || needsReview) && (
          <button
            type="button"
            disabled={submitting}
            onClick={() => {
              setErrors({});
              setEditing(false);
              target.discardDraft();
            }}
          >
            Discard target draft
          </button>
        )}
      </Card>
      {confirmation !== null && sameDraft && (
        <TargetConfirmation
          open
          intent={confirmation.intent}
          returnFocus={confirmation.trigger}
          fallbackFocus={confirmation.fallback}
          onCancel={() => setConfirmation(null)}
          onConfirm={async () => {
            const snapshot = target.getSnapshot();
            if (
              !confirmation ||
              snapshot.draft !== confirmation.draft ||
              snapshot.applied !== confirmation.applied
            ) {
              setConfirmation(null);
              return;
            }
            if (confirmation.intent === "clear") {
              await target.clear();
              if (!targetNeedsReview(target.getSnapshot())) {
                reflow.current?.skipTransition();
                reflow.current = withViewTransition(() => {
                  setEditing(false);
                  setConfirmation(null);
                });
                return;
              }
            } else if (confirmation.intent === "discard_selection") {
              await target.applySelection(true);
              setErrors({});
              setEditing(false);
            } else target.resumeReviewedDraft();
            setConfirmation(null);
          }}
        />
      )}
    </section>
  );
}
