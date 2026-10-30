# Fluid F2 Today handoff — task-48

STATUS: done (implementation, independent review and local gates; supervisor browser verification pending).

SUMMARY:
- Selected-ledger `/` now shows Today, the ledger-local date, monthly instrument, the existing DescribeIt composer, waiting receipts, shared History rows and the monthly reference target.
- Each of the four overview reads uses an existing validated, no-store, scope-fenced reader once per visit. Retry is explicit; there is no Today polling or preview/proposal fan-out.
- Viewer restrictions, exact money strings, phone Net visibility, shaped region states and the existing ledger picker are retained.
- New CSS is isolated in `app/fluid-today.css`; F3 implementation files, backend, globals.css, environment files and Git refs are untouched.
- Legacy browser fixtures now expect Today after singleton-ledger login and account for the added overview reads.

FILES / FILES CHANGED:

| File | Reason |
| --- | --- |
| `frontend/app/page.tsx` | Render Today for the authorized selected ledger; retain the picker and support `?ledgers`. |
| `frontend/app/auth-view.tsx` | Add the Fluid picker styling class without changing picker names or selection behavior. |
| `frontend/app/layout.tsx` | Import Today CSS once and mount receipt-track scope cleanup. |
| `frontend/app/fluid-today.css` | Responsive Today panels, shapes, track final positions, long-money wrapping and picker styling. |
| `frontend/components/ui/top-bar.tsx` | Point both Choose ledger links at `/?ledgers`. |
| `frontend/features/today/today.tsx` | Compose all five regions with existing financial, proposal and History components. |
| `frontend/features/today/use-today-reads.ts` | Mount existing evidence/target read controllers for a Today visit, with their existing cancellation/purge behavior. |
| `frontend/features/today/receipt-card.tsx` | Filter and map receipt stages; render compact cards and existing-review links. |
| `frontend/features/today/receipt-track.tsx` | Remember bounded prior stages, animate scaleX on gentle, cancel and purge on scope change/reduced motion. |
| `frontend/features/reports/use-month-summary.ts` | Add an optional retry dependency; History's no-argument use stays unchanged. |
| `frontend/features/transactions/workspace-history.ts` | Read unfiltered Latest on Today without changing retained History filters. |
| `frontend/features/evidence/use-review-count.ts` | Skip the separate decorative count request on Today. |
| `frontend/app/evidence/page.tsx` | Validate an optional review bundle UUID in the URL. |
| `frontend/features/evidence/evidence-view.tsx` | Open the existing review only for a pending proposal present in the authorized bundle list. |
| `frontend/tests/unit/today.test.tsx` | Region, composer, role, date, read-count, no-store and scope-purge coverage. |
| `frontend/tests/unit/f2-motion-policy.test.tsx` | Guard every F2 runtime file and cover stage mapping/no entrances. |
| `frontend/tests/unit/receipt-track.test.tsx` | Prior-stage remount memory, gentle frames, reduced motion and scope cancellation. |
| `frontend/tests/unit/evidence-review-link.test.tsx` | Valid/invalid/unmatched URL selection, authorized-list gating, close and scope changes. |
| `frontend/tests/unit/home.test.tsx` | Supply the new search-parameter hook fixture. |
| `frontend/tests/unit/monthly-target-security.test.tsx` | Update Home fixture reads/path and include the target-card link. |
| `frontend/tests/unit/motion-csp.test.tsx` | Neutral mock for root track cleanup; existing CSP assertions retained. |
| `frontend/tests/unit/transaction-routes.test.tsx` | Supply the new search-parameter hook fixture. |
| `frontend/tests/unit/ui-foundation.test.tsx` | Update the Choose ledger URL assertion. |
| `frontend/tests/e2e/fluid-today.spec.ts` | New desktop/mobile Today scenarios. |
| `frontend/tests/e2e/auth.spec.ts` | Mock empty Today reads and use the authenticated ledger pill as shell marker. |
| `frontend/tests/e2e/transaction-support.ts` | Default target/bundle fixtures, account-replacement report ownership and Today-to-History setup. |
| `frontend/tests/e2e/proposal-support.ts` | Wait for Today reads before entering History and Receipts. |
| `frontend/tests/e2e/evidence.spec.ts` | Enter History from Today before Receipts; wait for its heading. |
| `frontend/tests/e2e/fluid-foundation.spec.ts` | Expect Today, its undecorated Receipts label, and navigate through History. |
| `frontend/tests/e2e/proposal-review.spec.ts` | Count the Today read plus the Receipts read. |
| `frontend/tests/e2e/shell.spec.ts` | Update landing-page navigation and receipt-read count. |
| `frontend/tests/e2e/targets.spec.ts` | Update landing-page setup; retain target behavior assertions. |
| `frontend/tests/e2e/transactions.spec.ts` | Update singleton landing markers and use the pre-navigation history-read baseline. |
| `docs/validation/fluid-f2.md` | This review, assertion ledger and supervisor handoff. |

