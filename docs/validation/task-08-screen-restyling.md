# Task 08 — History, Detail, Reports, Targets and authentication presentation

Date: 2026-10-18. Light tier: one implementer and an independent read-only review.

## Scope and short plan

1. Trace the existing workspace reads, cursor/filter ownership, detail/void lifecycle,
   report contracts, target controller and shared Task 07 components.
2. Restyle the requested screens with those components and tokens. Keep API
   contracts, backend financial rules, form behavior and dependencies intact.
3. Add focused regressions for signed zero, appending and its races, responsive
   panels/filters, and focus restoration. Update affected presentation selectors.
4. Run frontend gates and independent review. Supply supervisor browser commands.

Implemented:

- History uses day groups in the ledger timezone, one responsive ListRow list,
  exact Money, non-default Tags, native date controls, removable filter chips,
  a compact desktop filter bar and mobile Sheet. Empty history offers New
  transaction; viewer controls remain read-only. Refresh lives in the TopBar.
- Load more uses the same 50-row cursor request. It appends and deduplicates
  overlapping IDs, keeps existing rows and its focused control mounted while
  loading, and preserves rows on a retryable append failure. Shared cooldown,
  cancellation and scope/filter ownership checks also cover appended reads.
  Refresh and applied filter changes reset to newest. Existing next/previous
  workspace actions retain their original page semantics for callers/tests.
  An exhausted Load more stays aria-disabled after an append to retain focus.
- Detail has a hero amount, local date/time, definition list and allocation
  mini-list. Edit is secondary and Void is quiet danger at the bottom. Desktop
  History links open the existing Sheet; mobile links and direct routes render
  standalone Detail. Modified clicks still use the link's real standalone URL.
  Closing a panel cancels its detail/void ownership. Nested confirmation and
  panel closing restore focus to the correct surface after void refreshes rows.
- Reports keep the explicit native month selector/apply behavior. Each currency
  has In/Out/Net tiles and one directly labeled category-bar list. The bar ratio
  uses bounded integer scaling only; all authoritative amounts remain API text.
  Zero is unsigned through formatMoney, including Net and inflows. Only multiple
  currencies show the quiet currency-separation line.
- Targets retain the existing inline ledger/month/currency editor, with a quiet
  Set target action for absence, shorter labels and the saved value as a ListRow.
  Zero, absence, uncertainty/readback, confirmation and viewer rules are intact.
- Login is a centered Card; ledger selection is a short Card list. Shared shell
  fixes fill the sidebar column, balance four mobile slots, keep Tags unwrapped
  and hide the skip link until focused at the page top. Invariant copy is removed
  from these screens and their shared draft notices; actionable warnings remain.

## Scope conflicts and proposed ADR

The user was asked about the target mismatch during implementation; no answer was
received before this handoff. V1_ENGINEERING_SPEC §6.5 and PEI-028 define a unique
ledger/month/currency target. They explicitly defer category targets to a separate
table. A per-category editor cannot save correctly with the existing API.

Proposed ADR: retain the PEI-028 ledger target for this presentation-only task;
implement category targets as a separately approved schema/API feature. This is
an outstanding scope decision, not a claim that category targets were delivered.

History's TransactionSummary has no allocations or category labels. Without an
API change, normal rows retain available payment metadata; an applied category
filter can also supply its known matched label. No category was fabricated and
no per-row detail request was added. A summary-category contract is a separate
follow-up if category metadata on every unfiltered row is required.

The desktop panel deliberately leaves the History URL unchanged. Its real link
still supports open-in-new-tab/direct standalone routes. Browser refresh returns
History; route interception/deep-linked modal history was not introduced.

## Validation

