import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { violations } from "../motion-policy";

const runtime = [
  "app/layout.tsx",
  "app/fluid-receipts.css",
  "features/evidence/controller.ts",
  "features/evidence/evidence-view.tsx",
  "features/evidence/receipt-list.tsx",
  "features/evidence/receipt-motion.ts",
  "features/evidence/receipt-track.tsx",
  "features/proposals/describe-it.tsx",
  "features/proposals/proposal-review.tsx",
  "features/today/receipt-card.tsx",
  "features/transactions/history-motion.ts",
];
test.each(runtime)("F4 motion policy covers %s", (file) => {
  const source = readFileSync(file, "utf8");
  expect(violations(source)).toEqual([]);
  expect(source).not.toMatch(/style=\{|view-transition-name\s*:/);
});
test("receipt CSS is imported once and keeps zero/unknown stages empty and reduced motion instant", () => {
  expect(
    readFileSync("app/layout.tsx", "utf8").match(/import "\.\/fluid-receipts.css"/g),
  ).toHaveLength(1);
  const css = readFileSync("app/fluid-receipts.css", "utf8");
  expect(css).toContain("view-transition-class: morph");
  expect(css).toContain("transform: scaleX(0)");
  expect(css.slice(css.indexOf("@media (prefers-reduced-motion: reduce)"))).toContain(
    "transition: none",
  );
});
