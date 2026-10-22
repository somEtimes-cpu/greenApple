"use client";

import { Button } from "./button";
import { Icon } from "../icon";

export function MonthSwitcher({
  id,
  value,
  error,
  blocked,
  onChange,
}: {
  id: string;
  value: string;
  error: string | null;
  blocked: boolean;
  onChange: (value: string) => void;
}) {
  const valid = /^(?!0000)\d{4}-(0[1-9]|1[0-2])$/.test(value);
  const previousBlocked = blocked || !valid || value === "0001-01";
  const nextBlocked = blocked || !valid || value === "9999-12";
  function step(direction: -1 | 1) {
    if (direction === -1 ? previousBlocked : nextBlocked) return;
    const [year, month] = value.split("-").map(Number);
    const index = year * 12 + month - 1 + direction;
    onChange(
      `${Math.floor(index / 12)
        .toString()
        .padStart(4, "0")}-${((index % 12) + 1).toString().padStart(2, "0")}`,
    );
  }
  return (
    <div className="month-switcher">
      <div className="month-switcher-capsule glass">
        <Button
          variant="quiet"
          size="icon"
          aria-label="Previous month"
          aria-disabled={previousBlocked}
          onClick={() => step(-1)}
        >
          <Icon name="back" />
        </Button>
        <div className="form-field">
          <label htmlFor={id}>Month</label>
          <input
            id={id}
            type="month"
            min="0001-01"
            max="9999-12"
            value={value}
            aria-invalid={!!error}
            aria-describedby={error ? `${id}-error` : undefined}
            onChange={(event) => onChange(event.target.value)}
          />
        </div>
        <Button
          className="month-switcher-next"
          variant="quiet"
          size="icon"
          aria-label="Next month"
          aria-disabled={nextBlocked}
          onClick={() => step(1)}
        >
          <Icon name="back" />
        </Button>
      </div>
      {error && (
        <p className="field-help" id={`${id}-error`}>
          {error}
        </p>
      )}
    </div>
  );
}
