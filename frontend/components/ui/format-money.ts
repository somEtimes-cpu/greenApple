export function isZeroMoney(amount: string): boolean {
  return /^-?0+(?:\.0+)?$/.test(amount);
}

/** Format exact Decimal text without converting its magnitude to a JS number. */
export function formatMoney(
  amount: string,
  currency: string,
  locale = "en-US",
  signed = false,
): string {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(amount);
  if (!match || !/^[A-Z]{3}$/.test(currency)) throw new RangeError("Invalid money display value");

  const formatter = new Intl.NumberFormat(locale, { style: "currency", currency });
  const minorUnits = formatter.resolvedOptions().minimumFractionDigits ?? 0;
  const fraction = (match[3] ?? "").replace(/0+$/, "").padEnd(minorUnits, "0");
  const integer = new Intl.NumberFormat(locale, { maximumFractionDigits: 0 }).format(
    BigInt(match[2]),
  );
  const decimal = new Intl.NumberFormat(locale, { minimumFractionDigits: 1 })
    .formatToParts(BigInt(0))
    .find((part) => part.type === "decimal")!.value;
  const digits = new Intl.NumberFormat(locale, { useGrouping: false });
  const localizedFraction = fraction.replace(/\d/g, (digit) => digits.format(BigInt(digit)));
  const number = integer + (fraction ? decimal + localizedFraction : "");
  // A signed template also preserves the sign of negative values smaller than one.
  const zero = isZeroMoney(amount);
  const template = new Intl.NumberFormat(locale, {
    style: "currency",
    currency,
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
    signDisplay: signed && !zero ? "always" : "auto",
  });
  return template
    .formatToParts(match[1] && !zero ? BigInt(-1) : BigInt(1))
    .map((part) => (part.type === "integer" ? number : part.value))
    .join("");
}

const decimalSeparator = new Intl.NumberFormat("en-US", { minimumFractionDigits: 1 })
  .formatToParts(0)
  .find((part) => part.type === "decimal")!.value;

/** Index where the decimal separator and minor units begin, so a main figure can set the
    cents smaller ("$1,312" + ".40"); the string length when there are none. */
export function minorUnitsStart(formatted: string): number {
  const index = formatted.lastIndexOf(decimalSeparator);
  return index >= 0 && /\d/.test(formatted[index + 1] ?? "") ? index : formatted.length;
}