| Gate | Result |
| --- | --- |
| `pnpm --filter frontend typecheck` with synthetic env below | Passed |
| `pnpm --filter frontend lint` | Passed |
| `pnpm --filter frontend test` | 670 tests across 37 files passed |
| Synthetic-env `pnpm --filter frontend build` | Passed; existing routes retained |
| `git diff --check` | Passed |
| Default Playwright `--list --reporter=list` | Discovery only: 136 cases in 6 files |
| Transaction backend Playwright `--list --reporter=list` | Discovery only: 24 cases in 1 file |

Signed-zero regressions were first run against the old implementation and failed,
then passed with formatter-owned sign handling. Unit proof covers large exact
money, signed zero, bar scaling, ledger-local date boundaries, retained row nodes
and button focus through deferred append/error/cooldown/retry, overlap, superseded
filters, scope loss, late panel denial/void outcomes and nested focus restoration.

Independent review checked modularity, readability, query/resource bounds,
affected callers/tests, money, tenant scoping and accessibility. All reported
product findings were fixed and rechecked; the reviewer found no remaining product
blocker. This is a review of this task, not a whole-repository audit.

Browser layout, native modal inertness/focus and screenshots have not been run in
this sandbox. HANDOFF assigns browser execution to the supervisor. Human
functional acceptance remains NOT RUN. No remote commands or Git writes ran.
The canonical work-state read was empty; its write tool was rejected because it
requires approval under policy `never`, so that tracking tool could not be used.

## Supervisor Playwright commands

Run from the repository root. The production build must use these same synthetic
values. There are no real provider credentials in these commands.

```sh
export NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co
export NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only
export PEI_BACKEND_ORIGIN=http://127.0.0.1:8103
pnpm --filter frontend build
pnpm --filter frontend exec playwright test tests/e2e/shell.spec.ts tests/e2e/auth.spec.ts tests/e2e/transactions.spec.ts tests/e2e/reports.spec.ts tests/e2e/targets.spec.ts
pnpm --filter frontend exec playwright test tests/e2e/zz-baseline-capture.spec.ts --project=desktop-chromium
```

The capture spec records login, ledger-select, history, detail, reports and targets
at mobile and desktop sizes, plus mobile history-filters: 13 synthetic screenshots
under `codex-orchestrator/screens/baseline/`. Desktop detail is captured as its
right-side panel. The baseline project restriction avoids duplicate image writes
from the two configured browser projects.

The real-backend UI spec also has updated selectors. It needs its existing seeded
transaction fixture and backend runner; see `docs/validation/pei-025.md` for its disposable-database prerequisites and
`uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_transaction_e2e.py -q`. It was discovered, not executed here.

## File manifest

- `frontend/app/auth-view.tsx` — Reuse Card for login and ledger cards; pass the History TopBar action through.

- `frontend/app/globals.css` — Restyle screens and fix sidebar fill, balanced tabs, skip link and non-wrapping tags.

- `frontend/app/reports/layout.tsx` — Remove draft-storage invariant copy while keeping Resume draft and uncertainty.

- `frontend/app/targets/layout.tsx` — Remove draft-storage invariant copy while keeping Resume draft and uncertainty.

- `frontend/app/transactions/layout.tsx` — Use History breadcrumb, TopBar Refresh with shared cooldown and short draft notices.

- `frontend/components/app-shell.tsx` — Pass the page action to the existing TopBar.

- `frontend/components/ui/dialog.tsx` — Support focus restoration when the original row was removed.

- `frontend/components/ui/format-money.ts` — Own locale-aware signed display and normalize unsigned zero.

- `frontend/components/ui/money.tsx` — Delegate signed display to formatMoney.

- `frontend/components/ui/top-bar.tsx` — Render the supplied page action beside the account menu.

- `frontend/features/reports/monthly-report.tsx` — Reuse Money/Tag for stat tiles and directly labeled native meter bars; trim copy.

- `frontend/features/targets/monthly-targets.tsx` — Present the existing ledger target inline with short labels and quiet Set target.

- `frontend/features/transactions/detail.tsx` — Hero amount, local time, allocation ListRows, bottom actions and nested focus.

