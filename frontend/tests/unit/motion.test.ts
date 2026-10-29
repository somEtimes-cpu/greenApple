import { afterEach, expect, test, vi } from "vitest";
import {
  motionRootCSS,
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

test("F1 springs and server stylesheet derive every easing and duration", () => {
  expect(springs).toEqual({
    snappy: { response: 0.26, dampingFraction: 0.86 },
    gentle: { response: 0.4, dampingFraction: 1 },
    fluid: { response: 0.34, dampingFraction: 0.88 },
  });
  for (const [name, spring] of Object.entries(springs)) {
    expect(springEase(spring)(0)).toBe(0);
    expect(springEase(spring)(1)).toBe(1);
    expect(motionRootCSS).toContain(`--ease-${name}:${springLinear(spring)}`);
    expect(motionRootCSS).toContain(`--dur-${name}:${springSettle(spring)}s`);
  }
  expect(motionRootCSS).toMatch(/^:root\{/);
});

test("reduced motion preference remains available to other spring consumers", () => {
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  expect(prefersReducedMotion()).toBe(true);
});
