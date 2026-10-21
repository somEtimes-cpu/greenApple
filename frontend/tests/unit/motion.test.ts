import { afterEach, expect, test, vi } from "vitest";
import { formatMoney } from "../../components/ui/format-money";
import {
  countUpMoney,
  prefersReducedMotion,
  springEase,
  springLinear,
  springSettle,
  springs,
} from "../../lib/motion";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("spring tokens have exact endpoints, a monotonic gentle response and CSS samples", () => {
  const ease = springEase(springs.snappy);
  expect(ease(0)).toBe(0);
  expect(ease(1)).toBe(1);
  const gentle = springEase(springs.gentle);
  for (let i = 1; i <= 50; i++) expect(gentle(i / 50)).toBeGreaterThanOrEqual(gentle((i - 1) / 50));
  expect(springLinear(springs.snappy)).toMatch(/^linear\(0(, [0-9.]+)+, 1\)$/);
  expect(springSettle(springs.snappy)).toBeGreaterThan(0.2);
  expect(springSettle(springs.snappy)).toBeLessThan(0.8);
});

test.each(["9999999999.99", "9999999999999999999999999999999999.9999", "-0.0001", "0.0000"])(
  "count-up finishes exactly for %s",
  (amount) => {
    vi.useFakeTimers();
    vi.stubGlobal("matchMedia", () => ({ matches: false }));
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) =>
      setTimeout(() => callback(performance.now()), 16),
    );
    vi.stubGlobal("cancelAnimationFrame", clearTimeout);
    const element = document.createElement("span");
    countUpMoney(element, amount, "USD");
    vi.runAllTimers();
    expect(element.textContent).toBe(formatMoney(amount, "USD"));
  },
);

test("reduced motion sets exact money synchronously", () => {
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  const element = document.createElement("span");
  countUpMoney(element, "9999999999.99", "USD");
  expect(prefersReducedMotion()).toBe(true);
  expect(element.textContent).toBe(formatMoney("9999999999.99", "USD"));
});

test("cancel stops pending frames and leaves exact final money", () => {
  vi.useFakeTimers();
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) =>
    setTimeout(() => callback(performance.now()), 16),
  );
  vi.stubGlobal("cancelAnimationFrame", clearTimeout);
  const element = document.createElement("span");
  const cancel = countUpMoney(element, "9999999999.99", "USD");
  vi.advanceTimersByTime(32);
  cancel();
  expect(element.textContent).toBe(formatMoney("9999999999.99", "USD"));
  expect(vi.getTimerCount()).toBe(0);
});

test("enabling reduced motion finishes an active count-up on the next frame", () => {
  vi.useFakeTimers();
  const preference = { matches: false };
  vi.stubGlobal("matchMedia", () => preference);
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) =>
    setTimeout(() => callback(performance.now()), 16),
  );
  vi.stubGlobal("cancelAnimationFrame", clearTimeout);
  const element = document.createElement("span");
  countUpMoney(element, "9999999999.99", "USD");
  vi.advanceTimersByTime(32);
  preference.matches = true;
  vi.advanceTimersByTime(16);
  expect(element.textContent).toBe(formatMoney("9999999999.99", "USD"));
  expect(vi.getTimerCount()).toBe(0);
});
