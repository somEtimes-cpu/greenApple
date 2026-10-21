import { formatMoney } from "../components/ui/format-money";

export type Spring = { response: number; dampingFraction: number };
export const springs = {
  snappy: { response: 0.32, dampingFraction: 0.86 },
  gentle: { response: 0.5, dampingFraction: 1 },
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

export function countUpMoney(
  element: HTMLElement,
  amount: string,
  currency: string,
  signed = false,
): () => void {
  const final = formatMoney(amount, currency, undefined, signed);
  let frame = 0;
  function finish() {
    if (frame) cancelAnimationFrame(frame);
    element.textContent = final;
  }
  if (prefersReducedMotion()) {
    finish();
    return finish;
  }
  const [whole, fraction = ""] = amount.replace("-", "").split(".");
  const units = BigInt(whole + fraction);
  const scale = BigInt(10) ** BigInt(fraction.length);
  const ease = springEase(springs.gentle);
  const duration = springSettle(springs.gentle) * 1000;
  const start = performance.now();
  element.textContent = formatMoney("0", currency, undefined, signed);
  function tick(now: number) {
    const progress = Math.min(1, (now - start) / duration);
    if (progress >= 1 || prefersReducedMotion()) {
      finish();
      return;
    }
    // Only progress uses floating point; the amount and every interpolated frame stay exact.
    const value = (units * BigInt(Math.round(ease(progress) * 1_000_000))) / BigInt(1_000_000);
    const decimal = `${amount.startsWith("-") ? "-" : ""}${value / scale}.${(value % scale).toString().padStart(fraction.length, "0")}`;
    element.textContent = formatMoney(decimal, currency, undefined, signed);
    frame = requestAnimationFrame(tick);
  }
  frame = requestAnimationFrame(tick);
  return finish;
}
