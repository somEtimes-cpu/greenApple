"use client";

import { useEffect, useRef, type ReactNode } from "react";

type MultiSelectProps = {
  id: string;
  label: string;
  // Shown and offered as the first row when nothing is selected.
  allLabel: string;
  options: readonly (readonly [value: string, text: string])[];
  values: readonly string[];
  disabled?: boolean;
  invalid?: boolean;
  describedBy?: string;
  onChange: (values: string[]) => void;
  children?: ReactNode;
};

// A button that opens a checklist: the styled stand-in for <select multiple>.
export function MultiSelect({
  id,
  label,
  allLabel,
  options,
  values,
  disabled = false,
  invalid = false,
  describedBy,
  onChange,
  children,
}: MultiSelectProps) {
  const menu = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const dismiss = (event: PointerEvent) => {
      const details = menu.current;
      if (details?.open && !details.contains(event.target as Node)) details.open = false;
    };
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, []);
  useEffect(() => {
    if (disabled && menu.current) menu.current.open = false;
  }, [disabled]);
  const chosen = new Set(values);
  const text = new Map(options);
  const summary =
    values.length === 0
      ? allLabel
      : values.length === 1
        ? (text.get(values[0]) ?? values[0])
        : `${values.length} selected`;
  return (
    <div className="ui-multiselect">
      <span className="ui-multiselect-label" id={`${id}-label`}>
        {label}
      </span>
      <details
        ref={menu}
        onKeyDown={(event) => {
          if (event.key === "Escape" && menu.current?.open) {
            event.preventDefault();
            menu.current.open = false;
            document.getElementById(id)?.focus();
          }
        }}
      >
        <summary
          id={id}
          role="button"
          aria-labelledby={`${id}-label ${id}-value`}
          aria-describedby={describedBy}
          data-invalid={invalid || undefined}
          aria-disabled={disabled || undefined}
          onClick={(event) => {
            if (disabled) event.preventDefault();
          }}
        >
          <span id={`${id}-value`}>{summary}</span>
        </summary>
        <fieldset aria-labelledby={`${id}-label`} disabled={disabled}>
          <label>
            <input
              type="checkbox"
              checked={values.length === 0}
              onChange={() => {
                if (values.length) onChange([]);
              }}
            />
            <span>{allLabel}</span>
          </label>
          {options.map(([value, optionText]) => (
            <label key={value}>
              <input
                type="checkbox"
                value={value}
                checked={chosen.has(value)}
                onChange={(event) =>
                  onChange(
                    event.target.checked
                      ? [...values, value]
                      : values.filter((item) => item !== value),
                  )
                }
              />
              <span>{optionText}</span>
            </label>
          ))}
        </fieldset>
      </details>
      {children}
    </div>
  );
}
