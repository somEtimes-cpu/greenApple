"use client";

import { RollingMoney } from "./rolling-money";

type Readout = { label: string; amount: string; currency: string; tone?: "glow"; signed?: boolean };

function InstrumentReadout({
  label,
  amount,
  currency,
  tone,
  signed,
  memoryKey,
}: Readout & { memoryKey: string }) {
  return (
    <div className={`instrument-readout${tone === "glow" ? " instrument-glow" : ""}`}>
      <dt>{label}</dt>
      <dd className="money">
        <RollingMoney
          memoryKey={`${memoryKey}:${currency}:${label}`}
          amount={amount}
          currency={currency}
          signed={signed}
        />
      </dd>
    </div>
  );
}

export function InstrumentPanel({
  label,
  readouts,
  memoryKey = label,
  frosted = false,
}: {
  label: string;
  readouts: Readout[];
  memoryKey?: string;
  /** Frosted glass, for the phone Reports panel that straddles the header band. */
  frosted?: boolean;
}) {
  return (
    <section aria-label={label} className={`instrument${frosted ? " instrument-frosted" : ""}`}>
      <dl className="instrument-readouts" aria-label={`${label} readouts`}>
        {readouts.map((readout) => (
          <InstrumentReadout key={readout.label} {...readout} memoryKey={memoryKey} />
        ))}
      </dl>
    </section>
  );
}
