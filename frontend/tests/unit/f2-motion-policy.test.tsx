import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { violations } from "../motion-policy";
import { ReceiptCard, receiptStage } from "../../features/today/receipt-card";
import type { EvidenceSummary } from "../../features/evidence/contracts";
import { renderToStaticMarkup } from "react-dom/server";
import { list, user } from "./evidence-support";

const runtime = [
  "app/page.tsx",
  "app/layout.tsx",
  "app/auth-view.tsx",
  "app/evidence/page.tsx",
  "app/fluid-today.css",
  "components/ui/top-bar.tsx",
  "features/today/today.tsx",
  "features/today/use-today-reads.ts",
  "features/today/receipt-card.tsx",
  "features/evidence/receipt-track.tsx",
  "features/reports/use-month-summary.ts",
  "features/evidence/use-review-count.ts",
  "features/evidence/evidence-view.tsx",
  "features/transactions/workspace-history.ts",
];
test.each(runtime)("F2 guards every touched runtime file: %s", (file) => {
  expect(violations(readFileSync(file, "utf8"))).toEqual([]);
});

test.each<[EvidenceSummary["status"], string | null, number | null]>([
  ["uploaded", null, null],
  ["queued", null, 1],
  ["preprocessing", null, 1],
  ["extracting", null, 1],
  ["interpreting", null, 2],
  ["review_required", null, null],
  ["review_required", user.id, 3],
  ["ready", null, null],
  ["saved", null, null],
  ["failed", null, null],
  ["failed", user.id, null],
  ["queued", user.id, 1],
])("authoritative stage %s with pending=%s maps to %s", (status, pending_proposal_id, stage) => {
  const bundle = { ...list.items[0], status, pending_proposal_id };
  expect(receiptStage(bundle)).toBe(stage);
  const html = renderToStaticMarkup(<ReceiptCard bundle={bundle} />);
  if (stage === null && !pending_proposal_id) expect(html).toBe("");
  else {
    expect(html).toContain(`data-stage="${stage ?? 0}"`);
    expect(html.includes(">Check it</a>")).toBe(!!pending_proposal_id);
    for (const label of ["Reading", "Sorting", "Ready"]) expect(html).toContain(label);
  }
});

test("regions have no entrance animation; tracks transition only scaleX on gentle and resolve reduced motion", () => {
  const css = readFileSync("app/fluid-today.css", "utf8");
  expect(css).not.toMatch(/animation\s*:|@keyframes|@starting-style/);
  // Today reuses the receipts stage track, so its fill steps live with the receipts styles.
  const track = readFileSync("app/fluid-receipts.css", "utf8");
  for (const value of ["0.333333", "0.666667", "1"])
    expect(track).toContain(`transform: scaleX(${value})`);
  expect(css).toMatch(/\.today-instrument \.instrument-readout:last-child\s*\{\s*display: block;/);
});
