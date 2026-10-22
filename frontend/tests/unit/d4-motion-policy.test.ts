import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

const runtime = [
  "components/ui/magnetic-sheet.tsx",
  "features/proposals/proposal-review.tsx",
  "components/ui/navigation.tsx",
  "components/app-shell.tsx",
  "features/evidence/evidence-view.tsx",
];
const start = "/* D4 START — Receipts and proposal review. */";
const end = "/* D4 END */";

function d4Block(css: string) {
  if (
    css.split(start).length !== 2 ||
    css.split(end).length !== 2 ||
    css.indexOf(end) < css.indexOf(start)
  )
    throw new Error("D4 CSS needs unique, ordered markers");
  return css.slice(css.indexOf(start) + start.length, css.indexOf(end));
}

function violations(source: string) {
  const executable = source.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/[^\n]*/g, "");
  return [
    /cubic-bezier\s*\(/i,
    /\b(?:transition|animation)(?:-(?:duration|delay))?\s*:[^;}]*?(?:\d*\.)?\d+(?:ms|s)\b/i,
    /\b(?:duration|delay|animationDuration|animationDelay|transitionDuration|transitionDelay)\s*:\s*["']?(?:\d*\.)?\d+/,
    /\bset(?:Timeout|Interval)\s*\(/,
  ].filter((pattern) => pattern.test(executable));
}

test.each([
  "transition: transform 250ms linear;",
  "animation: enter 1s linear;",
  "transition-duration: .25s;",
  "animation-delay: 0ms;",
  "animation-duration: 1s, 2s;",
  "transition: opacity var(--duration) 0.2s;",
  "element.animate([], { duration: 200 });",
  "animate({ delay: .2 });",
  'style={{ transitionDuration: "250ms" }}',
  "cubic-bezier(0, 0, 1, 1)",
  "setTimeout(move, 10)",
  "window.setInterval(move, 10)",
])("motion guard rejects forbidden source: %s", (source) =>
  expect(violations(source).length).toBeGreaterThan(0),
);

test.each([
  "animation: enter var(--duration) var(--ease) both;",
  "duration: springSettle(springs.snappy) * 1000, easing: springLinear(springs.snappy)",
  '"--duration": `${springSettle(springs.snappy)}s`',
  "animation: history-title-collapse linear both; animation-timeline: scroll(root);",
  "requestAnimationFrame(() => input.focus());",
  "/* animation: wrong 250ms cubic-bezier(0,0,1,1); */ // setTimeout(move, 10)",
])("motion guard allows spring-derived or non-motion source: %s", (source) =>
  expect(violations(source)).toEqual([]),
);

test("D4 CSS markers cannot be missing repeated or reversed", () => {
  for (const css of ["", start, end + start, start + start + end, start + end + end])
    expect(() => d4Block(css)).toThrow();
  expect(d4Block(`old fixed CSS${start}allowed${end}other CSS`)).toBe("allowed");
});

test("D4 runtime allowlist and its CSS block use springs without fixed timing or movement timers", () => {
  for (const file of runtime) expect(violations(readFileSync(file, "utf8")), file).toEqual([]);
  const globals = readFileSync("app/globals.css", "utf8");
  expect(violations(d4Block(globals))).toEqual([]);
  const block = d4Block(globals);
  expect(block).toContain("@supports (animation-timeline: scroll())");
  expect(block).toContain("(prefers-reduced-motion: no-preference)");
  expect(block).toContain("(prefers-reduced-motion: reduce)");
  expect(block).toContain("(prefers-reduced-transparency: reduce)");
  expect(block).toContain("animation-range: 0px 72px");
  const sheet = readFileSync("components/ui/magnetic-sheet.tsx", "utf8");
  expect(sheet).toContain("springSettle(springs.snappy)");
  expect(sheet).toContain("springLinear(springs.snappy)");
});
