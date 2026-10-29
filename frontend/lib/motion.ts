export type Spring = { response: number; dampingFraction: number };
export const springs = {
  snappy: { response: 0.26, dampingFraction: 0.86 },
  gentle: { response: 0.4, dampingFraction: 1 },
  fluid: { response: 0.34, dampingFraction: 0.88 },
} satisfies Record<string, Spring>;

export function springSettle({ response, dampingFraction: damping }: Spring): number {
  if (response <= 0 || damping <= 0 || damping > 1 || !Number.isFinite(response))
    throw new RangeError("Unsupported spring");
  const omega = (2 * Math.PI) / response;
  if (damping < 1) return -Math.log(0.001 * Math.sqrt(1 - damping * damping)) / (damping * omega);
  // The critical response's remaining error is (1 + ωt)e^(-ωt).
  let low = 0;
  let high = 16;
  for (let i = 0; i < 50; i++) {
    const middle = (low + high) / 2;
    if ((1 + middle) * Math.exp(-middle) > 0.001) low = middle;
    else high = middle;
  }
  return high / omega;
}

export function springEase(spring: Spring): (progress: number) => number {
  const duration = springSettle(spring);
  const omega = (2 * Math.PI) / spring.response;
  const damping = spring.dampingFraction;
  function response(time: number) {
    if (damping === 1) return 1 - (1 + omega * time) * Math.exp(-omega * time);
    const root = Math.sqrt(1 - damping * damping);
    const phase = omega * root * time;
    return (
      1 - Math.exp(-damping * omega * time) * (Math.cos(phase) + (damping / root) * Math.sin(phase))
    );
  }
  const end = response(duration);
  return (progress) =>
    progress <= 0 ? 0 : progress >= 1 ? 1 : response(progress * duration) / end;
}

export function springLinear(spring: Spring, samples = 32): string {
  const ease = springEase(spring);
  return `linear(${Array.from({ length: samples + 1 }, (_, i) => Number(ease(i / samples).toFixed(6))).join(", ")})`;
}

export function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
  );
}

// Generated once on the server and delivered in the root nonce-authorized stylesheet.
export const motionRootCSS = `:root{${Object.entries(springs)
  .map(
    ([name, spring]) =>
      `--ease-${name}:${springLinear(spring)};--dur-${name}:${springSettle(spring)}s;`,
  )
  .join("")}--dur-none:0s;${Object.entries({ float: 44, drift: 102, march: 15, slow: 24 })
  .map(([name, cycles]) => `--dur-ambient-${name}:${springSettle(springs.gentle) * cycles}s;`)
  .join("")}}`;

export const moneyRollTiming = {
  duration: springSettle(springs.gentle) * 1000,
  easing: springLinear(springs.gentle),
};
export const moneyRollStagger = moneyRollTiming.duration / 24;
