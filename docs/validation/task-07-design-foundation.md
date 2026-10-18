# Task 07 — design foundation and app shell

Presentation-only implementation of `codex-orchestrator/DESIGN_BRIEF.md` §§2–6.
No API, contracts, validation, financial arithmetic, persistence, dependencies,
authorization, or draft lifecycle changes. No Git writes.

## Short plan and outcome

1. Trace auth/layout ownership, displayed Decimal strings and existing selectors.
2. Replace the handwritten palette with the prescribed light/dark tokens, Tailwind
   4 mapping, Geist, shared controls and accessible native dialog/sheet primitives.
3. Centralize desktop/mobile navigation and account actions in `AppShell`; apply
   `Money` to history, detail/allocations, reports and saved targets.
4. Add focused tests, update affected presentation selectors, run local gates and
   obtain one independent review.

Completed. The independent reviewer approved after fixes for label-in-name,
breakpoint assertions, contrast, current-page markers, dialog focus restoration
and long-money containment. No outstanding review findings or ADR-worthy deviation.
Task 08 explicitly owns the transaction detail panel integration and complete
screen restyles; Task 07 provides `Sheet`. Task 09 owns form restyling/copy.

## Files and ownership

- `frontend/app/globals.css`, `app/layout.tsx`: tokens, themes, Tailwind mapping,
  Geist, typography, focus and shared/component styles.
- `frontend/components/ui/`: Button, Field/Input/Select/Textarea, Money/MoneyInput,
  SegmentedControl, ListRow, Card, Tag, Dialog/Sheet, TopBar, TabBar/SideNav,
  EmptyState and InlineNotice. `format-money.ts` formats Decimal text without
  converting its magnitude to a JS number, including signed report aggregates.
- `frontend/components/app-shell.tsx`: shared shell; replaces `app-header.tsx`.
- `frontend/app/auth-view.tsx`, `app/page.tsx`, three feature layouts and
  `features/transactions/page-heading.tsx`: remove repeated navigation, profile
  and ledger subtitles; preserve auth guards, account actions and draft handling.
- `frontend/features/transactions/{history,detail}.tsx`,
  `features/reports/monthly-report.tsx`, `features/targets/monthly-targets.tsx`:
  display exact formatted money; remove the now-inaccurate four-decimal display
  sentence from reports. Editing values and submitted payloads stay exact text.

## Tests and selector changes

| File under `frontend/tests/` | Reason |
| --- | --- |
| `unit/format-money.test.tsx` (new) | Exact trim/pad, zero, grouping, 34-digit totals, inflow sign, negative fractional values, JPY/KWD, locales and invalid input. |
| `unit/ui-foundation.test.tsx` (new) | Labels/descriptions, native refs, unchanged input text, radio selection, shell/account structure, viewer actions, current marker, dialog Escape and focus restoration. |
| `unit/transaction-history.test.tsx` | Formatted exact totals; create action now tested in shell tests. |
| `unit/monthly-report-view.test.tsx` | Formatted signed/currency totals, including zero and large exact values. |
| `unit/monthly-report-security.test.tsx` | Both responsive navigation links exist in jsdom, which does not load CSS. Draft/no-write assertions retained. |
| `unit/monthly-target-security.test.tsx` | Formatted saved amounts and both responsive Targets links; lifecycle/authorization/write assertions retained. |
| `unit/transaction-routes.test.tsx` | Mock the build-time Geist loader for neutral SSR tests. |
| `e2e/auth-support.ts` | `signOutFromAccount` opens Account when the protected-shell Sign out action is collapsed; direct error-state Sign out still works. |
| `e2e/auth.spec.ts`, `backend/auth-backend.spec.ts`, `backend/transactions-backend.spec.ts` | Use the account-menu sign-out helper; auth and payload assertions retained. |
| `e2e/transactions.spec.ts` | History link name, account sign-out, formatted exact amounts and 1024px breakpoint. |
| `e2e/reports.spec.ts` | History link name, signed/formatted totals and 1024px breakpoint. |
| `e2e/targets.spec.ts` | History link name, saved formatted totals and account sign-out. |
| `e2e/shell.spec.ts` | Existing login checks retained; add both themes, 320/768/1024/1440px, overflow, navigation, Account/Escape and sign-out checks. |
| `e2e/zz-baseline-capture.spec.ts` | Existing eight captures retained; add mocked reports/targets and two captures after canceling the void dialog. Existing New transaction selector now resolves inside shell navigation. |

The navigation link's accessible name changes from **Transactions** to **History**
to match its visible label (WCAG Label in Name). The navigation landmark remains
**Transactions**, and page headings, breadcrumbs, form labels, roles and action
names remain. **Account** is a new disclosure containing **Choose ledger** and
**Sign out**. Product h1 and profile copy are removed from authenticated bodies.

## Validation — 2026-10-18

| Check | Result |
| --- | --- |
| `pnpm --filter frontend test` | 655 passed across 37 files; no failed/skipped tests. |
| Synthetic-env `pnpm --filter frontend typecheck` | Passed. |
| `pnpm --filter frontend lint` | Passed. |
| Synthetic-env `pnpm --filter frontend build` | Passed; all existing routes retained. |
| `git diff --check` | Passed. |
| `pnpm --filter frontend exec playwright test --list --reporter=list` | Discovery only: 134 cases in 6 files; no browsers launched. |
| Static text-token contrast check | Nine configured pairs in each theme pass 4.5:1; minimum light 4.57:1, dark 5.78:1. Not a rendered accessibility audit. |

Synthetic build environment:
`NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co`,
`NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only`,
`PEI_BACKEND_ORIGIN=http://127.0.0.1:8103`.

Per HANDOFF, browser runs and screenshot inspection are assigned to the supervisor.
Run from the repository root after the synthetic production build:

```sh
pnpm --filter frontend exec playwright test tests/e2e/shell.spec.ts tests/e2e/auth.spec.ts tests/e2e/transactions.spec.ts tests/e2e/reports.spec.ts tests/e2e/targets.spec.ts
pnpm --filter frontend exec playwright test tests/e2e/zz-baseline-capture.spec.ts --project=desktop-chromium
```

The first command runs both configured viewport projects. Baseline capture has
its own mobile/desktop loops; one Chromium project produces all 20 images without
duplicate overwrites. Backend integration browsers were not executed. No live
provider, physical-device or human acceptance testing was performed.
