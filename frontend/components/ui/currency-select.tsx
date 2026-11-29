import { forwardRef, type ComponentPropsWithoutRef } from "react";
import { Select } from "./field";

// ISO 4217 codes the runtime knows, minus the testing and "no currency" codes the API rejects.
const codes = Intl.supportedValuesOf("currency").filter((code) => code !== "XTS" && code !== "XXX");
const names = new Intl.DisplayNames(["en"], { type: "currency" });

function label(code: string) {
  const name = names.of(code);
  return name && name !== code ? `${code} · ${name}` : code;
}

type CurrencySelectProps = Omit<ComponentPropsWithoutRef<"select">, "type" | "children"> & {
  value: string;
  // Shown as an empty first option when the field may be left unset.
  placeholder?: string;
  // Listed right after the current value, e.g. the ledger's base currency.
  preferred?: string;
  type?: string;
};

export const CurrencySelect = forwardRef<HTMLSelectElement, CurrencySelectProps>(
  function CurrencySelect({ value, placeholder, preferred, type: _type, ...props }, ref) {
    void _type;
    // Keep the saved value selectable even if this runtime does not list it.
    const first = [value, preferred].filter((code): code is string => !!code);
    const ordered = [...new Set([...first, ...codes])];
    return (
      <Select {...props} ref={ref} value={value}>
        {(placeholder !== undefined || !value) && <option value="">{placeholder ?? ""}</option>}
        {ordered.map((code) => (
          <option key={code} value={code}>
            {label(code)}
          </option>
        ))}
      </Select>
    );
  },
);
