"use client";

import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { moneyRollTiming } from "../../lib/motion";
import { ListRow } from "./list-row";
import { RollingMoney } from "./rolling-money";

// Only the visual bar length is scaled; money labels always use the exact API text.
export function categoryBarValue(amount: string, maximum: bigint): number {
  return maximum === BigInt(0)
    ? 0
    : Number((BigInt(amount.replace("-", "").replace(".", "")) * BigInt(10000)) / maximum);
}

// The prototype specifies a fixed 30 ms row stagger; all easing uses the shared spring.
const rowStagger = 30;

export function BarFill({
  value,
  index,
  memoryKey,
  previousValues,
}: {
  value: number;
  index: number;
  memoryKey: string;
  previousValues: Map<string, number>;
}) {
  const fill = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const node = fill.current!;
    const previous = previousValues.get(memoryKey);
    previousValues.set(memoryKey, value);
    node.style.transform = `scaleX(${value / 10000})`;
    const preference = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    if (previous === undefined || previous === value || preference?.matches || !node.animate)
      return;
    const animation = node.animate(
      [{ transform: `scaleX(${previous / 10000})` }, { transform: `scaleX(${value / 10000})` }],
      { ...moneyRollTiming, delay: index * rowStagger, fill: "backwards" },
    );
    const cancel = () => animation.cancel();
    const changed = () => {
      if (preference?.matches) cancel();
    };
    preference?.addEventListener?.("change", changed);
    return () => {
      cancel();
      preference?.removeEventListener?.("change", changed);
    };
  }, [value, index, memoryKey, previousValues]);
  return (
    <span className="bar-list-track" aria-hidden="true">
      <meter className="bar-list-meter" min={0} max={10000} value={value} aria-hidden="true" />
      <span className="bar-list-fill" ref={fill} />
    </span>
  );
}

export function BarList({
  label,
  currency,
  items,
  previousValues,
  amountLabel = "Out",
  signed = false,
}: {
  amountLabel?: string;
  signed?: boolean;
  previousValues?: Map<string, number>;
  label: string;
  currency: string;
  items: { id: string; label: ReactNode; amount: string; detail?: ReactNode }[];
}) {
  const [localValues] = useState(() => new Map<string, number>());
  const maximum = items.reduce((largest, item) => {
    const units = BigInt(item.amount.replace("-", "").replace(".", ""));
    return units > largest ? units : largest;
  }, BigInt(0));
  return (
    <ul className="bar-list" aria-label={label}>
      {items.map((item, index) => (
        <li key={item.id}>
          <ListRow
            title={item.label}
            trailing={
              <dl>
                <dt>{amountLabel}</dt>
                <dd>
                  <span className="money money-outflow">
                    <RollingMoney
                      memoryKey={`${label}:${currency}:${item.id}:out`}
                      amount={item.amount}
                      signed={signed}
                      currency={currency}
                    />
                  </span>
                </dd>
              </dl>
            }
          />
          {item.detail && <div className="bar-list-detail">{item.detail}</div>}
          <BarFill
            value={categoryBarValue(item.amount, maximum)}
            index={index}
            memoryKey={`${currency}:${item.id}`}
            previousValues={previousValues ?? localValues}
          />
        </li>
      ))}
    </ul>
  );
}

export function sharePercent(share: string): string {
  const [whole, fraction] = share.split(".");
  const integer = `${whole}${fraction.slice(0, 2)}`.replace(/^0+(?=\d)/, "");
  const remainder = fraction.slice(2).replace(/0+$/, "");
  return `${integer}${remainder ? `.${remainder}` : ""}%`;
}

export function ShareBarList({
  label,
  items,
}: {
  label: string;
  items: { id: string; label: string; share: string; detail?: ReactNode }[];
}) {
  const [previousValues] = useState(() => new Map<string, number>());
  return (
    <ul className="bar-list" aria-label={label}>
      {items.map((item, index) => (
        <li key={item.id}>
          <ListRow title={item.label} trailing={<span>{sharePercent(item.share)}</span>} />
          {item.detail && <div className="bar-list-detail">{item.detail}</div>}
          <BarFill
            value={Number(item.share) * 10000}
            index={index}
            memoryKey={item.id}
            previousValues={previousValues}
          />
        </li>
      ))}
    </ul>
  );
}