- `frontend/features/transactions/history.tsx` — Day-grouped ListRows, chips, mobile filters, desktop detail Sheet and Load more.

- `frontend/features/transactions/workspace.tsx` — Append state and lifecycle ownership without changing the cursor/page API.

- `frontend/tests/backend/transactions-backend.spec.ts` — Update presentation selectors or add regressions; case-level reasons below.

- `frontend/tests/e2e/reports.spec.ts` — Update presentation selectors or add regressions; case-level reasons below.

- `frontend/tests/e2e/shell.spec.ts` — Update presentation selectors or add regressions; case-level reasons below.

- `frontend/tests/e2e/targets.spec.ts` — Update presentation selectors or add regressions; case-level reasons below.

- `frontend/tests/e2e/transaction-support.ts` — Update presentation selectors or add regressions; case-level reasons below.

- `frontend/tests/e2e/transactions.spec.ts` — Update presentation selectors or add regressions; case-level reasons below.

- `frontend/tests/unit/format-money.test.tsx` — Update presentation selectors or add regressions; case-level reasons below.

- `frontend/tests/unit/monthly-report-view.test.tsx` — Update presentation selectors or add regressions; case-level reasons below.

- `frontend/tests/unit/monthly-target-security.test.tsx` — Update presentation selectors or add regressions; case-level reasons below.

- `frontend/tests/unit/transaction-detail.test.tsx` — Update presentation selectors or add regressions; case-level reasons below.

- `frontend/tests/unit/transaction-history.test.tsx` — Update presentation selectors or add regressions; case-level reasons below.

- `frontend/tests/unit/transaction-recovery.test.tsx` — Update presentation selectors or add regressions; case-level reasons below.

- `frontend/tests/unit/transaction-workspace.test.tsx` — Update presentation selectors or add regressions; case-level reasons below.

- `frontend/tests/e2e/zz-baseline-capture.spec.ts` — Capture the six requested screens at both viewports plus open mobile filters.

- `docs/validation/task-08-screen-restyling.md` — Record scope, proof, review, every test change and supervisor commands.

## Every changed test and its reason

Parameterized titles below cover every existing parameter case; no case was skipped.
Removed pagination UI assertions were replaced with append/refresh assertions.
Financial, authorization, error and privacy assertions were retained.

### `frontend/tests/backend/transactions-backend.spec.ts`

- real purchase, minimal and split PATCH, provenance and deliberate void persist with audit — Replace removed page controls with append and newest Refresh/50-row checks, scope Detail status; all persistence, audit, provenance and wire assertions remain.

- inactive pairs, deficient history and more than one hundred allocations remain honest and editable — Use shared row links and named void confirmation/scoped Detail status; keep 101-allocation, historical eligibility, provenance, exact repair and write assertions.

- actual viewer presentation is read-only and server HTML and RSC contain no private financial content — Use shared History row links; keep viewer mutation absence and private HTML/RSC assertions.

- an acknowledged create with a lost response remains uncertain through inspection until deliberate resend — Inspect via Load more/Refresh and close the desktop panel before Resume draft; retain exact draft, write-count, persistence and deliberate resend assertions.

- stale actual history cannot replace a newer page or its retained draft — Use shared row selectors; retain scoped SQL/gated stale delivery and retained-draft assertions.

- a concurrent real void rejects stale financial PATCH without deleting allocations — Scope Voided to Detail so the mounted History cannot make the selector ambiguous; preserve denied PATCH and exact allocation assertions.

### `frontend/tests/e2e/reports.spec.ts`

- two currencies retain exact split/Unclassified totals and accessible responsive category presentation — Use one semantic category list in both viewports and the short multi-currency notice; retain exact signed/split/Unclassified, CSP and authorization checks.

- month draft applies explicitly, invalid month focuses its error and refresh retains draft edits — Use Report ready instead of removed Report loaded copy; keep money, errors, cooldowns, focus, scope and overflow assertions.

