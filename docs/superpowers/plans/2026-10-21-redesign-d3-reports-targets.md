# Redesign D3 — Reports and Targets Implementation Plan

> **For agentic workers:** Implement this plan task-by-task; checkbox steps track completion. One implementer, one independent supervisor review (HANDOFF light tier).
> The Codex lead edits this checkout only; Claude supervises and is the only git writer. Replace commit steps with “stop and report the files changed”.

**Goal:** Apply the accepted option-D design to Reports and Targets: a glass MonthSwitcher, the shared month instrument, per-currency ink BarLists and money-in lists, and grouped inline target editing.

**Architecture:** Presentation changes over existing report/target controllers. Reports owns its month in memory, not the URL. All report content comes from its existing monthly response; Targets retains PEI-028 reference-only semantics.

**Tech Stack:** Next.js 16, React 19, Tailwind 4, TypeScript strict, existing native/CSS spring helpers, Vitest and Playwright. No dependencies added; the shipped D2 count-up uses requestAnimationFrame, and GSAP is not installed.

**Spec:** `docs/superpowers/specs/2026-10-20-frontend-redesign-design.md` §§2–3, 5–7, 9. Predecessor: `docs/superpowers/plans/2026-10-21-redesign-d2-history-detail.md`; implementation baseline `3ad9b1c`, branch `codex/redesign-d3-reports-targets`.

## Global Constraints

