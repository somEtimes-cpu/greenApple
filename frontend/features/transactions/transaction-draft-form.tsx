"use client";
import { useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { useForm } from "react-hook-form";
import { AllocationEditor, describeBalance } from "./allocation-editor";
import { PaymentMethodSelector } from "./reference-selectors";
import { parseDraftMoney } from "./money";
import {
  validateDraft,
  type Draft,
  type DraftErrors,
  type DraftFields,
  type ReferenceState,
} from "./draft";
import { Field, Input, Select, Textarea } from "../../components/ui/field";
import { CurrencySelect } from "../../components/ui/currency-select";
import { MoneyInput } from "../../components/ui/money-input";
import { SegmentedControl } from "../../components/ui/segmented-control";
import { InlineNotice } from "../../components/ui/inline-notice";
const messages: Record<string, string> = {
  required: "Enter an amount.",
  money: "Enter an amount like 12.50 (up to four decimal places).",
  direction_kind: "This type doesn’t fit the direction. Choose another.",
  currency: "Use a three-letter currency code, like USD.",
  date: "Enter a valid date.",
  instant: "Enter a date and time with seconds and a UTC offset, like 2026-10-08T12:30:00-05:00.",
  text: "This text is too long or has characters we can’t save.",
  method: "Choose an available payment method or leave it blank.",
  rows: "Each split needs its own category and an amount above zero.",
  balance: "The split must add up to the total exactly.",
  category: "Some categories are unavailable or don’t fit this transaction.",
  categories_unavailable: "Reload categories before saving an amount.",
  row_limit: "Use at most 100 splits.",
  body_size: "Shorten the text before saving.",
  voided: "A voided transaction can’t be edited.",
};
export const labels: Record<keyof DraftErrors, string> = {
  amount: "Amount",
  currency: "Currency",
  direction: "Direction",
  transaction_kind: "Kind",
  occurred_on: "Date",
  occurred_at: "Exact time",
  merchant_display_name: "Merchant",
  source_name: "Source",
  payment_method_id: "Payment method",
  notes: "Notes",
  allocations: "Allocations",
  body: "Transaction",
};
const moreFields = [
  "transaction_kind",
  "payment_method_id",
  "currency",
  "notes",
  "source_name",
  "occurred_at",
];

export function TransactionDraftForm({
  draft,
  refs,
  errors: externalErrors,
  disabled,
  busy,
  label,
  hints,
  getDraft,
  onChange,
  onSubmit,
  onRetryCategories,
  onRetryMethods,
  children,
  footer,
  afterAllocations,
}: {
  draft: Draft;
  refs: ReferenceState;
  errors: DraftErrors;
  disabled: boolean;
  busy: boolean;
  label: string;
  hints?: Partial<Record<keyof DraftErrors, string[]>>;
  getDraft: () => Draft | null;
  onChange: (draft: Draft) => void;
  onSubmit: (draft: Draft) => void | Promise<void>;
  onRetryCategories: () => void;
  onRetryMethods: () => void;
  children?: ReactNode;
  footer?: ReactNode;
  afterAllocations?: ReactNode;
}) {
  const id = useId();
  const summary = useRef<HTMLDivElement>(null);
  const details = useRef<HTMLDetailsElement>(null);
  const [localErrors, setErrors] = useState<DraftErrors>({});
  const errors = Object.keys(externalErrors).length ? externalErrors : localErrors;
  const [announcement, setAnnouncement] = useState("");
  const { register, handleSubmit } = useForm<DraftFields>({
    values: draft.fields,
    shouldUnregister: false,
  });
  const initiallyExpanded = useRef(
    moreFields.some((key) => hints?.[key as keyof DraftErrors]?.length) ||
      !draft.fields.transaction_kind ||
      !draft.fields.currency,
  );
  useLayoutEffect(() => {
    if (details.current && initiallyExpanded.current) {
      details.current.open = true;
      initiallyExpanded.current = false;
    }
  }, []);
  useLayoutEffect(() => {
    if (!Object.keys(errors).length) return;
    if (details.current && moreFields.some((key) => Object.hasOwn(errors, key)))
      details.current.open = true;
    summary.current?.focus();
  }, [errors]);
  function change<K extends keyof DraftFields>(key: K, value: DraftFields[K]) {
    let rows = draft.rows;
    if (
      key === "amount" &&
      draft.mode === "single" &&
      rows.length === 1 &&
      refs.categories.tag === "ready"
    ) {
      const category = refs.categories.data.find((item) => item.id === rows[0].category_id);
      const amount = parseDraftMoney(value);
      if (
        category?.is_active &&
        (category.direction_scope === "both" ||
          category.direction_scope === draft.fields.direction) &&
        amount.tag === "valid" &&
        amount.units > BigInt("0")
      )
        rows = [{ ...rows[0], amount: amount.canonical }];
    }
    onChange({ ...draft, fields: { ...draft.fields, [key]: value }, rows });
  }
  const fieldId = (key: keyof DraftErrors) => `${id}-${key}`;
  function text(key: keyof DraftFields, label: string, type = "text", help?: string) {
    const Control = key === "amount" ? MoneyInput : key === "currency" ? CurrencySelect : Input;
    return (
      <Field
        label={label}
        required={["amount", "currency", "occurred_on"].includes(key)}
        hint={
          help || hints?.[key] ? (
            <>
              {help}
              {hints?.[key]?.map((text) => (
                <span className="proposal-hint" key={text}>
                  {text}
                </span>
              ))}
            </>
          ) : undefined
        }
        error={errors[key] && messages[errors[key]!]}
      >
        <Control
          {...register(key, { onChange: (event) => change(key, event.target.value) })}
          {...(key === "amount"
            ? { currency: draft.fields.currency, currencyPrefix: true, placeholder: "0.00" }
            : key === "currency"
              ? { placeholder: "Choose a currency" }
              : {})}
          id={fieldId(key)}
          aria-label={label}
          type={type}
          value={draft.fields[key]}
          disabled={disabled}
          onBlur={() => {
            if (key === "amount") {
              const amount = parseDraftMoney(draft.fields.amount);
              if (amount.tag === "valid") change(key, amount.canonical);
              setAnnouncement(describeBalance(draft));
            }
            if (key === "currency")
              change(
                key,
                draft.fields.currency.replace(/[a-z]/g, (letter) => letter.toUpperCase()),
              );
          }}
        />
      </Field>
    );
  }
  const fields = (
    <>
      {Object.keys(errors).length > 0 && (
        <div role="alert" aria-label="Review transaction" tabIndex={-1} ref={summary}>
          <p>Check the highlighted fields before saving.</p>
          <ul>
            {(Object.entries(errors) as [keyof DraftErrors, string][]).map(([key, code]) => (
              <li key={key}>
                <a
                  href={`#${fieldId(key)}`}
                  onClick={(event) => {
                    event.preventDefault();
                    if (details.current && moreFields.includes(key)) details.current.open = true;
                    const target = document.getElementById(fieldId(key));
                    const control = target?.matches("input,select,textarea")
                      ? target
                      : (target?.querySelector<HTMLElement>(
                          "input:not(:disabled),select:not(:disabled),textarea:not(:disabled)",
                        ) ?? target);
                    control?.focus();
                  }}
                >
                  {labels[key]}: {messages[code]}
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
      <SegmentedControl
        id={fieldId("direction")}
        aria-invalid={!!errors.direction}
        aria-describedby={
          errors.direction || hints?.direction ? `${fieldId("direction")}-help` : undefined
        }
        name="direction"
        value={draft.fields.direction}
        onChange={(value) => change("direction", value)}
        disabled={disabled}
      />
      {(errors.direction || hints?.direction) && (
        <p className="field-error" id={`${fieldId("direction")}-help`}>
          {errors.direction && messages[errors.direction]}
          {hints?.direction?.map((text) => (
            <span className="proposal-hint" key={text}>
              {text}
            </span>
          ))}
        </p>
      )}
      {text("amount", "Amount")}
      {text("occurred_on", "Date", "date")}
      {draft.dateUnavailable && (
        <InlineNotice tone="warn">
          We couldn’t fill in today’s date. Enter it yourself.
        </InlineNotice>
      )}
      {text("merchant_display_name", "Merchant")}
      <div id={fieldId("allocations")} tabIndex={-1}>
        <AllocationEditor
          draft={draft}
          categories={refs.categories}
          onChange={onChange}
          onRetry={onRetryCategories}
          announcement={announcement}
          onAnnounce={(next) => setAnnouncement(describeBalance(next))}
          disabled={disabled}
          hint={hints?.allocations?.join(" ")}
          error={!!errors.allocations}
        />
      </div>
      {afterAllocations}
      <details className="more-details" ref={details}>
        <summary>More</summary>
        <Field
          label="Kind"
          hint={hints?.transaction_kind?.join(" ")}
          error={errors.transaction_kind && messages[errors.transaction_kind]}
        >
          <Select
            {...register("transaction_kind")}
            id={fieldId("transaction_kind")}
            value={draft.fields.transaction_kind}
            disabled={disabled}
            onChange={(event) =>
              change("transaction_kind", event.target.value as DraftFields["transaction_kind"])
            }
          >
            {draft.fields.transaction_kind === "" && <option value="">Choose a type</option>}
            {["purchase", "income", "refund", "reimbursement", "transfer", "adjustment"].map(
              (kind) => (
                <option key={kind} value={kind}>
                  {kind[0].toUpperCase() + kind.slice(1)}
                </option>
              ),
            )}
          </Select>
        </Field>
        <div id={fieldId("payment_method_id")}>
          <PaymentMethodSelector
            value={draft.fields.payment_method_id}
            originalId={draft.baseline?.payment_method_id ?? null}
            load={refs.methods}
            onChange={(value) => change("payment_method_id", value)}
            onRetry={onRetryMethods}
            disabled={disabled}
            hint={hints?.payment_method_id?.join(" ")}
            error={!!errors.payment_method_id}
          />
        </div>
        {text("currency", "Currency")}
        <Field label="Notes" error={errors.notes && messages[errors.notes]}>
          <Textarea
            {...register("notes")}
            id={fieldId("notes")}
            placeholder="Add a note…"
            rows={3}
            value={draft.fields.notes}
            disabled={disabled}
            onChange={(event) => change("notes", event.target.value)}
          />
        </Field>
        {text("source_name", "Source")}
        {text(
          "occurred_at",
          "Exact time",
          "text",
          "Include a UTC offset, for example 2026-10-08T12:30:00-05:00.",
        )}
      </details>
      {errors.body && (
        <p className="field-error" id={fieldId("body")} tabIndex={-1}>
          {messages[errors.body]}
        </p>
      )}
      {hints?.body?.map((text) => (
        <p className="proposal-hint" key={text}>
          {text}
        </p>
      ))}
    </>
  );
  return (
    <form
      className="transaction-form"
      aria-label={label}
      noValidate
      aria-busy={busy}
      onSubmit={(event) => {
        // Capture after blur normalization, before React Hook Form's async callback.
        const reviewed = getDraft();
        void handleSubmit(async () => {
          if (disabled || !reviewed || reviewed.initialFields !== draft.initialFields) return;
          const found = validateDraft(reviewed, refs).errors;
          setErrors(found);
          setAnnouncement(describeBalance(reviewed));
          if (!Object.keys(found).length) await onSubmit(reviewed);
        })(event);
      }}
    >
      {footer ? (
        <div className="transaction-form-scroll">
          {fields}
          {children}
        </div>
      ) : (
        <>
          {fields}
          {children}
        </>
      )}
      {footer}
    </form>
  );
}
