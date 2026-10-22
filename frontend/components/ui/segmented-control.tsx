"use client";

import { useId, type ComponentPropsWithoutRef } from "react";

export function SegmentedControl({
  name,
  value,
  onChange,
  disabled,
  label = "Direction",
  ...props
}: {
  name?: string;
  value: "outflow" | "inflow" | "";
  onChange: (value: "outflow" | "inflow") => void;
  disabled?: boolean;
  label?: string;
} & Pick<ComponentPropsWithoutRef<"fieldset">, "id" | "aria-invalid" | "aria-describedby">) {
  const id = useId();
  return (
    <fieldset {...props} className="ui-segmented" disabled={disabled}>
      <legend>{label}</legend>
      <div>
        {(["outflow", "inflow"] as const).map((direction) => (
          <label key={direction}>
            <input
              type="radio"
              name={name ?? id}
              value={direction}
              checked={value === direction}
              onChange={() => onChange(direction)}
            />
            <span>{direction === "outflow" ? "Out" : "In"}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