LISTED CHANGES:

All line numbers below refer to the original files at F1 `da774ea`, not their new locations. Every changed existing assertion or expected-value/retained-node input is listed. Existing authorization, persistence/privacy, financial precision, overflow and multi-ledger chooser checks are retained.

| Original file and line | Change |
| --- | --- |
| `frontend/tests/unit/ui-foundation.test.tsx:232` (value at 233) | Choose ledger href `/` → `/?ledgers`. |
| `frontend/tests/unit/monthly-target-security.test.tsx:589` | Home Targets href list: two `/targets` entries → three, adding the target card. |
| `frontend/tests/e2e/fluid-foundation.spec.ts:116` | Initial Ledgers-list visibility → Today h1 visibility. |
| `frontend/tests/e2e/fluid-foundation.spec.ts:123` (assertion at 129) | Initial Today nav name `Receipts, 3 to review` → `Receipts`; no separate count read on Today. The later History/Receipts count-chip assertions remain. |
| `frontend/tests/e2e/proposal-review.spec.ts:48` | Bundle-list reads 1 → 2: one on Today, one on Receipts; no fan-out assertions unchanged. |
| `frontend/tests/e2e/shell.spec.ts:199` | Bundle-list reads 1 → 2 for the same two route visits. |
| `frontend/tests/e2e/targets.spec.ts:44` | Initial Ledgers-list visibility → Today h1 visibility. |
| `frontend/tests/e2e/transaction-support.ts:325` | Initial Ledgers-list visibility → Today h1 visibility. |
| `frontend/tests/e2e/transactions.spec.ts:578` | Initial Ledgers-list visibility → Today h1 visibility. |
| `frontend/tests/e2e/transactions.spec.ts:756` | Other-tab authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/transactions.spec.ts:763` | Replacement-ledger text checked in top-bar ledger rather than picker list; expected name unchanged. |
| `frontend/tests/e2e/transactions.spec.ts:767` | Same replacement-ledger text subject change for the original tab. |
| `frontend/tests/e2e/transactions.spec.ts:1061` | Gated History read count: fixed 2 → captured pre-navigation count + 1; still requires exactly one new read. |
| `frontend/tests/e2e/auth.spec.ts:86` | Closed-shell count remains 0; marker becomes top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:88` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:97` | Closed-shell count remains 0; marker becomes top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:123` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:134` | Closed-shell count remains 0; marker becomes top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:149` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:169` | Closed-shell count remains 0; marker becomes top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:187` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:238` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:284` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:298` | Closed-shell count remains 0; marker becomes top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:300` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:332` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:339` | Closed-shell count remains 0; marker becomes top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:341` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:359` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:371` | Closed-shell count remains 0; marker becomes top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:390` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:431` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:454` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:455` | Closed-shell count remains 0; marker becomes top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:460` | Closed-shell count remains 0; marker becomes top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:500` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:503` | Replacement-ledger text: Ledgers list → top-bar ledger; expected name unchanged. |
| `frontend/tests/e2e/auth.spec.ts:507` | Replacement-ledger text: Ledgers list → top-bar ledger; expected name unchanged. |
| `frontend/tests/e2e/auth.spec.ts:525` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:538` | Closed-shell count remains 0; marker becomes top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:544` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:569` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:570` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:571` | Retained DOM-node subject: Ledgers list → top-bar ledger; isConnected checks retained. |
| `frontend/tests/e2e/auth.spec.ts:572` | Retained DOM-node subject: Ledgers list → top-bar ledger; isConnected checks retained. |
| `frontend/tests/e2e/auth.spec.ts:589` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:590` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:596` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:626` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:630` | Authenticated-shell count remains 1; marker becomes top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:649` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:650` | Retained DOM-node subject: Ledgers list → top-bar ledger; isConnected checks retained. |
| `frontend/tests/e2e/auth.spec.ts:659` | Closed-shell count remains 0; marker becomes top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:665` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:674` | Closed-shell count remains 0; marker becomes top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:677` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:691` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:700` | Closed-shell count remains 0; marker becomes top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:702` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |
| `frontend/tests/e2e/auth.spec.ts:711` | Authenticated-shell visibility: Ledgers list → top-bar ledger. |

The retained-node subject changes at auth.spec.ts:571, :572 and :650 also apply to the unchanged `isConnected === true` assertions at :585, :591, :592 and :678. These still verify continuous DOM identity across credential refresh.

Other test/fixture changes (not replacements of existing assertions):
- `auth.spec.ts:20`: mock the four authorized Today read responses with empty synthetic data so authentication tests never reach the real financial backend.
- `transaction-support.ts:148`: add empty target/bundle responses; :154 uses the current synthetic actor for report ownership so account replacement can render Today.
- Initial picker-button clicks now use the visible History link: `evidence.spec.ts:69,226`, `fluid-foundation.spec.ts:219`, `proposal-support.ts:240`, `shell.spec.ts:23,105,237`, `targets.spec.ts:45`, `transaction-support.ts:326`, `transactions.spec.ts:579`. The intentional two-ledger picker test remains unchanged.
- Shared capture/review setup waits for Today skeletons to disappear before count-sensitive navigation. Evidence/review setup also waits for the History heading before resolving Receipts, avoiding Today’s second Receipts link during route transition.
- Search-parameter mocks were added in home, transaction-routes and monthly-target-security unit fixtures. The latter supplies empty evidence and the actual Home pathname.
- Root CSP fixture adds only a neutral ReceiptTrackScope mock. Unused actor imports were removed from migrated browser fixtures.

NEW TESTS:

- `today.test.tsx`: 16 tests covering all read regions' loading/empty/error/full states; viewer restrictions; Chicago October 31 at a November 1 UTC instant; exact base-currency values and other currencies; 3-receipt/5-row caps; shared detail/review links; reference-only target; unfiltered Latest with retained History filters; existing composer pending/error/retry/review; and picker access.
- Request tests require exactly four overview reads plus the two existing workspace reference reads, all `cache: "no-store"`, and no extra calls after advancing two minutes. Retry adds one call only to its failed region. Ledger/session changes purge rendered private values/drafts, abort old signals, reject late replies, issue no new old-ledger calls, and read each new-ledger region once.
- `f2-motion-policy.test.tsx`: 27 cases covering all 14 touched runtime files, 12 stage combinations, visible-at-once content and phone Net CSS.
- `receipt-track.test.tsx`: 3 cases for immediate first render, remembered remount animation using gentle-derived timing, scope purge/cancellation and reduced-motion handling.
- `evidence-review-link.test.tsx`: 5 cases validating the optional URL UUID, matching only the authorized list's pending proposal, consuming close selection and clearing scope-bound selection.
- Mutation proof: temporarily inverted the pending-ID Ready condition; the stage suite failed in 2 cases. Restored the source and reran the suite as part of the green 1,133-test run.

UNIT RESULTS:

- `pnpm install --frozen-lockfile` → passed before implementation; no dependency or lockfile changes.
- `pnpm --filter frontend format:check` → passed.
- `pnpm --filter frontend lint` → passed.
- `NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only PEI_BACKEND_ORIGIN=http://127.0.0.1:8103 pnpm --filter frontend typecheck` → passed.
- `pnpm --filter frontend test` → 72 files, 1,133 tests passed.
- `git diff --check` → passed.
- `pnpm --filter frontend exec playwright test tests/e2e/fluid-today.spec.ts --list --reporter=list` → 26 cases discovered; no browser or server started.
- Assertion/file inventory audit → all 54 changed assertion-start lines documented, plus changed expected-value and retained-node inputs; all 34 changed files listed; no forbidden-scope changes.
- Independent read-only review: runtime findings addressed (prior-stage track memory, failed-but-pending receipt visibility, long Latest amount wrapping); final legacy-fixture review found no blocking findings. Unused fixture imports and an ineffective unused browser cache probe were removed.

