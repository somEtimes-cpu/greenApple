"use client";

import { useEffect, useRef } from "react";
import { countUpMoney } from "../../lib/motion";
import { formatMoney } from "./format-money";

type Readout = { label: string; amount: string; currency: string; tone?: "glow"; signed?: boolean };

function InstrumentReadout({ label, amount, currency, tone, signed }: Readout) {
  const figure = useRef<HTMLSpanElement>(null);
  useEffect(
    () => countUpMoney(figure.current!, amount, currency, signed),
    [amount, currency, signed],
  );
  return (
    <div className={`instrument-readout${tone === "glow" ? " instrument-glow" : ""}`}>
      <dt>{label}</dt>
      <dd className="money">
        <span ref={figure}>{formatMoney(amount, currency, undefined, signed)}</span>
      </dd>
    </div>
  );
}

export function InstrumentPanel({ label, readouts }: { label: string; readouts: Readout[] }) {
  return (
    <section aria-label={label} className="instrument">
      <dl className="instrument-readouts" tabIndex={0} aria-label={`${label} readouts`}>
        {readouts.map((readout) => (
          <InstrumentReadout key={readout.label} {...readout} />
        ))}
      </dl>
    </section>
  );
}
