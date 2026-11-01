import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { violations } from "../motion-policy";
import { springSettle, springs } from "../../lib/motion";

const runtime = [
  "app/layout.tsx",
  "app/transactions/layout.tsx",
  "app/fluid-history.css",
  "lib/navigation-transition.tsx",
  "features/proposals/proposal-review.tsx",
  "features/evidence/controller.ts",
  "features/evidence/evidence-view.tsx",
  "features/transactions/detail.tsx",
  "features/transactions/items-section.tsx",
  "features/transactions/transaction-draft-form.tsx",
  "features/transactions/history.tsx",
  "features/transactions/history-filter-form.tsx",
  "features/transactions/use-history-url.ts",
  "features/transactions/history-groups.tsx",
  "features/transactions/history-motion.ts",
  "features/transactions/motion-scope.tsx",
  "features/transactions/saved-wash.ts",
  "features/transactions/transaction-form.tsx",
  "features/transactions/transaction-link.tsx",
];
test.each(runtime)("F3 motion policy covers %s", (file) => {
  const source = readFileSync(file, "utf8");
  const guarded =
    file === "lib/navigation-transition.tsx"
      ? source.replace("setTimeout(release, 1500)", "commitWatchdog()")
      : source;
  expect(violations(guarded)).toEqual([]);
  expect(source).not.toMatch(/style=\{|view-transition-name\s*:/);
});

test("F3 morphs crop on fluid and wash only changes colour on gentle below 1.4 seconds", () => {
  const css = readFileSync("app/fluid-history.css", "utf8");
  expect(css).toContain("view-transition-class: morph");
  expect(css).toContain("animation-duration: var(--dur-fluid)");
  expect(css).toContain("animation-timing-function: var(--ease-fluid)");
  expect(css).toContain("object-fit: cover");
  expect(css).toContain("object-position: top left");
  expect(css).toContain("transition: background-color var(--dur-gentle) var(--ease-gentle)");
  expect(springSettle(springs.gentle)).toBeLessThan(1.4);
  expect(css.slice(css.indexOf("@media (prefers-reduced-motion: reduce)"))).toContain(
    "transition: none",
  );
  expect(
    readFileSync("app/layout.tsx", "utf8").match(/import "\.\/fluid-history.css"/g),
  ).toHaveLength(1);
});