- empty, genuine zero and 409 are distinct, sanitized and explicitly recoverable — Require exact unsigned $0.00 Net and preserve empty, sanitized 409 and recovery checks.

- cooldown guards all actions, retains focus and waits for one explicit retry — Use Report ready instead of removed Report loaded copy; keep money, errors, cooldowns, focus, scope and overflow assertions.

- superseded and navigation-aborted gated report responses cannot publish stale totals or denial — Use Report ready and unsigned-zero absence; retain gated stale-response suppression and applied-month assertions.

- Reports navigation preserves a financial draft and scope loss removes private controls and totals — Use Report ready instead of removed Report loaded copy; keep money, errors, cooldowns, focus, scope and overflow assertions.

- long exact report values fit narrow and desktop widths without page overflow — Use Report ready instead of removed Report loaded copy; keep money, errors, cooldowns, focus, scope and overflow assertions.

### `frontend/tests/e2e/shell.spec.ts`

- production shell loads with responsive Tailwind styles — Assert the centered card layout padding (24px) instead of removed responsive utility padding; keep CSS, CSP, private HTML, focus and touch-target checks.

- responsive shell exposes navigation and account actions in both themes — Use History heading; add focused/unfocused top skip-link, equal slot-spacing and sticky full-height sidebar assertions in both themes.

### `frontend/tests/e2e/targets.spec.ts`

- reference set edit clear keeps zero and absence distinct — Use the renamed Amount, Notes, Set target and Save controls. Zero/absence, exact values, escaping, confirmations, uncertain outcomes, write methods, draft ownership and authorization assertions are unchanged.

- dirty selection and navigation retain only same-scope draft — Use Amount/Notes and scope New transaction to navigation after adding the empty-state action; retain dirty-selection consent, route retention and zero writes.

- uncertain writes require explicit readback and reviewed new action — Use the renamed Amount, Notes, Set target and Save controls. Zero/absence, exact values, escaping, confirmations, uncertain outcomes, write methods, draft ownership and authorization assertions are unchanged.

- targets remain responsive and keyboard operable with fresh route nonces — Use the renamed Amount, Notes, Set target and Save controls. Zero/absence, exact values, escaping, confirmations, uncertain outcomes, write methods, draft ownership and authorization assertions are unchanged.

### `frontend/tests/e2e/transactions.spec.ts`

- history filters keep inclusive dates, whole split amounts and applied paging while drafts change — Open/close mobile filters, use chips and append 50→55 whole exact amounts instead of replacing with 5 rows; Refresh restores 50. Keep inclusive filters, cursor/applied draft isolation, validation, auth and storage checks.

- confirmed save and void return to the applied history without changing its draft controls — Operate mobile filters and shared row links; scope modal Detail status and close through Back to history. Keep applied filters, unchanged draft controls and exact write count.

- a newer applied filter suppresses a gated old history outcome (${failure ? "error" : "success"}) — Operate mobile sheets, verify exhausted Load more instead of Previous page, and expect focus on the mobile Filter trigger after Apply; retain stale denial suppression and no-alert checks.

- history retains a selected category through a reference failure and explicit retry — Open mobile filters, use chips for applied category and short row-count status; keep disabled UUID/label retention and explicit reference retry.

- initial voided Edit offers keyboard-reachable read-only Detail without a mutation — Scope the Voided selector to Detail; keep keyboard entry and absence of mutation controls/writes.

- route changes focus the page heading once and confirmed void uses that heading — Use History/Refresh, shared row link, named nested confirmation and scoped Detail status; keep focus assertions after navigation, read completion and void.

- purchase create, metadata and split edits, void and retained history work with exact strings — Name the void confirmation and scope returned Detail status; exact create/PATCH/allocation/void payload and privacy assertions remain.

- maximum exact money, compatible kinds, zero and nullable timestamp are deliberate — Scope New transaction to navigation because empty History now also has that action; existing money, reference/error and write assertions remain.

