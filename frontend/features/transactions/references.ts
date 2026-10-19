import type { CategoryList, PaymentMethodList, TransactionDetail } from "./contracts";
import { parseDraftMoney, parseWireMoney } from "./money";
export type Category = CategoryList["categories"][number];
export type PaymentMethod = PaymentMethodList["payment_methods"][number];
function protectedFallback(row: Category) {
  return (
    row.is_system &&
    row.is_active &&
    row.direction_scope === "both" &&
    row.name.toLowerCase() === "unclassified"
  );
}
export function fallbackCategory(rows: readonly Category[]): Category | null {
  const matches = rows.filter(protectedFallback);
  return matches.length === 1 ? matches[0] : null;
}
export function eligibleCategory(
  row: Category,
  direction: string,
  amount: string,
  baseline: TransactionDetail["allocations"],
): boolean {
  if ((row.is_system || row.name.toLowerCase() === "unclassified") && !protectedFallback(row))
    return false;
  if (row.direction_scope !== "both" && row.direction_scope !== direction) return false;
  const parsed = parseDraftMoney(amount);
  return (
    parsed.tag === "valid" &&
    (row.is_active ||
      baseline.some(
        (original) =>
          original.category_id.toLowerCase() === row.id.toLowerCase() &&
          parseWireMoney(original.amount) === parsed.units,
      ))
  );
}
export function eligibleMethod(row: PaymentMethod, originalId: string | null): boolean {
  return row.active || row.id.toLowerCase() === originalId?.toLowerCase();
}
export function paymentLabel(row: PaymentMethod): string {
  const label =
    row.type === "cash"
      ? `Cash${row.nickname ? ` — ${row.nickname}` : ""}`
      : `Card — ${row.nickname ?? row.network ?? "Card"} ••${row.last_four ?? ""}${row.institution ? ` — ${row.institution}` : ""}`;
  return `${label}${row.active ? "" : " — Inactive — retained"}`;
}
