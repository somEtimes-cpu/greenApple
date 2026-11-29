"use client";
import { Button } from "../../components/ui/button";
import { Field, Select } from "../../components/ui/field";
import { Money } from "../../components/ui/money";
import type { TransactionDetail } from "./contracts";
import type { ReferenceState } from "./draft";

type ItemRow = Pick<
  TransactionDetail["items"][number],
  "item_order" | "raw_description" | "total_amount" | "category_id" | "user_confirmed"
> & { display_name?: string | null };

/** The readable name when the reader gave one; otherwise the receipt's own text. */
export function itemName(item: Pick<ItemRow, "raw_description" | "display_name">) {
  return item.display_name ?? item.raw_description;
}

export function ItemsSection({
  items,
  currency,
  categories,
  disabled,
  onChange,
  onConfirmAll,
  note,
}: {
  items: ItemRow[];
  currency: string;
  categories: ReferenceState["categories"];
  disabled: boolean;
  /** Omitted: the items are shown with their categories but can't be changed here. */
  onChange?: (order: number, categoryId: string | null) => void;
  onConfirmAll?: () => void;
  note?: string;
}) {
  if (!items.length) return null;
  const available = categories.tag === "ready" ? categories.data : [];
  const canConfirmAll = items.every(
    (item) =>
      item.category_id === null ||
      available.some((category) => category.id === item.category_id && category.is_active),
  );
  return (
    <details className="more-details transaction-items">
      <summary>Items ({items.length})</summary>
      {note && <p className="text-ink-muted">{note}</p>}
      {onConfirmAll && (
        <Button
          variant="quiet"
          disabled={
            disabled ||
            categories.tag !== "ready" ||
            !canConfirmAll ||
            items.every((item) => item.user_confirmed)
          }
          onClick={onConfirmAll}
        >
          Mark all as correct
        </Button>
      )}
      <ul className="item-list" aria-label="Transaction items">
        {items.map((item) => {
          const selected = available.find((category) => category.id === item.category_id);
          return (
            <li key={item.item_order}>
              <div className="item-description">
                <span>{itemName(item)}</span>
                {item.user_confirmed && (
                  <span className="item-confirmed">
                    <span aria-hidden="true">✓</span>
                    <span className="sr-only">Confirmed</span>
                  </span>
                )}
                {item.total_amount !== null ? (
                  <Money amount={item.total_amount} currency={currency} />
                ) : (
                  <span className="muted">Amount unknown</span>
                )}
              </div>
              {!onChange ? (
                <p className="receipt-item-meta text-ink-muted">
                  {item.category_id === null
                    ? "No category"
                    : selected
                      ? `${selected.name}${selected.is_active ? "" : ", Inactive"}`
                      : "Category unavailable"}
                </p>
              ) : (
                <Field
                  label={
                    <>
                      <span className="sr-only">
                        Item {item.item_order + 1}: {itemName(item)}.{" "}
                      </span>
                      Category
                    </>
                  }
                >
                  <Select
                    value={item.category_id ?? ""}
                    disabled={disabled || categories.tag !== "ready"}
                    onChange={(event) => onChange(item.item_order, event.target.value || null)}
                  >
                    {/* Distinct from the Unclassified category: items split a
                        transaction by category only when every item has one. */}
                    <option value="">No category</option>
                    {item.category_id && !selected?.is_active && (
                      <option value={item.category_id} disabled>
                        {selected ? `${selected.name}, Inactive` : "Category unavailable"}
                      </option>
                    )}
                    {available
                      .filter((category) => category.is_active)
                      .map((category) => (
                        <option key={category.id} value={category.id}>
                          {category.name}
                        </option>
                      ))}
                  </Select>
                </Field>
              )}
            </li>
          );
        })}
      </ul>
    </details>
  );
}
