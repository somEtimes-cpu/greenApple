import type { ReactNode } from "react";
import { ListRow } from "./list-row";
import { Money } from "./money";

// Only the visual bar length is scaled; money labels always use the exact API text.
export function categoryBarValue(amount: string, maximum: bigint): number {
  return maximum === BigInt(0)
    ? 0
    : Number((BigInt(amount.replace(".", "")) * BigInt(10000)) / maximum);
}

export function BarList({
  label,
  currency,
  items,
}: {
  label: string;
  currency: string;
  items: { id: string; label: ReactNode; amount: string; detail?: ReactNode }[];
}) {
  const maximum = items.reduce((largest, item) => {
    const units = BigInt(item.amount.replace(".", ""));
    return units > largest ? units : largest;
  }, BigInt(0));
  return (
    <ul className="bar-list" aria-label={label}>
      {items.map((item) => (
        <li key={item.id}>
          <ListRow
            title={item.label}
            trailing={
              <dl>
                <dt>Out</dt>
                <dd>
                  <Money amount={item.amount} currency={currency} direction="outflow" />
                </dd>
              </dl>
            }
          />
          {item.detail && <div className="bar-list-detail">{item.detail}</div>}
          <meter
            min={0}
            max={10000}
            value={categoryBarValue(item.amount, maximum)}
            aria-hidden="true"
          />
        </li>
      ))}
    </ul>
  );
}
