"use client";

import { useLayoutEffect, useRef } from "react";
import { springLinear, springSettle, springs } from "../../lib/motion";
import { Button } from "./button";
import { Icon } from "../icon";

const validMonth = (value: string) => /^(?!0000)\d{4}-(0[1-9]|1[0-2])$/.test(value);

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
  const label = useRef<HTMLDivElement>(null);
  const previous = useRef(value);
  useLayoutEffect(() => {
    const old = previous.current;
    previous.current = value;
    const node = label.current!;
    const direction =
      old === value || !validMonth(old) || !validMonth(value)
        ? "neutral"
        : value < old
          ? "left"
          : "right";
    node.dataset.direction = direction;
    const preference = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    if (direction === "neutral" || preference?.matches) return;
    const incoming = node.querySelector("input")!;
    const outgoing = node.querySelector("span")!;
    outgoing.textContent = new Intl.DateTimeFormat("en-US", {
      month: "long",
      year: "numeric",
      timeZone: "UTC",
    }).format(new Date(`${old}-01T12:00:00Z`));
    const offset = direction === "left" ? -40 : 40;
    const timing = {
      duration: springSettle(springs.snappy) * 1000,
      easing: springLinear(springs.snappy),
    };
    const animations = [
      incoming.animate?.(
        [
          { transform: `translateX(${offset}%)`, opacity: 0 },
          { transform: "translateX(0)", opacity: 1 },
        ],
        timing,
      ),
      outgoing.animate?.(
        [
          { transform: "translateX(0)", opacity: 1 },
          { transform: `translateX(${-offset}%)`, opacity: 0 },
        ],
        timing,
      ),
    ];
    const cancel = () => animations.forEach((animation) => animation?.cancel());
    const changed = () => {
      if (preference?.matches) cancel();
    };
    preference?.addEventListener?.("change", changed);
    return () => {
      cancel();
      outgoing.textContent = "";
      preference?.removeEventListener?.("change", changed);
    };
  }, [value]);
  const valid = validMonth(value);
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
          <div className="month-label" ref={label} data-direction="neutral">
            <span aria-hidden="true" />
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