- Category initial/refresh failures and optional method failure recover without clearing the draft — Scope New transaction to navigation because empty History now also has that action; existing money, reference/error and write assertions remain.

- uncertain create keeps its exact draft across every inspection action (${failure}) — Replace page inspection with Load more/Refresh, assert 55→50 exact row counts, and close a desktop panel before Resume draft; all exact draft, uncertainty, write-count and resend assertions remain.

- pending save can finish after navigation without pulling the user back — Use History heading; keep late-save navigation suppression and exact one-write assertion.

- direct routes stay neutral, scoped requests use no-store, and only visible history is accessible at all widths — Assert the one shared History list and merchant link at every width; exact money/current payment, no-overflow, neutral HTML/RSC and request privacy checks remain.

- inactive references preserve history and an ordinary complete set works without fallback — Use shared row/Refresh and enter the standalone Detail URL for the existing full-document dictionary refresh; scope navigation New transaction. Keep inactive references and minimal PATCH checks.

- resource authorization loss closes all private presentation (${outcome}) — Open the new mobile filter sheet before setting filters; keep all private-state disappearance, no-refresh and sign-out assertions.

- restyled History preserves the scroll surface while appending and opens responsive Detail — New browser proof: 50→55 exact amounts, retained scroll/focused control, default-tag/avatar removal, desktop panel versus mobile/direct standalone Detail and zero writes.

### `frontend/tests/unit/format-money.test.tsx`

- zero %s is unsigned, including signed Net and inflows — New regression: signed Net and inflow zero, including negative zero, must render exactly $0.00.

### `frontend/tests/unit/monthly-report-view.test.tsx`

- report renders separate currencies, exact split totals and current inactive/Unclassified labels accessibly — Use the single currency list, short notice and In/Out/Net labels; assert removed invariant copy is absent. Exact split/Unclassified, inactive and signed totals remain.

- empty month differs from zero transactions and fixed state conflict allows explicit retry — Require unsigned $0.00 Net; preserve the distinction between empty/zero, sanitized 409 and explicit retry.

- bar scaling is bounded and exact for zero, tiny and 34-digit aggregates — New integer visual-scaling proof for all-zero, tiny and 34-digit aggregate amounts.

### `frontend/tests/unit/monthly-target-security.test.tsx`

- reference absence, required summary focus, zero, edit and clear confirmation are distinct — Use the renamed Amount, Notes, Set target and Save controls. Zero/absence, exact values, escaping, confirmations, uncertain outcomes, write methods, draft ownership and authorization assertions are unchanged.

- dirty selection Keep/Discard preserves the applied pair until explicit consent — Use the renamed Amount, Notes, Set target and Save controls. Zero/absence, exact values, escaping, confirmations, uncertain outcomes, write methods, draft ownership and authorization assertions are unchanged.

- uncertain writes render readback separately and require reviewed identity before a new save — Use the renamed Amount, Notes, Set target and Save controls. Zero/absence, exact values, escaping, confirmations, uncertain outcomes, write methods, draft ownership and authorization assertions are unchanged.

- an absent readback offers no clear action and reviewed editing becomes an explicit create — Use the renamed Amount, Notes, Set target and Save controls. Zero/absence, exact values, escaping, confirmations, uncertain outcomes, write methods, draft ownership and authorization assertions are unchanged.

- target navigation preserves the actual financial draft and target draft across same-scope routes — Use the renamed Amount, Notes, Set target and Save controls. Zero/absence, exact values, escaping, confirmations, uncertain outcomes, write methods, draft ownership and authorization assertions are unchanged.

### `frontend/tests/unit/transaction-detail.test.tsx`

- actual Detail preserves instant, both counterparties, notes and historical unavailable references — Replace raw ISO text expectation with local time and an exact datetime-attribute assertion; retain both counterparties, notes, unavailable references and escaped HTML checks.

