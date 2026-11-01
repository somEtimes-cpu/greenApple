import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { violations } from "../motion-policy";

const runtime = [
  "app/layout.tsx",
  "app/fluid-reports.css",
  "components/ui/month-switcher.tsx",
  "components/ui/bar-list.tsx",
  "features/reports/monthly-report.tsx",
  "features/reports/reports-view.tsx",
  "features/reports/range-report.tsx",
  "features/reports/range-contracts.ts",
  "features/reports/range-api.ts",
  "features/reports/use-range-report.ts",
  "features/reports/group-payments.tsx",
  "components/ui/segmented-control.tsx",
  "app/reports/page.tsx",
  "features/reports/provider.tsx",
  "features/reports/motion.ts",
  "features/targets/monthly-targets.tsx",
];
test.each(runtime)("F5 motion policy covers %s", (file) => {
  expect(violations(readFileSync(file, "utf8"))).toEqual([]);
});
test("F5 styles use grid reveal on snappy, no content slide, fluid reflow and immediate reduced motion", () => {
  const css = readFileSync("app/fluid-reports.css", "utf8");
  expect(css).toContain(".month-label:has(input:focus-visible)");
  expect(css).toContain("grid-template-rows: 0fr");
  expect(css).toContain("grid-template-rows: 1fr");
  expect(css).toContain("transition: grid-template-rows var(--dur-snappy) var(--ease-snappy)");
  expect(css).not.toMatch(/transition:\s*(?:height|all)|animation:\s*report-month-enter/);
  expect(css).toContain("animation-duration: var(--dur-fluid)");
  expect(css).toMatch(
    /\.monthly-report \.report-currency-content\s*\{\s*animation: none;\s*transform: none/,
  );
  expect(css.slice(css.indexOf("@media (prefers-reduced-motion: reduce)"))).toContain(
    "transition: none",
  );
  expect(
    readFileSync("app/layout.tsx", "utf8").match(/import "\.\/fluid-reports.css"/g),
  ).toHaveLength(1);
});

test("dormant D3 month-entry animation and its direction selectors are removed", () => {
  const css = readFileSync("app/globals.css", "utf8");
  expect(css).not.toMatch(/report-month-enter|--report-entry-|report-currency-content\[data-entry/);
});
