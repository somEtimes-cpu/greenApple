"use client";

import { forwardRef, useState, type ComponentPropsWithoutRef } from "react";
import { Input } from "./field";

export const MoneyInput = forwardRef<
  HTMLInputElement,
  Omit<ComponentPropsWithoutRef<"input">, "type" | "inputMode"> & {
    currency?: string;
    currencyPrefix?: boolean;
  }
>(function MoneyInput(
  { className = "", currency, currencyPrefix, value, onChange, onBlur, ...props },
  ref,
) {
  const [editing, setEditing] = useState(false);
  const formatter =
    currency && /^[A-Z]{3}$/.test(currency)
      ? new Intl.NumberFormat("en-US", { style: "currency", currency })
      : null;
  const match = typeof value === "string" && /^(\d+)(?:\.(\d+))?$/.exec(value);
  const fraction = match
    ? (match[2] ?? "")
        .replace(/0+$/, "")
        .padEnd(formatter?.resolvedOptions().minimumFractionDigits ?? 0, "0")
    : "";
  const display =
    !editing && formatter && match ? match[1] + (fraction ? `.${fraction}` : "") : value;
  const input = (
    <Input
      {...props}
      ref={ref}
      value={display}
      type="text"
      inputMode="decimal"
      className={`ui-money-input ${className}`}
      onChange={(event) => {
        setEditing(true);
        onChange?.(event);
      }}
      onBlur={(event) => {
        setEditing(false);
        onBlur?.(event);
      }}
    />
  );
  return currencyPrefix ? (
    <span className="money-input-control">
      <span className="money-input-prefix" aria-hidden="true">
        {formatter?.formatToParts(BigInt(0)).find((part) => part.type === "currency")?.value}
      </span>
      {input}
    </span>
  ) : (
    input
  );
});
