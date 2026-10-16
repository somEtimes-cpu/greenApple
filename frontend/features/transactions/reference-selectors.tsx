"use client";
import { useId } from "react";
import type { TransactionDetail } from "./contracts";
import type { LoadState } from "./draft";
import { eligibleCategory, eligibleMethod, paymentLabel, type Category, type PaymentMethod } from "./references";
import { useReadCooldown } from "./workspace";

export function CategorySelector({ id, label, value, amount, direction, baseline, load, excluded = [], onChange, disabled = false, error = false }: {
  id: string; label: string; value: string; amount: string; direction: string; baseline: TransactionDetail["allocations"];
  load: LoadState<Category[]>; excluded?: string[]; onChange: (id: string) => void; disabled?: boolean; error?: boolean;
}) {
  const rows = load.tag === "ready" ? load.data : [];
  const selected = rows.find((row) => row.id === value);
  const eligible = (row: Category) => eligibleCategory(row, direction, row.is_active ? "1" : amount, baseline);
  const unavailable = !!value && (!selected || !eligible(selected));
  const options = rows.filter((row) => (!excluded.includes(row.id) || row.id === value) && eligible(row));
  return <div className="form-field">
    <label htmlFor={id}>{label}</label>
    <select id={id} value={value} disabled={disabled || load.tag !== "ready"} aria-invalid={error || unavailable} aria-describedby={`${id}-help`} onChange={(event) => onChange(event.target.value)}>
      <option value="">Choose a Category</option>
      {unavailable && <option value={value} disabled>{selected ? `${selected.name} — Incompatible or unavailable` : "Category unavailable"}</option>}
      {options.map((row) => <option key={row.id} value={row.id}>{row.name}{row.is_active ? "" : " — Inactive — retained from this transaction"}</option>)}
    </select>
    <p className={unavailable || error ? "field-help" : "sr-only"} id={`${id}-help`}>{unavailable ? "Review this Category. Its allocation text is preserved." : error ? "Review this allocation." : "Choose an eligible Category for this direction."}</p>
  </div>;
}
export function PaymentMethodSelector({ value, originalId, load, onChange, onRetry, disabled = false, error = false }: {
  value: string; originalId: string | null; load: LoadState<PaymentMethod[]>;
  onChange: (id: string) => void; onRetry?: () => void; disabled?: boolean; error?: boolean;
}) {
  const id = useId();
  const cooling = useReadCooldown(load.tag === "failed" ? load.retryAt : 0);
  const rows = load.tag === "ready" ? load.data.filter((row) => eligibleMethod(row, originalId)) : [];
  const labels = rows.map(paymentLabel);
  return <div className="form-field">
    <label htmlFor={id}>Payment method (optional)</label>
    <select id={id} value={value} disabled={disabled} aria-invalid={error} aria-describedby={`${id}-help`} onChange={(event) => onChange(event.target.value)}>
      <option value="">No payment method recorded</option>
      {value && !rows.some((row) => row.id === value) && <option value={value} disabled>Payment method unavailable</option>}
      {rows.map((row, index) => <option key={row.id} value={row.id}>{labels[index]}{labels.filter((label) => label === labels[index]).length > 1 ? ` — option ${index + 1}` : ""}</option>)}
    </select>
    <p className={error || load.tag !== "ready" || rows.length === 0 ? "field-help" : "sr-only"} id={`${id}-help`}>{error ? "Review the selected payment method." : load.tag === "failed" ? "Payment methods could not be loaded." : load.tag === "loading" ? "Loading payment methods…" : rows.length === 0 ? "No saved payment methods. You can save without one." : "Record an existing method or leave this blank."}</p>
    {load.tag === "failed" && <button type="button" disabled={disabled || cooling} onClick={onRetry}>Retry payment methods</button>}
  </div>;
}
