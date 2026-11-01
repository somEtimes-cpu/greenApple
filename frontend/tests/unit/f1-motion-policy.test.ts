import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { violations } from "../motion-policy";

const runtime = [
  "app/learned/layout.tsx",
  "app/learned/page.tsx",
  "app/learned/learned.css",
  "features/learned/api.ts",
  "features/learned/contracts.ts",
  "features/learned/session.tsx",
  "features/learned/page-data.ts",
  "features/learned/controls.tsx",
  "features/learned/rules.tsx",
  "features/learned/mappings.tsx",
  "features/learned/merchants.tsx",
  "app/reimbursements/layout.tsx",
  "app/reimbursements/page.tsx",
  "app/reimbursements/[id]/page.tsx",
  "features/reimbursements/api.ts",
  "features/reimbursements/contracts.ts",
  "features/reimbursements/session.tsx",
  "features/reimbursements/list.tsx",
  "features/reimbursements/detail.tsx",
  "features/reimbursements/editor.tsx",
  "features/reimbursements/figures.tsx",
  "features/reimbursements/members.tsx",
  "features/reimbursements/transaction-picker.tsx",
  "features/reimbursements/add-to-claim.tsx",
  "app/layout.tsx",
  "app/auth-view.tsx",
  "app/globals.css",
  "lib/motion.ts",
  "lib/navigation-transition.tsx",
  "components/app-shell.tsx",
  "components/icon.tsx",
  "components/ui/navigation.tsx",
  "components/ui/top-bar.tsx",
  "components/ui/instrument-panel.tsx",
  "components/ui/rolling-money.tsx",
  "components/ui/rolling-money-scope.tsx",
  "features/transactions/history.tsx",
  "features/reports/monthly-report.tsx",
  "features/transactions/transaction-form.tsx",
  "features/transactions/allocation-editor.tsx",
  "features/targets/monthly-targets.tsx",
  "features/evidence/transaction-evidence.tsx",
  "features/evidence/evidence-view.tsx",
];

function guardedSource(file: string, source: string) {
  // The user-required route watchdog releases a stalled snapshot; it does not time motion.
  return file === "lib/navigation-transition.tsx"
    ? source.replace("setTimeout(release, 1500)", "navigationCommitWatchdog()")
    : source;
}

test.each(runtime)(
  "F1 guards all touched runtime code, including the entire stylesheet: %s",
  (file) => {
    const source = readFileSync(file, "utf8");
    expect(violations(guardedSource(file, source))).toEqual([]);
    expect(source).not.toMatch(
      /Geist_Mono|font-geist-mono|font-mono|monospace|text-transform:\s*uppercase| · /,
    );
  },
);

test("native page transitions use data-nav while their coordinator persists above the pages", () => {
  const shell = readFileSync("components/app-shell.tsx", "utf8");
  const css = readFileSync("app/globals.css", "utf8");
  expect(shell).not.toContain("ViewTransition");
  expect(css).toMatch(/\.app-content\s*\{\s*view-transition-name: page;/);
  for (const direction of ["forward", "back"])
    for (const phase of ["old", "new"])
      expect(css).toContain(`html[data-nav="${direction}"]::view-transition-${phase}(page)`);
  expect(readFileSync("app/layout.tsx", "utf8")).toContain("<NavigationTransitionProvider>");
});

test("only the exact navigation watchdog is exempt from the movement timer guard", () => {
  const file = "lib/navigation-transition.tsx";
  const watchdog = "setTimeout(release, 1500)";
  expect(violations(guardedSource(file, watchdog))).toEqual([]);
  for (const source of [watchdog + watchdog, "setTimeout(move, 1500)", "setTimeout(release, 1600)"])
    expect(violations(guardedSource(file, source))).toHaveLength(1);
  expect(violations(guardedSource("lib/motion.ts", watchdog))).toHaveLength(1);
});

test("transition overlay passes clicks through and reduced motion removes slides and delays", () => {
  const css = readFileSync("app/globals.css", "utf8");
  expect(css).toMatch(/::view-transition\s*\{\s*pointer-events: none/);
  const reduced = css.slice(css.lastIndexOf("@media (prefers-reduced-motion: reduce)"));
  for (const selector of [
    "::view-transition-group(*)",
    "::view-transition-old(*)",
    "::view-transition-new(*)",
  ])
    expect(reduced).toContain(selector);
  expect(reduced).toContain("animation-duration: var(--dur-none) !important");
  expect(reduced).toContain("animation-delay: var(--dur-none) !important");
  expect(reduced).toContain("transform: none !important");
});
