import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

const runtime = [
  "components/ui/month-switcher.tsx",
  "components/ui/bar-list.tsx",
  "features/reports/monthly-report.tsx",
  "features/targets/monthly-targets.tsx",
  "components/app-shell.tsx",
];
const start = "/* D3 START — Reports and Targets presentation. */";
const end = "/* D3 END */";

function d3Block(css: string) {
  if (
    css.split(start).length !== 2 ||
    css.split(end).length !== 2 ||
    css.indexOf(end) < css.indexOf(start)
  )
    throw new Error("D3 CSS needs unique, ordered markers");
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

test("D3 CSS markers cannot be missing repeated or reversed", () => {
  for (const css of ["", start, end + start, start + start + end, start + end + end])
    expect(() => d3Block(css)).toThrow();
  expect(d3Block(`old fixed CSS${start}allowed${end}other CSS`)).toBe("allowed");
});

test("D3 runtime allowlist and its CSS block use springs without fixed timing or movement timers", () => {
  for (const file of runtime) expect(violations(readFileSync(file, "utf8")), file).toEqual([]);
  const globals = readFileSync("app/globals.css", "utf8");
  expect(violations(d3Block(globals))).toEqual([]);
  // Reports and Targets share History's scroll-linked title collapse.
  expect(globals).toMatch(
    /@supports \(animation-timeline: scroll\(\)\) \{\s*@media \(max-width: 1023px\) and \(prefers-reduced-motion: no-preference\) \{\s*\.transaction-history #history-heading,\s*:is\(\.monthly-report, \.monthly-targets\) \.page-title h1 \{/,
  );
});
