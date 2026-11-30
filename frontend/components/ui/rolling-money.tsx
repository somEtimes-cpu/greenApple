"use client";

import { useLayoutEffect, useRef } from "react";
import { moneyRollStagger, moneyRollTiming } from "../../lib/motion";
import { formatMoney } from "./format-money";

const lastValues = new Map<string, string>();
const activeRolls = new Set<() => void>();
const digits = Array.from("0123456789");
const decimalSeparator = new Intl.NumberFormat("en-US", { minimumFractionDigits: 1 })
  .formatToParts(0)
  .find((part) => part.type === "decimal")!.value;

/** Index where the decimal separator and minor units begin, so the main figure can set the
    cents smaller ("$1,312" + ".40"); the string length when there are none. */
function minorUnitsStart(formatted: string): number {
  const index = formatted.lastIndexOf(decimalSeparator);
  return index >= 0 && /\d/.test(formatted[index + 1] ?? "") ? index : formatted.length;
}

export function purgeRollingMoney() {
  lastValues.clear();
  for (const cancel of activeRolls) cancel();
}

export function RollingMoney({
  memoryKey,
  amount,
  currency,
  signed = false,
}: {
  memoryKey: string;
  amount: string;
  currency: string;
  signed?: boolean;
}) {
  const final = formatMoney(amount, currency, undefined, signed);
  const ref = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const previous = lastValues.get(memoryKey);
    lastValues.set(memoryKey, final);
    const preference = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    if (
      !previous ||
      previous === final ||
      preference?.matches ||
      previous.replace(/\d/g, "#") !== final.replace(/\d/g, "#")
    )
      return;
    const from = Array.from(previous).filter((char) => /\d/.test(char));
    const strips = Array.from(ref.current!.querySelectorAll<HTMLElement>(".rolling-money-strip"));
    const animations: Animation[] = [];
    strips.forEach((strip, index) => {
      const to = strip.dataset.digit!;
      if (from[index] === to || !strip.animate) return;
      animations.push(
        strip.animate(
          [{ transform: `translateY(-${from[index]}0%)` }, { transform: `translateY(-${to}0%)` }],
          {
            ...moneyRollTiming,
            delay: (strips.length - index - 1) * moneyRollStagger,
            fill: "backwards",
          },
        ),
      );
    });
    const cancel = () => {
      for (const animation of animations) animation.cancel();
    };
    const preferenceChanged = () => {
      if (preference?.matches) cancel();
    };
    activeRolls.add(cancel);
    preference?.addEventListener?.("change", preferenceChanged);
    return () => {
      cancel();
      activeRolls.delete(cancel);
      preference?.removeEventListener?.("change", preferenceChanged);
    };
  }, [final, memoryKey]);

  const minorStart = minorUnitsStart(final);
  return (
    <span className="rolling-money" role="img" aria-label={final} ref={ref}>
      <span className="sr-only">{final}</span>
      <span className="rolling-money-visual" aria-hidden="true">
        {Array.from(final, (character, index) => (
          <span
            className={`rolling-money-character${index >= minorStart ? " rolling-money-minor" : ""}`}
            data-character={character}
            key={index}
          >
            {/\d/.test(character) ? (
              <span className="rolling-money-strip" data-digit={character}>
                {digits.map((digit) => (
                  <span key={digit} data-glyph={digit} />
                ))}
              </span>
            ) : (
              <span data-glyph={character} />
            )}
          </span>
        ))}
      </span>
    </span>
  );
}