- Inherit D2's token, typography, light-only, controls-only glass, focus-ring, ≥44px hit-target, exact-money, reduced-motion and behaviour-freeze constraints. Keep D2's spring refinement: `snappy {response: 0.32, dampingFraction: 0.86}`, `gentle {response: 0.5, dampingFraction: 1}`; do not reintroduce the older §3 fixed-duration cap.
- **Feel principles:** Follow [diip3sh/feel](https://github.com/diip3sh/feel) (MIT) using our own code; do not vendor its runtime. Every motion uses `lib/motion.ts` springs. CSS easing comes from `springLinear`, timed duration from `springSettle`, with a “derived from spring” comment. Scroll-linked animations map scroll progress through the spring curve, without a wall-clock duration.
- No `cubic-bezier`, fixed numeric time transitions/animations or `setTimeout`/`setInterval` movement in D3 code. Add the scoped Vitest source guard in Task 6; untouched D1/D2 code is excluded. Reduced motion renders the end state immediately.
- **Scroll techniques used in D3:**
  - **sticky — used:** Reports' MonthSwitcher/control row pins below the phone glass top bar (at the content top on desktop); per-currency titles pin below it. Keep both in normal flow with coordinated offsets and solid currency-title backgrounds; at 320px neither may cover the first category row.
  - **scroll-linked — used:** reuse D2's phone large-title collapse for Reports and Targets over the same first 72px of root scroll, inside `@supports (animation-timeline: scroll())` and `prefers-reduced-motion: no-preference`. No JS scroll listeners. Unsupported/reduced-motion browsers retain the large title and hide the compact copy.
  - **scroll snap + horizontal scroll — used:** reuse D2's phone instrument carousel unchanged; no additional scroll container or gesture.
  - **scroll-triggered — not used:** directional month entry already supplies motion; static BarList fills keep category comparisons immediately readable. No IntersectionObserver or viewport reveal is added. Bar numbers and labels render their final values immediately.
  - **parallax — not used:** preserve the quiet cockpit and avoid motion sensitivity.
- Month-change content enters from the left for Previous and the right for Next using `snappy`; existing BigInt readouts use `gentle`. Keep labels visible throughout; never delay input. No drag or swipe gestures: month swipes would compete with the instrument carousel. Magnetic-stop bottom sheets are a **D4 candidate** for phone receipt review, outside D3.
- **No backend diff, API/schema/controller changes, new dependency or additional network request.** Month navigation substitutes for editing the existing input; it invokes the same single report read. Do not mount `useMonthSummary` on Reports, prefetch adjacent months, fetch transactions for money-in, or fetch reports on Targets.
- Keep cancellation, stale-result rejection, ledger/session purge, no-store requests, error sanitization, cooldowns, draft retention, confirmations and focus restoration unchanged. No financial data in URLs, storage or logs.
- Money labels and category net values remain exact backend decimal strings via `Money`/`formatMoney`; no client totals, currency conversion, target comparison, budget progress, income reclassification or financial float arithmetic.
- Existing accessible names, roles and assertions are frozen except the **Listed changes** below. New tests are additive. Never edit `frontend/tests/e2e/zz-baseline-capture.spec.ts`.
- Scope is this checkout only. Do not touch the concurrent PEI-053 worktree, unrelated staged/untracked files, git state, route layouts or auth configuration. Leads never run `next build`, `make check-frontend` or `make test-e2e` (the latter two invoke a build).

## Reuse map

| Shipped D2 piece | D3 use / History migration |
|---|---|
| `components/ui/instrument-panel.tsx`: `InstrumentPanel`, private `InstrumentReadout`, labelled section and focusable readout `<dl>` | Already the shared component. Reports imports it unchanged. History already imports it at `features/transactions/history.tsx:14` and renders it at `:414`; **no History switch or extraction remains to do**. |
| `features/reports/use-month-summary.ts` + `HistoryMonthSummary` | Keep History's current-ledger-month loading, base-currency selection, zero fallback, unavailable copy and other-currency link unchanged. Reports uses `useMonthlyReport().state.resource.data`, including its selected month and every currency. |
| `lib/motion.ts`: `springs`, `springEase`, `springSettle`, `springLinear`, `countUpMoney` | Reuse the existing count-up through InstrumentPanel, including BigInt interpolation, signed values, cancellation and immediate reduced-motion output. No parallel animation implementation. |
| `globals.css`: `.instrument*`, `.glass`, reduced-transparency fallback and design tokens | Reuse unchanged global instrument/glass rules. Put D3 layout/motion overrides in one delimited D3 block; content stays solid. |
| `components/app-shell.tsx` → TopBar's `compactTitle`; D2 title-collapse keyframes | Extend the existing route mapping to Reports/Targets and reuse the existing keyframes with D3 spring easing. Keep TopBar unchanged, its compact copy `aria-hidden`, and History's mapping/scroll behaviour intact. |
| `monthly-report.tsx`: `CategoryName`, `categoryBarValue`; UI `Money`, `ListRow`, `Card`, `Button`, `Icon` | Keep category metadata rendering in Reports; move the exact bar-scale helper to BarList. Reuse existing primitives for rows/controls, including the `back` icon rotated for Next. |

## Listed changes

Line numbers refer to `3ad9b1c`; paths below are relative to `frontend/`. **11 entries** authorize only the described changes, including the two supporting test edits. All other expectations remain intact.

For summary assertions, locate the panel named `September 2026 USD summary` (or EUR), then its `Net` term's sibling `<dd>`; do not retain obsolete report-summary classes just for tests.

| # | Test file and line(s) | Existing → replacement |
|---|---|---|
| 1 | `tests/unit/monthly-report-view.test.tsx:5` | Import `categoryBarValue` from `components/ui/bar-list`; retain the view import. Scaling assertions at 235–239 stay identical. |
| 2 | `tests/unit/monthly-report-view.test.tsx:72–89` | Add/restore a reduced-motion stub for deterministic immediate instrument text in this view suite; no assertion weakened. Animation is tested separately. |
| 3 | `tests/unit/monthly-report-view.test.tsx:112–115` | `.report-summary` terms `["In", "Out", "Net"]` → named instrument terms `["Money out", "Money in", "Net"]`. This is the sole existing accessible-copy change, including reordered summary terms. |
| 4 | `tests/unit/monthly-report-view.test.tsx:187` | `dd.report-net .money` zero lookup → named USD instrument's Net definition equals `$0.00`. |
| 5 | `tests/unit/monthly-report-view.test.tsx:199` | Old zero selector absent after failure → the USD instrument is absent after failure. |
| 6 | `tests/unit/monthly-report-security.test.tsx:767` | `getByLabelText(/month/i)` → exact `getByLabelText("Month", {exact: true})`; new previous/next labels also contain “month”. Retain all cooldown assertions. |
| 7 | `tests/e2e/reports.spec.ts:48` | USD `.report-summary dd.report-net` → USD instrument's Net definition; assertions at 50–51 unchanged. |
| 8 | `tests/e2e/reports.spec.ts:49` | EUR `.report-summary dd.report-net` → EUR instrument's Net definition; assertions at 52–53 unchanged. |
| 9 | `tests/e2e/reports.spec.ts:113` | `dd.report-net` → USD instrument's Net definition; exact `$0.00` unchanged. |
| 10 | `tests/e2e/reports.spec.ts:121` | Old net definitions absent on failure → no instrument sections in the report. |
| 11 | `tests/e2e/reports.spec.ts:200` | Old net selector filtered by `$0.00` → instrument Net definitions filtered by `$0.00`; stale-zero absence unchanged. |

Preserve `Monthly cash flow`, `Cash flow report`, `<currency> cash flow`, `<currency> category cash flow`, `Report controls`, `Month`, `Refresh`, `Retry`, all status/error text, and all Targets/History names. Category `In`, `Out`, `Net` labels remain with their values when rearranged into lists. New names: `Previous month`, `Next month`, `<Month YYYY> <currency> summary` and `<currency> money in`.

**Additive motion/scroll coverage (no additional changed expectations):** create `tests/unit/d3-motion-policy.test.ts`; append shell-title tests to `tests/unit/ui-foundation.test.tsx` after the existing shell cases at 207–273, and add direction/sticky/reduced-motion cases to the already listed Reports/Targets view and e2e suites. The 11 entries above remain the complete replacement/support list.

## File Structure

Paths are relative to `frontend/`; this is the implementation allowlist, not files to create during planning.

- Create: `components/ui/month-switcher.tsx`, `components/ui/bar-list.tsx`.
- Create: `tests/unit/instrument-panel.test.tsx`, `tests/unit/month-switcher.test.tsx`, `tests/unit/bar-list.test.tsx`, `tests/unit/d3-motion-policy.test.ts`.
- Modify: `features/reports/monthly-report.tsx`, `features/targets/monthly-targets.tsx`, `app/globals.css`; `components/app-shell.tsx` only for compact-title routing and D3 spring CSS properties.
- Modify: `tests/unit/monthly-report-view.test.tsx`, `tests/unit/monthly-report-security.test.tsx` (only listed locator), `tests/unit/monthly-target-security.test.tsx` (add presentation tests using its existing harness).
- Modify: `tests/unit/ui-foundation.test.tsx` (add shell-title cases); `tests/e2e/reports.spec.ts`, `tests/e2e/targets.spec.ts` (Targets additions only).
- Reuse without edits: History, InstrumentPanel, motion helpers, report/target APIs/contracts/controllers/providers, route pages/layouts, `confirmation.tsx`, existing e2e support fixtures and D2 regression tests.

---

### Task 1: Pin the shared instrument contract

**Files:** Create `tests/unit/instrument-panel.test.tsx`; read the existing component, `month-summary.test.tsx` and `motion.test.ts`. **Dependencies:** none.

- [ ] **Step 1: Add focused component tests** for labelled section/readout list, readout order, exact positive/negative/zero and 34-digit values under reduced motion, optional glow class, and cleanup on prop replacement/unmount. Existing `month-summary.test.tsx:104–121` stays unchanged.
- [ ] **Step 2: Run** `pnpm --filter frontend exec vitest run tests/unit/instrument-panel.test.tsx tests/unit/month-summary.test.tsx tests/unit/motion.test.ts`. Expected: PASS against shipped D2 without product edits.
- [ ] **Step 3: Confirm ownership:** the shared panel takes only `label` and `readouts: {label, amount, currency, signed?, tone?: "glow"}[]`, with no provider, month selection or fetch. Stop and report files changed.

### Task 2: MonthSwitcher in the existing Reports flow

**Files:** Create `components/ui/month-switcher.tsx`, `tests/unit/month-switcher.test.tsx`; modify `monthly-report.tsx`, `globals.css`, `monthly-report-view.test.tsx`, and the one listed security-test locator. **Dependencies:** none.

**Interface/behaviour:**
- Controlled `MonthSwitcher({id, value, error, blocked, onChange})`; no store, router or request. `value` is the raw draft month, `blocked` is the existing cooldown. Preserve `id="report-month"`, the labelled native `type="month"` input, `min="0001-01"`, `max="9999-12"`, error ID and ARIA description.
- A `.glass` capsule surrounds Previous, the native editable month/year label and Next. Keep the native input visible and keyboard operable for arbitrary month jumps; no hidden-input overlay or custom picker. Its accessible name stays exactly `Month`.
- Pin the Reports control row in normal flow below the top bar; currency headings stack below the actual row height. If narrow wrapping or an error changes that height, measure with ResizeObserver and a CSS property (layout measurement only, no scroll listener/timer). Use consistent stacking and scroll margins so focused controls/first rows stay visible at 320px; no overflow ancestor may disable sticky.
- Prev/Next are `type="button"`, named `Previous month`/`Next month`, ≥44×44px, usable with Tab then Enter/Space. Use integer year/month stepping with December/January rollover, no timezone-dependent date arithmetic. Do not step outside 0001-01…9999-12; invalid/empty draft disables stepping until repaired in the input.
- Use `aria-disabled` plus guarded handlers for arrows at bounds/invalid input/cooldown, preserving focus. The input remains editable during cooldown as today; it only changes the draft. Native input keys retain their normal behaviour.
- Both input and arrow changes call `updateDraftMonth(value)` then, only when not cooling, `applyMonth()` once. Leave the form submit/error-focus path and Refresh handler intact. Existing controller aborts superseded reads; new loading states hide old totals, invalid input retains the applied report. No month in the URL.

- [ ] **Step 1: Write failing component tests:** previous/next across years, both bounds, malformed/empty value, disabled activation, exact input label/description and controlled change callback. Assert buttons cannot submit the surrounding form.
- [ ] **Step 2: Add view tests:** one request per arrow activation; selected month/response identity; rapid navigation discards late totals; cooldown blocks arrows without replay; manual input and invalid-month focus remain unchanged. Apply listed security locator change only.
- [ ] **Step 3: Run the focused new tests (expect FAIL), implement the component and wire the existing actions, then run** `pnpm --filter frontend exec vitest run tests/unit/month-switcher.test.tsx tests/unit/monthly-report-view.test.tsx tests/unit/monthly-report.test.ts tests/unit/monthly-report-security.test.tsx`. Expected: PASS.
- [ ] **Step 4: Stop and report files changed.**

### Task 3: Exact, directly labelled BarList

**Files:** Create `components/ui/bar-list.tsx`, `tests/unit/bar-list.test.tsx`; modify `globals.css`. Move `categoryBarValue` out of `monthly-report.tsx` and update its existing test import. **Dependencies:** none; integrate in Task 4.

**Interface/behaviour:**
- `BarList({label, currency, items})`, where each item has `{id, label: ReactNode, amount: string, detail?: ReactNode}`. It renders a named `<ul>` with list rows, direct category/amount text and a decorative meter. Reports supplies CategoryName/metadata and the existing category Net as secondary `detail`; UI does not import report-domain modules.
- Amounts are already contract-validated, non-negative strings with exactly four decimals. Reuse `categoryBarValue` unchanged: remove the decimal point and parse `BigInt`; compute the maximum from this currency's **outflow** rows only, then `units * 10000n / maximum`. For maximum zero return zero. Convert only the bounded integer quotient (0…10000) to Number for `<meter min=0 max=10000 value=… aria-hidden="true">`.
- Native meter proportions determine width; style the track `--sunken` and fill `--ink`, including WebKit/Firefox meter selectors. No float conversion of money, percentage-based money computation, inline-width engine or chart library. Tiny nonzero values may have zero visual width after integer truncation; their exact direct labels remain visible.
- Reuse `Money` for labels; keep category names escaped, Inactive/Unclassified tags, original API order and zero-valued rows. No sorting, top-N cutoff, sums or filtering by current category direction. Labels/values carry meaning without colour or hover; bars are static.

- [ ] **Step 1: Write failing tests:** real list semantics/direct labels; stable row order; supplied metadata; one meter per row; largest outflow maps to 10000; zero-only/empty, `0.0001`, unequal values and 34-digit extremes. Keep the old helper assertions unchanged.
- [ ] **Step 2: Run the new test (expect FAIL), move/reuse the helper and implement; run** `pnpm --filter frontend exec vitest run tests/unit/bar-list.test.tsx tests/unit/monthly-report-view.test.tsx`. Expected: PASS. During this task the old report view may import the moved helper until Task 4 replaces its markup.
- [ ] **Step 3: Stop and report files changed.**

### Task 4: Reports instrument, category breakdown and money-in list

**Files:** Modify `monthly-report.tsx`, `globals.css`, `monthly-report-view.test.tsx`, `tests/e2e/reports.spec.ts`. **Dependencies:** Tasks 1–3.

**Behaviour/layout:**
- Retain currency sections/headings in API order. For **each returned currency**, replace the light summary tiles with InstrumentPanel labelled `<Month YYYY> <currency> summary`, derived from `resource.data.month`, not a potentially invalid/unapplied draft. No combined-currency or invented base-currency panel.
- Readouts follow History: Money out = `outflows`; Money in = signed `inflows`; Net = signed `net`, glow only when nonzero and not negative (string checks, no arithmetic). Preserve currency identity and exact values. New results mount the existing count-up; category labels/numbers stay final immediately and no input is delayed.
- Keep request-direction bookkeeping local to the view: compare consecutive valid applied YYYY-MM values (earlier = left, later = right), including manual month jumps; initial load, same-month refresh/retry and scope reset are neutral. Animate only the newly accepted response's non-sticky content with a small translateX toward zero using `springSettle(springs.snappy)`/`springLinear(springs.snappy)`. Keep controls/currency headings stationary, text visible and old totals removed during loading; superseded reads cannot animate or publish. Reduced motion removes the transform immediately, with no timer, exit delay or queued transition.
- Under each instrument place a solid category group headed `Money out`, retaining list name `<currency> category cash flow`, and a solid group headed `Money in`, with list name `<currency> money in`. Use BarList for outflows and `ListRow` + `Money direction="inflow"` for money-in.
- Both lists retain every API category row, including zero amounts, Inactive and Unclassified labels. This deliberately preserves existing information during the split: per-category Out and Net stay in BarList, per-category In moves to money-in. Net is backend-provided secondary text, never recomputed. “Money in” means category cash-flow inflows, not a new transaction list or income-only classification.
- If categories are empty, retain the single `No category allocations in this currency.` message, without two empty lists. Retain existing empty-month vs genuine-zero distinction, separate-currency notice, loading/status, 409/503 handling and retries.
- Desktop ≥1024px: three instrument readouts; category and money-in groups can sit side by side beneath each currency, with `minmax(0, …)` columns. Phone: stack the groups and reuse D2's focusable horizontal instrument snap row. At 320px, controls wrap outside the capsule as needed; labels and 34-digit amounts wrap or scroll within their own bounded region, never truncate or overflow the page. Scope any long-value overrides to Reports so History layout does not change.

- [ ] **Step 1: Add tests before markup changes:** per-currency panel names/order/signs/glow; two-currency bars scale independently; both lists preserve all category values/metadata/net; empty and zero states; no extra requests. Add left/right/neutral entry, rapid-change cancellation and reduced-motion end-state cases; mock ResizeObserver to verify changing control height updates the sticky offset and disconnects on unmount. Apply only Listed changes 2–5 and 7–11 to existing expectations.
- [ ] **Step 2: Implement; run** `pnpm --filter frontend exec vitest run tests/unit/monthly-report-view.test.tsx tests/unit/bar-list.test.tsx tests/unit/instrument-panel.test.tsx tests/unit/monthly-report-security.test.tsx`. Expected: PASS.
- [ ] **Step 3: Extend Reports e2e coverage:** keyboard prev/next + bounds, one-read deltas after the existing History-summary baseline, cooldown/focus, both lists/metadata, directional entry, exact final count-up and immediate reduced-motion values. At 320px and desktop, scroll and assert top-bar/control/title stacking and first-row visibility, including a wrapped error; check phone title collapse/fallback and unchanged horizontal snapping. Preserve existing stale-response, no-persistence, CSP and 320–1440px long-value checks.
- [ ] **Step 4: Stop and report files changed; browser execution is assigned to the supervisor.**

### Task 5: Grouped Targets with the existing inline editor

**Files:** Modify `features/targets/monthly-targets.tsx`, `globals.css`, `tests/unit/monthly-target-security.test.tsx`, `tests/e2e/targets.spec.ts`; extend `components/app-shell.tsx` and `tests/unit/ui-foundation.test.tsx` for both routes' phone titles. **Dependencies:** none; execute after Reports to keep the diff reviewable.

**Behaviour/layout:**
- Reuse the existing Card and inline editor; group selection (Month/Currency/Refresh reference), saved reference (amount/notes/action) and editor fields into solid `--card` rows, radius 22, separators, walnut section styling and footnote labels. Desktop rows ≥60px; phone ≥62px.
- The saved-reference **opener** `Set target` changes to `Button variant="quiet"`. Keep `Edit target` named as today; the editor's submit `Set target`/`Save` remains primary. Preserve every form/region/field name and all current conditional rendering, IDs, refs and event handlers.
- Inline means editing in the same group, not a modal, new route or blur-to-save. Amount/Notes remain controlled by the existing target draft. No multi-month/category-target list or extra reads; “grouped lists” describes layout of the selected reference.
- Preserve amount focus on opening, validation-summary focus, heading focus after acknowledgement/clear, read-only membership, dirty-selection Keep/Discard, clear confirmation, uncertain-write readback/review, draft resumption and cooldown semantics. Zero remains distinct from no target and unknown saved state.
- Desktop aligns fields/actions within the group; phone stacks them in DOM order above existing navigation clearance. Every action remains ≥44×44px, including quiet/clear/discard actions. No spending comparison, difference, target progress, punitive copy or editor animation.
- Extend AppShell's existing compact-title mapping with `Monthly cash flow` for `/reports` and `Monthly targets` for `/targets`; the accessible h1s and TopBar's `Choose ledger` link stay unchanged. Reuse D2 collapse/fade keyframes for these two page titles and compact copies, scoped to phone plus CSS support/non-reduced-motion; supply spring-derived easing without changing History.

- [ ] **Step 1: Add tests to the existing unit harness:** quiet opener versus primary submit, grouped form structure, exact saved zero/large amounts, unchanged opener focus and read-only controls. Add shell tests for both hidden compact titles, the single unchanged h1 and unchanged History mapping. Existing lifecycle/security assertions stay frozen.
- [ ] **Step 2: Run new presentation tests (expect FAIL), restyle the existing markup, then run** `pnpm --filter frontend exec vitest run tests/unit/monthly-target-security.test.tsx tests/unit/monthly-target-controller.test.ts tests/unit/monthly-target-contracts.test.ts tests/unit/monthly-target.test.ts tests/unit/ui-foundation.test.tsx`. Expected: PASS.
- [ ] **Step 3: Add e2e assertions** for quiet opener, inline editor (no dialog until confirmation), keyboard focus, ≥44px actions and absence of comparison UI/report requests while using Targets. Add phone Targets title-collapse tests under default/reduced motion and an unsupported-timeline fallback check. Keep all existing set/edit/clear, uncertain-write and draft-navigation checks unchanged.
- [ ] **Step 4: Stop and report files changed.**

### Task 6: Verification and visual review

- [ ] **Step 0: Add/run the scoped motion guard** in `tests/unit/d3-motion-policy.test.ts`, using the existing Node readFileSync/Vitest pattern. Scan the D3 runtime allowlist: `month-switcher.tsx`, `bar-list.tsx`, `monthly-report.tsx`, `monthly-targets.tsx`, `components/app-shell.tsx`, and only the explicitly delimited D3 block in `globals.css`. Require unique markers; all D3 CSS additions/overrides belong inside them. Exclude test fixtures, untouched D1/D2 CSS, `lib/motion.ts` and InstrumentPanel; never scan the whole repository.
  Reject executable `cubic-bezier`, numeric time literals in transition/animation duration/delay declarations (milliseconds or seconds), numeric JS animation duration/delay literals, and `setTimeout`/`setInterval` in this motion scope. Existing requestAnimationFrame focus work is not movement. Test the guard itself with forbidden snippets and allowed spring-derived values; assert the D3 CSS contains support/reduced-motion gates. Run `pnpm --filter frontend exec vitest run tests/unit/d3-motion-policy.test.ts`. Expected: PASS; no new runtime dependency.
- [ ] **Step 1 (lead): Run the non-build frontend gates** after focused tests pass: `pnpm --filter frontend format:check`, `pnpm --filter frontend lint`, `pnpm --filter frontend typecheck`, `pnpm --filter frontend test`. Format touched files only if needed; no repository-wide format rewrite. Expected: PASS. Do not invoke either build-containing Make target.
- [ ] **Step 2 (supervisor): Build once with the established synthetic test environment**, then run `pnpm --filter frontend test:e2e tests/e2e/reports.spec.ts tests/e2e/targets.spec.ts tests/e2e/transactions.spec.ts --project=desktop-chromium --project=mobile-chromium`. These cover the redesigned flows plus unchanged History/instrument regression. Expected: PASS; no edits to baseline capture fixtures. Browser launch is unavailable to the lead per HANDOFF; report command/results separately.
- [ ] **Step 3 (supervisor): Review screenshots** at 1440×900, 390×844 and 320×640: two-currency Reports, long values/category names, empty/zero/error reports, Targets absent/saved/edit/error/uncertain states, and unchanged History. Also capture scrolled Reports/Targets: pinned capsule and currency title, unobscured first row at 320px, compact phone titles and direction of month entry. Check immediate final bar labels, no page overflow, readable instrument text, keyboard-visible focus and ≥44px control boxes; then rebuild the demo with the real environment.
- [ ] **Step 4: Verify reduced preferences:** exercise default/reduced motion for instrument mount and both month directions; reduced output is exact immediately, transforms are at their end state and cancellation leaves no old figures. Verify Reports/Targets keep the large title and hide the compact copy under reduced motion or unsupported scroll timelines. Check `.glass` solid fallback under reduced transparency; content never becomes glass. Bar fills remain static with final numbers on first paint.
- [ ] **Step 5: Independent supervisor review:** inspect reuse, module ownership, readability, bounded O(categories) rendering, absence of duplicate requests, financial strings and all affected callers/tests. Confirm only the 11 listed expectation/support replacements occurred alongside the documented additive motion tests, verify no new drag/swipe/scroll listeners or movement timers, report real deviations, and verify no backend diff. Do not claim a whole-repository audit.
- [ ] **Step 6: Handoff** results as pass/fail/unavailable with files changed, Listed changes and unresolved risks. Proposed supervisor commit: `feat(frontend): redesign Reports and Targets (D3)`. The lead performs no git writes.

## Questions for the user

None. The existing behaviour and accepted D2 constraints resolve the implementation choices; no additional product decision is required.