E2E TESTS WRITTEN:

`frontend/tests/e2e/fluid-today.spec.ts` contains 13 scenarios / 26 configured desktop-mobile cases:
- All regions, exact one-read counts, no polling, existing receipt review and transaction detail.
- Target-card navigation to Targets on phone.
- Separate loading shapes and no entrance animation.
- Empty ledger and viewer restrictions.
- Four isolated read-error Retry cases, plus the existing composer error/retry/review.
- 34-digit report amounts at 1440, 390 and 320 px; Net stays visible; neither the page nor amount cells overflow. Target/transaction fixtures use their existing API maximum precision.
- Actual prior-stage receipt-track animation after a return visit and zero track motion with reduced motion.
- Picker access and logout purge.

Browser execution and visual acceptance belong to the supervisor under `codex-orchestrator/HANDOFF.md`. After the supervisor prepares the synthetic build/server environment, run:

```sh
NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only PEI_BACKEND_ORIGIN=http://127.0.0.1:8103 pnpm --filter frontend exec playwright test tests/e2e/fluid-today.spec.ts tests/e2e/auth.spec.ts tests/e2e/fluid-foundation.spec.ts tests/e2e/evidence.spec.ts tests/e2e/proposal-review.spec.ts tests/e2e/text-entry.spec.ts tests/e2e/shell.spec.ts tests/e2e/targets.spec.ts tests/e2e/transactions.spec.ts tests/e2e/transaction-evidence.spec.ts tests/e2e/reports.spec.ts
```

