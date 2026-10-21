# Redesign D2 — History, Detail and Entry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> In this repo a Codex lead implements and Claude (supervisor) reviews and is the only git writer: replace every "commit" step with "stop and report the files changed".

**Goal:** Bring the History, transaction detail and create/edit screens to the accepted option-D design. This covers:
- the dark instrument summary;
- sticky day sections and a collapsing large title;
- a desktop split view with a glass detail panel;
- spring-based motion shared with the future SwiftUI app.

**Architecture:**
- Presentation plus one read-only summary request.
- History gains a month summary using the existing monthly-report endpoint, through a small scope-safe hook.
- The desktop detail route reuses already-loaded history state to show a split view, without new requests.
- Motion comes from spring tokens in `lib/motion.ts`, exported to CSS `linear()` and GSAP. The same `response`/`dampingFraction` numbers can later be used with SwiftUI `.spring()`.

**Tech Stack:** Next.js 16, React 19, Tailwind 4, TypeScript strict, GSAP 3.15.0 (core + Flip, standard no-charge licence), Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-10-20-frontend-redesign-design.md`. The D1 foundation (`87fbdbe`) is in place. Mockup row D: `D-History.dc.html`, `D-Phone.dc.html`.

## Global Constraints

- All D1 constraints still hold: tokens, system font, glass only on controls, focus ring, ≥ 44px targets, light only, no backend diff.
- **Motion = springs, not hand-picked durations.**
  - Tokens: `snappy {response: 0.32, dampingFraction: 0.86}` (panels, selection) and `gentle {response: 0.5, dampingFraction: 1}` (count-up, list settle).
  - Any CSS duration is computed from the spring's settle time and commented as derived.
  - `prefers-reduced-motion: reduce` jumps to the end state.
- **Money is never float maths, including animation.** Count-up interpolates integer minor units with `BigInt` and renders every frame through the existing `formatMoney`. The final frame is exactly the API's decimal string.
- **Scroll techniques used in D2:**
  - **sticky:** day section headers, mobile save bar;
  - **scroll-linked:** a phone large title collapsing into the glass top bar, using CSS scroll-driven animation inside `@supports (animation-timeline: scroll())`, no JS scroll listeners, off under reduced motion;
  - **scroll snap + horizontal scroll:** phone instrument readouts.
  
  Not used: parallax, and scroll-triggered reveals of list rows (they delay reading money).
- No new network request except the History month summary (`GET …/reports/monthly?month=<current ledger month>`, `cache: "no-store"`). The detail split view never triggers a history request.
- Existing behaviour is frozen: stores and controllers, draft, void, focus-on-route-change, cooldowns, session purge, money formatting and every accessible name, except the listed changes. Never edit `frontend/tests/e2e/zz-baseline-capture.spec.ts`.
- Spec refinements (approved with this plan):
  - Create/Edit stays a full page on desktop (not a slide-over), to keep draft and navigation behaviour unchanged.
  - The All/Out/In segmented control is deferred: the direction filter stays in the filter panel, because quick-apply tabs would change filter semantics.
  - The "to review" readout arrives in D4.

## Review Focus

1. **Ledger switch or sign-out during the summary request:** a late response must never render. Pinned by Task 2's unit test (abort plus a post-await check).
2. **Summary failure:** History still renders with a quiet "Summary unavailable". Pinned by Task 2's Playwright test.
3. **Count-up exactness:** the final text equals the exact formatted decimal for large values like `9999999999.99`, with no float drift, and reduced motion shows it immediately. Pinned by Task 1's unit tests.
4. **Desktop direct visit to `/transactions/<id>`:** no history request is made, and the panel shows alone. Esc and Close return to `/transactions`, with focus on the originating row. Pinned by Task 4's Playwright tests.
5. **Phone at 320px:** the instrument carousel snaps without page overflow, and sticky headers sit below the glass top bar without hiding the first row. Pinned by Task 3's Playwright test and Task 6's screenshots.

---

### Task 1: Motion tokens, GSAP and exact count-up

**Files:**
- Modify: `frontend/package.json` and `pnpm-lock.yaml` (add `gsap` `3.15.0` exact)
- Create: `frontend/lib/motion.ts`, `frontend/tests/unit/motion.test.ts`

**Interfaces:**
- Produces:
  - `type Spring = { response: number; dampingFraction: number }`
  - `springs: { snappy: Spring; gentle: Spring }`
  - `springEase(spring: Spring): (progress: number) => number`: a normalised damped-spring step response, so `ease(0) === 0` and `ease(1) === 1`.
  - `springSettle(spring: Spring): number`: seconds until the step response stays within 0.1% of the target.
  - `springLinear(spring: Spring, samples = 32): string`: a CSS `linear(...)` easing.
  - `prefersReducedMotion(): boolean` (SSR-safe `false`).
  - `countUpMoney(element: HTMLElement, amount: string, currency: string): () => void`. It animates text from zero to `formatMoney(amount, currency)` over `springSettle(springs.gentle)`, interpolating `BigInt` minor units. Under reduced motion it sets the final text at once. It returns a cancel function.

- [ ] **Step 1: Write the failing tests** in `motion.test.ts`:
  - `springEase(springs.snappy)(0) === 0`, and `|ease(1) - 1| < 1e-3`;
  - `springEase(springs.gentle)` is non-decreasing over 50 samples (critically damped);
  - `springLinear(springs.snappy)` matches `/^linear\(0(, [0-9.]+)+, 1\)$/`;
  - `springSettle(springs.snappy)` is between `0.2` and `0.8`;
  - with fake timers and `requestAnimationFrame` stubbed, `countUpMoney(el, "9999999999.99", "USD")` ends with `el.textContent === formatMoney("9999999999.99", "USD")`;
  - with `matchMedia` reporting reduce, the final text is set synchronously;
  - calling the cancel function leaves the exact final text.
- [ ] **Step 2: Run and confirm they fail.**
  - Run: `pnpm --filter frontend exec vitest run tests/unit/motion.test.ts`
  - Expected: FAIL.
- [ ] **Step 3: Implement** with the closed-form spring: `ω = 2π / response`, `ζ = dampingFraction`, under- and critically-damped branches. No GSAP import in `motion.ts` except as a type; GSAP takes `springEase(...)` as its `ease`.
- [ ] **Step 4: Run** `pnpm --filter frontend test`. Expected: PASS.
- [ ] **Step 5: Stop and report the files changed.**

### Task 2: Month summary hook and InstrumentPanel

**Files:**
- Create: `frontend/features/reports/use-month-summary.ts`, `frontend/components/ui/instrument-panel.tsx`, `frontend/tests/unit/month-summary.test.tsx`
- Modify: `frontend/app/globals.css` (`.instrument*`), `frontend/tests/e2e/transaction-support.ts` (`financialResources` serves a monthly report for the actor ledger; a control `reportStatus` lets tests force 500)
- Test: `frontend/tests/e2e/transactions.spec.ts` (add 2 tests)

**Interfaces:**
- Consumes: `loadMonthlyReport`, `monthForLedger`, `formatMoney`, `useAuth().request`, `useWorkspaceScope()`, `countUpMoney`.
- Produces:
  - `useMonthSummary(): { tag: "loading" } | { tag: "unavailable" } | { tag: "ready"; month: MonthString; currency: CurrencyReport | null; otherCurrencies: number }`.
    - It picks the report entry whose `currency` equals the ledger default currency.
    - It aborts on scope change or unmount, ignores results after `signal.aborted`, and rechecks the scope owner after the await.
  - `InstrumentPanel({ label, readouts }: { label: string; readouts: { label: string; amount: string; currency: string; tone?: "glow"; signed?: boolean }[] })`.
    - It renders `<section aria-label={label} className="instrument">`.
    - Each figure is real text, counted up once on mount with `countUpMoney`.
    - Readout labels are uppercase Geist Mono 11px `--instrument-label`.
    - Desktop: a 3-column grid. Phone: a horizontal `scroll-snap-type: x mandatory` row showing about two readouts, with `scroll-snap-align: start` and keyboard-scrollable `tabIndex={0}` plus `aria-label`.

- [ ] **Step 1: Write the failing unit tests** in `month-summary.test.tsx`, with a mocked `request`:
  1. It resolves to `ready`, with USD chosen from `[EUR, USD]` and `otherCurrencies === 1`.
  2. If the ledger scope changes before the response resolves, the late response never moves the state to `ready` for the old ledger.
  3. A rejected request gives `unavailable`.
  4. `InstrumentPanel` renders a section named "October summary" with exact final texts `$2,184.20`, `+$4,539.90` and `+$2,355.70` under reduced motion.
- [ ] **Step 2: Add the Playwright tests:**
  - "History shows the month summary from the report": exact readouts on desktop and phone.
  - "History survives an unavailable summary": `reportStatus = 500`, the list rows are visible, and "Summary unavailable" is visible.
- [ ] **Step 3: Run the unit tests and confirm they fail.** Expected: FAIL.
- [ ] **Step 4: Implement**, then place the panel under the History large title.
  - Readouts: "Money out" (outflows), "Money in" (inflows, signed `+`) and "Net" (signed, `tone: "glow"` when positive).
  - Panel label: `"<Month> summary"`.
  - When `otherCurrencies > 0`, add a caption link "+N other currencies" to `/reports`.
- [ ] **Step 5: Run** `pnpm --filter frontend test`. Expected: PASS.
- [ ] **Step 6: Stop and report the files changed.**

### Task 3: History list — grouped rows, sticky sections, collapsing title, settle motion

**Files:**
- Modify: `frontend/features/transactions/history.tsx`: extract the presentational `HistoryGroups` into `frontend/features/transactions/history-groups.tsx`.
- Modify: `frontend/app/globals.css`, `frontend/components/ui/top-bar.tsx` (a compact title slot `.top-bar-compact-title`, `aria-hidden="true"` because the page `<h1>` stays the accessible title)
- Test: `frontend/tests/unit/transaction-history.test.tsx` (new `HistoryGroups` tests), `frontend/tests/e2e/transactions.spec.ts` (add 1 test)

**Interfaces:**
- Produces: `HistoryGroups({ rows, timezone, selectedId }: { rows: TransactionSummary[]; timezone: string; selectedId?: string })`.
  - A pure component: no hooks that load data.
  - Day groups use the existing `dayLabel`; section titles are 15/600 `--walnut`, `position: sticky` below the top bar.
  - Each row is a `Link` to `/transactions/<id>` containing a monogram (first letter of counterparty, `aria-hidden`), the merchant, a meta line (categories · payment method, as today), and the amount via `Money`.
  - `selectedId` sets `aria-current="true"` and a `--leaf-soft` tint.

**Behaviour:**
- The filter panel keeps its fields and semantics, restyled as a `--card` grouped container. On phone it stays behind the existing Filter control.
- **Settle motion:** when rows are appended (Load more) or replaced (applied filter), use GSAP Flip with `springEase(springs.gentle)` on the row list. Skip under reduced motion. Never animate on the first render.
- **Collapsing title (phone, < 1024px only):** inside `@supports (animation-timeline: scroll())` and `@media (prefers-reduced-motion: no-preference)`, the page `<h1>` scales and fades out, and `.top-bar-compact-title` fades in over the first 72px of root scroll. Without support or with reduced motion, the large title stays and the compact title stays hidden.

- [ ] **Step 1: Write the failing unit tests:**
  - `HistoryGroups` renders day titles and row links with the expected hrefs;
  - `selectedId` marks exactly one row `aria-current`;
  - rendering it does not call the workspace `loadHistory` (render it without a provider).
- [ ] **Step 2: Add the Playwright test** "phone History keeps sticky day titles below the glass bar and collapses the large title on scroll" (mobile only):
  - after `window.scrollTo(0, 400)`, the first visible day title's top ≥ the top bar's bottom;
  - `.top-bar-compact-title` has opacity > 0.5;
  - with `emulateMedia({ reducedMotion: "reduce" })` and a reload, `.top-bar-compact-title` opacity is 0 after scrolling.
- [ ] **Step 3: Run the unit tests and confirm they fail.** Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run** `pnpm --filter frontend test`. Expected: PASS.
- [ ] **Step 6: Stop and report the files changed.**

### Task 4: Desktop split view and glass detail panel

**Files:**
- Create: `frontend/components/ui/slide-over.tsx`
- Modify: `frontend/features/transactions/detail.tsx` (restyle; section heading "Evidence" → "Receipts"), `frontend/app/transactions/layout.tsx` (split view)
- Test: `frontend/tests/unit/transaction-detail.test.tsx`, `frontend/tests/e2e/transactions.spec.ts` (add 2 tests)
- Listed test changes: transaction-detail "Evidence" heading → "Receipts" in `tests/unit/transaction-evidence-view.test.tsx:73,120` and any e2e locator naming that heading. List each.

**Interfaces:**
- Consumes: `HistoryGroups` (Task 3), `springLinear(springs.snappy)`, `Chip`, `Button`.
- Produces: `SlideOver({ label, closeHref, children }: { label: string; closeHref: string; children: ReactNode })`.
  - It renders `<section role="region" aria-label={label} className="slide-over glass glass-strong">` with a Close link (`aria-label="Close detail"`, href `closeHref`).
  - It enters with `transform`/`opacity` using `springLinear`, with a duration derived from `springSettle`.
  - Esc, while focus is inside it, navigates to `closeHref`.

**Behaviour:**
- At ≥ 1100px, on `/transactions/<id>`:
  - When the workspace history is `ready`, the layout renders `HistoryGroups` (left, `selectedId=id`) beside the detail inside `SlideOver` (right, 412px, floating with a 12px inset; the list's right padding keeps amounts uncovered).
  - When history isn't ready (a direct visit), only the panel renders, centred, at 560px max.
  - **No history request is triggered by this view.**
- After closing, focus returns to the row link for that id (store the id in `sessionStorage` key `pei:return-focus`, read once on History mount, wrapped in try/catch).
- The phone detail stays a full page, restyled the same way.
- **Detail content:**
  - a monogram;
  - the hero amount at 40/700 via `Money`;
  - the merchant;
  - the date (and time when exact);
  - a facts grouped list (Kind, Payment method, Currency, Notes);
  - Allocations with `Chip` "Balanced" when sums match (reuse the existing balanced flag, no new arithmetic);
  - the receipt section;
  - `Edit` as `variant="primary"`;
  - "Void transaction" as `variant="danger"`.
  
  All existing labels and roles are kept.

- [ ] **Step 1: Write the failing unit tests:**
  - `SlideOver` renders a named region with a Close link to `closeHref`;
  - Escape inside it calls the router push to `closeHref` (mock `next/navigation`);
  - detail renders the "Receipts" heading.
- [ ] **Step 2: Add the Playwright tests** (desktop):
  1. Open History, click a row: the URL is `/transactions/<id>`, the list is still visible with that row `aria-current`, and a region "Transaction detail" is visible. Press Escape: the URL is `/transactions` and that row link is focused.
  2. Direct `page.goto('/transactions/<id>')`: the region is visible, `HistoryGroups` is absent, and the request log shows no `/transactions?` list request.
- [ ] **Step 3: Run the unit tests and confirm they fail.** Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run** `pnpm --filter frontend test`. Expected: PASS.
- [ ] **Step 6: Stop and report the files changed.**

### Task 5: Create/Edit restyle and ledger-select rows

**Files:**
- Modify: `frontend/features/transactions/transaction-form.tsx`, `frontend/features/transactions/allocation-editor.tsx` (classes and markup only), `frontend/app/auth-view.tsx` (ledger rows), `frontend/app/globals.css`
- Test: `frontend/tests/unit/transaction-form.test.tsx`, `frontend/tests/unit/auth-view.test.tsx` (add tests)

**Behaviour:**
- **Form:** grouped-list rows on `--card`. Direction is a `SegmentedControl` styled like the mockup (track `rgba(30,27,22,.07)`, selected `--card` pill). Hero `MoneyInput` at 34/700. Field labels are footnote `--ink-muted`.
- **Allocation balance:** the existing line, with `Chip` "Balanced" when balanced.
- **Save bar:** on phone, a sticky bottom bar (glass) with `Save` as `variant="primary"` and quiet Discard. On desktop, the actions sit inline at the end.
- **Ledger select:** each ledger row is a single full-width button named exactly as today ("Open ledger: X"), showing the name (17/600) and the meta line, with a chevron. The whole row is the 44px+ target.

- [ ] **Step 1: Write the failing tests:**
  - the Save button has class `ui-button-primary`;
  - the ledger row button contains the meta text and is the only button per ledger.
- [ ] **Step 2: Run and confirm they fail.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pnpm --filter frontend test`. Expected: PASS.
- [ ] **Step 5: Stop and report the files changed.**

### Task 6: Verification and visual review

- [ ] **Step 1: Run the frontend gates.**
  - Run: `pnpm --filter frontend format && pnpm --filter frontend format:check && pnpm --filter frontend lint && pnpm --filter frontend typecheck && pnpm --filter frontend test && make check-frontend`
  - Expected: all pass.
- [ ] **Step 2 (supervisor): Run Playwright** after a synthetic-env build, with the full suite on desktop and mobile. Expected: all pass, and the only changed expectations are the listed ones.
- [ ] **Step 3 (supervisor): Screenshot review against mockup row D**, at 1440×900, 390×844 and 320×640.
  - Screens: History with the instrument panel, the split-view detail, the direct detail, a phone History scrolled, create, edit with a split, and ledger select.
  - Then rebuild the demo with the real env.
- [ ] **Step 4: Report** in the HANDOFF format, with `LISTED TEST CHANGES` and the commit message `feat(frontend): redesign History, detail and entry (D2)`.
