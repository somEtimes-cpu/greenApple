"use client";

import { useId, type ComponentPropsWithoutRef } from "react";

export function SegmentedControl<T extends string = "outflow" | "inflow">({
  name,
  value,
  onChange,
  disabled,
  label = "Direction",
  options,
  ...props
}: {
  name?: string;
  value: T | "";
  options?: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
  disabled?: boolean;
  label?: string;
} & Pick<ComponentPropsWithoutRef<"fieldset">, "id" | "aria-invalid" | "aria-describedby">) {
  const id = useId();
  const choices =
    options ??
    ([
      { value: "outflow", label: "Out" },
      { value: "inflow", label: "In" },
    ] as { value: T; label: string }[]);
  return (
    <fieldset {...props} className="ui-segmented" disabled={disabled}>
      <legend>{label}</legend>
      <div>
        {choices.map(({ value: direction, label: text }) => (
          <label key={direction}>
            <input
              type="radio"
              name={name ?? id}
              value={direction}
              checked={value === direction}
              onChange={() => onChange(direction)}
            />
            <span>{text}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