- date-only records omit local time rather than inventing an instant — New proof that absent time stays absent and default tags stay hidden, with the exact hero amount.

- exact time is presented in the ledger timezone across a date boundary — New timezone-boundary proof; retain the exact saved instant in the time element while presenting ledger-local time.

### `frontend/tests/unit/transaction-history.test.tsx`

- actual Summary money, void and transfer are readable without fabricated allocation or HTML — Rename the region to History; exact money, non-default kinds/status and escaped HTML assertions stay intact.

- Load more appends the cursor page and refresh resets position — Replace the removed page-button test with exact 50→51 append, unchanged cursor and newest-refresh checks; underlying page-action tests remain unchanged.

- read failure shows fixed copy and explicit start-over; empty and viewer states are honest — Use the requested No transactions yet copy; retain sanitized error, explicit retry and viewer restrictions.

- history resolves current payment labels including inactive methods (active=%s) — Check the current payment label in the shared row instead of the removed desktop table header.

- invalid dates focus an associated error and preserve the current history without a request — Assert native date input; inject an impossible retained draft through the workspace because the native control rejects impossible text. Keep error association/focus and no-request proof; expect one exact money node after removing duplicate layouts.

- a new query hides previous rows through failure and Apply and Clear retain focus — Expect one exact money node for the one shared responsive list; keep loading/failure hiding and Apply/Clear focus checks.

- days use ledger-local Today/Yesterday and default tags and letter avatars are absent — New ledger-local Today/Yesterday test across a UTC date boundary; verify day groups, kind fallback and no default tags/letter avatars.

- removing a filter chip reapplies the remaining filters and resets the cursor — New chip-removal proof: retain remaining applied filters and reset the cursor.

- a stale filter completion cannot close a reopened mobile sheet — New deferred submission proof: an old completion cannot close a newly reopened filter sheet or steal focus.

- desktop detail reuses a Sheet; void and closing restore focus within the correct surface — New nested-Sheet proof: exact Detail remains readable and void/close restore focus to Detail and History respectively.

- deferred Load more preserves rows, scroll surface and focus through failure, cooldown and retry — New retained-DOM/focus, duplicate latch, error/cooldown, all-action cooldown and retry proof with exact first and appended amounts.

### `frontend/tests/unit/transaction-recovery.test.tsx`

- unknown create survives inspection, editing and Cancel-first resend (case %#) — Use the replacement Load more/Refresh workspace inspection and formatted local time; exact uncertain draft, submitted values, write count and resend checks remain.

### `frontend/tests/unit/transaction-workspace.test.tsx`

- closing a panel suppresses its pending void outcome without blocking another transaction (%s) — New deferred void success/denial proof for panel close and a different transaction; no stuck mutation latch.

- closed panel ignores late detail denial while keeping the history and draft — New proof that a late denial after closing Detail cannot lock the current ledger or remove its draft.

- appending history deduplicates page overlap and cannot publish across a newer filter or scope — New append proof for overlap deduplication and suppression after a newer applied filter or account/scope loss.

### Shared fixtures and baseline captures

- `frontend/tests/e2e/transaction-support.ts`: `startCapture` now expects History
  and scopes New transaction to navigation. The mobile-filter open/close helpers
  and desktop-panel close helper operate the new presentation before continuing
  the same financial/error assertions.
- `frontend/tests/backend/transactions-backend.spec.ts`: `historyReady` observes
  ready row status and, after append, more than 50 retained rows instead of the
  removed page-number navigation. Authorization helper `denied` is unchanged.
- `frontend/tests/e2e/zz-baseline-capture.spec.ts`: both `mobile` and `desktop`
  capture cases now target the requested six screens. Mobile adds the open native
  date filter Sheet. Desktop closes the Detail panel before shell navigation.
  Create/edit/void screenshots from the old throwaway capture case are deferred
  to Task 09; exact Detail amount, zero writes, bearer/privacy and page/CSP checks
  remain.
