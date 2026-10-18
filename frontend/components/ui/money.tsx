import type { ComponentPropsWithoutRef } from "react";
import { formatMoney } from "./format-money";

export { formatMoney } from "./format-money";

type MoneyProps = Omit<ComponentPropsWithoutRef<"span">, "children"> & {
  amount: string;
  currency: string;
  locale?: string;
  direction?: "inflow" | "outflow" | "neutral";
  signed?: boolean;
};

export function Money({ amount, currency, locale, direction = "neutral", signed = false, className = "", ...props }: MoneyProps) {
  const sign = (direction === "inflow" || signed) && !amount.startsWith("-") ? "+" : "";
  return <span {...props} className={`money money-${direction} ${className}`}>{sign}{formatMoney(amount, currency, locale)}</span>;
}