Then run the full Playwright suite and visual acceptance before integration. This lead ran no browser, build, remote or backend commands.

DEVIATIONS / QUESTIONS:

- No ADR-worthy product, financial or authorization change.
- `/?ledgers` keeps Choose ledger available while `/` becomes Today; it reuses the original picker and selection behavior.
- Existing review had no direct URL selector. `/evidence?review=<bundle-id>` validates the UUID and opens only a pending proposal already returned in that ledger's authorized list. No unscoped fetch or new endpoint was added.
- Today uses local instances of the existing evidence and target controllers so it can perform just the existing list/current-target reads. This avoids evidence preview polling and does not disturb the retained Targets editor selection/draft.
- The separate navigation review-count request is suppressed on Today to satisfy the request budget; other routes retain it.
- Waiting intentionally filters only the existing first bundle-list page and shows at most three; Latest uses the existing first history page and shows at most five. There is no pagination fan-out.
- Receipt stage memory is bounded to 20 IDs, purged on workspace scope change, and contains only IDs/stages. A failed receipt with a pending proposal remains reviewable without falsely marking its track Ready.
- Browser animation/layout and migrated browser fixtures remain unverified until supervisor execution. No F3 implementation edits; `HistoryGroups` is imported read-only.

REMOTE RESULTS: n/a.

OPEN QUESTIONS: none.

COMMIT MESSAGE: `feat(frontend): add fluid Today overview`

Skipped: browser/build/backend execution and Git writes, as assigned to the supervisor or outside this frontend ticket.
Risk: desktop/mobile rendering and the migrated Playwright cases still require the supervisor's browser run.

- targets.spec.ts:22 openTargets scoped to .desktop-navigation / .account-menu (supervisor; Today target card adds a second Targets link)
