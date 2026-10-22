"use client";
import { useId, type ReactNode } from "react";
import type { TransactionDetail } from "./contracts";
import type { LoadState } from "./draft";
import {
  eligibleCategory,
  eligibleMethod,
  paymentLabel,
  type Category,
  type PaymentMethod,
} from "./references";
import { useReadCooldown } from "./workspace";
import { Field, Select } from "../../components/ui/field";

export function CategorySelector({
  id,
  label,
  value,
  amount,
  direction,
  baseline,
  load,
  excluded = [],
  onChange,
  disabled = false,
  error = false,
}: {
  id: string;
  label: ReactNode;
  value: string;
  amount: string;
  direction: string;
  baseline: TransactionDetail["allocations"];
  load: LoadState<Category[]>;
  excluded?: string[];
  onChange: (id: string) => void;
  disabled?: boolean;
  error?: boolean;
}) {
  const rows = load.tag === "ready" ? load.data : [];
  const selected = rows.find((row) => row.id === value);
  const eligible = (row: Category) =>
    eligibleCategory(row, direction, row.is_active ? "1" : amount, baseline);
  const unavailable = !!value && (!selected || !eligible(selected));
  const options = rows.filter(
    (row) => (!excluded.includes(row.id) || row.id === value) && eligible(row),
  );
  return (
    <Field
      label={label}
      error={
        unavailable
          ? "Review this category. Its allocation text is preserved."
          : error
            ? "Review this allocation."
            : undefined
      }
    >
      <Select
        id={id}
        className={selected?.is_system ? "category-unclassified" : undefined}
        value={value}
        disabled={disabled || load.tag !== "ready"}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">Choose a category</option>
        {unavailable && (
          <option value={value} disabled>
            {selected ? `${selected.name} — Incompatible or unavailable` : "Category unavailable"}
          </option>
        )}
        {options.map((row) => (
          <option
            className={row.is_system ? "category-unclassified" : undefined}
            key={row.id}
            value={row.id}
          >
            {row.name}
            {row.is_active ? "" : " — Inactive — retained from this transaction"}
          </option>
        ))}
      </Select>
    </Field>
  );
}
export function PaymentMethodSelector({
  value,
  originalId,
  load,
  onChange,
  onRetry,
  disabled = false,
  error = false,
  hint,
}: {
  value: string;
  originalId: string | null;
  load: LoadState<PaymentMethod[]>;
  onChange: (id: string) => void;
  onRetry?: () => void;
  disabled?: boolean;
  error?: boolean;
  hint?: ReactNode;
}) {
  const id = useId();
  const cooling = useReadCooldown(load.tag === "failed" ? load.retryAt : 0);
  const rows =
    load.tag === "ready" ? load.data.filter((row) => eligibleMethod(row, originalId)) : [];
  const labels = rows.map(paymentLabel);
  return (
    <Field
      label="Payment method"
      error={error ? "Review the selected payment method." : undefined}
      hint={
        <>
          {hint && <span className="proposal-hint">{hint}</span>}
          {load.tag === "failed" ? (
            <>
              Payment methods could not be loaded.{" "}
              <button type="button" disabled={disabled || cooling} onClick={onRetry}>
                Retry payment methods
              </button>
            </>
          ) : load.tag === "loading" ? (
            "Loading payment methods…"
          ) : rows.length === 0 ? (
            "No saved payment methods. You can save without one."
          ) : undefined}
        </>
      }
    >
      <Select
        id={id}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">No payment method recorded</option>
        {value && !rows.some((row) => row.id === value) && (
          <option value={value} disabled>
            Payment method unavailable
          </option>
        )}
        {rows.map((row, index) => (
          <option key={row.id} value={row.id}>
            {labels[index]}
            {labels.filter((label) => label === labels[index]).length > 1
              ? ` — option ${index + 1}`
              : ""}
          </option>
        ))}
      </Select>
    </Field>
  );
}
