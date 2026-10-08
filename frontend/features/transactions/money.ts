const SCALE = BigInt("10000");
const ZERO = BigInt("0");
export type DraftMoney =
  | { tag: "incomplete" }
  | { tag: "invalid"; reason: "format" | "range" }
  | { tag: "valid"; units: bigint; canonical: string };

export function parseDraftMoney(raw: string): DraftMoney {
  if (raw.length > 32) return { tag: "invalid", reason: "range" };
  if (raw === "" || raw === ".") return { tag: "incomplete" };
  const match = /^[0-9]*(?:\.[0-9]{0,4})?/.exec(raw);
  if (match?.[0] !== raw) return { tag: "invalid", reason: "format" };
  const [integer, fraction = ""] = raw.split(".");
  const whole = integer.replace(/^0+/, "") || "0";
  if (whole.length > 15) return { tag: "invalid", reason: "range" };
  const canonical = `${whole}.${fraction.padEnd(4, "0")}`;
  const units = parseWireMoney(canonical);
  return units === null ? { tag: "invalid", reason: "range" } : { tag: "valid", units, canonical };
}

export function parseWireMoney(raw: string): bigint | null {
  if (raw.length > 20 || /^(?:0|[1-9][0-9]{0,14})\.[0-9]{4}/.exec(raw)?.[0] !== raw) return null;
  const [integer, fraction] = raw.split(".");
  return BigInt(integer) * SCALE + BigInt(fraction);
}

export function formatMoneyUnits(units: bigint): string {
  if (units < ZERO) throw new RangeError("money_magnitude_required");
  return `${units / SCALE}.${(units % SCALE).toString().padStart(4, "0")}`;
}

export function allocationBalance(total: string, amounts: readonly string[]):
  | { tag: "incomplete" }
  | { tag: "remaining" | "over" | "balanced"; allocated: string; difference: string } {
  const parent = parseDraftMoney(total);
  const rows = amounts.map(parseDraftMoney);
  if (parent.tag !== "valid" || rows.some((row) => row.tag !== "valid")) return { tag: "incomplete" };
  let allocated = ZERO;
  for (const row of rows) if (row.tag === "valid") allocated += row.units;
  const remaining = parent.units - allocated;
  return {
    tag: remaining === ZERO ? "balanced" : remaining > ZERO ? "remaining" : "over",
    allocated: formatMoneyUnits(allocated),
    difference: formatMoneyUnits(remaining < ZERO ? -remaining : remaining),
  };
}
