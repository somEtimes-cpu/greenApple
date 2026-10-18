"use client";

import { useId } from "react";

export function SegmentedControl({ name, value, onChange, disabled, label = "Direction" }: {
  name?: string; value: "outflow" | "inflow"; onChange: (value: "outflow" | "inflow") => void; disabled?: boolean; label?: string;
}) {
  const id = useId();
  return <fieldset className="ui-segmented" disabled={disabled}>
    <legend>{label}</legend>
    <div>{(["outflow", "inflow"] as const).map((direction) => <label key={direction}>
      <input type="radio" name={name ?? id} value={direction} checked={value === direction} onChange={() => onChange(direction)} />
      <span>{direction === "outflow" ? "Out" : "In"}</span>
    </label>)}</div>
  </fieldset>;
}
