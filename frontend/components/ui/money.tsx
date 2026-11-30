import type { ComponentPropsWithoutRef } from "react";
import { formatMoney, minorUnitsStart } from "./format-money";

export { formatMoney } from "./format-money";

type MoneyProps = Omit<ComponentPropsWithoutRef<"span">, "children"> & {
  amount: string;
  currency: string;
  locale?: string;
  direction?: "inflow" | "outflow" | "neutral";
  signed?: boolean;
};

export function Money({
  amount,
  currency,
  locale,
  direction = "neutral",
  signed = false,
  className = "",
  ...props
}: MoneyProps) {
  return (
    <span {...props} className={`money money-${direction} ${className}`}>
      {formatMoney(amount, currency, locale, direction === "inflow" || signed)}
    </span>
  );
}

/** The main figure: the amount with its cents set at half size in muted ink. */
export function FigureMoney({
  amount,
  currency,
  direction = "neutral",
  className = "",
  ...props
}: Omit<MoneyProps, "locale" | "signed">) {
  const text = formatMoney(amount, currency, undefined, direction === "inflow");
  const split = minorUnitsStart(text);
  return (
    <span {...props} className={`money money-${direction} figure-money ${className}`}>
      {text.slice(0, split)}
      {split < text.length && <span className="figure-money-minor">{text.slice(split)}</span>}
    </span>
  );
}
