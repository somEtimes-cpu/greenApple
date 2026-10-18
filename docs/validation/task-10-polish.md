# Task 10 — Supervisor screenshot polish

Light tier; presentation only. Implements the eleven items in `codex-orchestrator/task-10-polish.md` against `DESIGN_BRIEF.md`, reusing `frontend/components/ui/`.

## Plan and boundaries

Trace summary/detail/draft/controller paths and affected callers first; patch existing presentation owners; add focused regression proof; inspect each affected test; run frontend gates and an independent read-only review. No new dependencies, backend changes, migrations, controller/API changes or ADR-worthy deviations.

- Transaction summaries contain no allocations/category labels. History therefore uses only recorded payment methods, with no additional per-row reads. Applied category chips remain intact.
- MoneyInput formats its displayed text with string operations and currency minor-unit metadata. Draft validation, canonical serialization, allocation math and API payloads remain unchanged. The regression proves 54.7500 displays as 54.75, has the same exact units, sends no untouched write, and remains omitted from a notes-only PATCH. Non-zero extra digits remain visible.
- Target/report changes call the existing apply handlers on selector changes. Existing cooldown, no automatic retry, authorization, cancellation, uncertainty/readback, discard and draft-retention behavior remains. Targets supports Enter to reattempt a kept selector value without an Apply button.
- The detail dialog keeps accessible name Transaction detail; its body has the sole transaction heading. Desktop body scrolling leaves the footer outside the scroll area.
- Login already uses a centered card, wordmark and one primary action. The ledger chooser now has a centered enclosing card/mobile wordmark and keeps the short list of ledger cards with their existing Open ledger actions.

## Validation

| Gate | Result |
| --- | --- |
| Synthetic-env pnpm --filter frontend typecheck | Passed |
| pnpm --filter frontend lint | Passed |
| pnpm --filter frontend test | 687 passed in 37 files |
| Synthetic-env pnpm --filter frontend build | Passed; existing routes retained |
| pnpm --filter frontend exec playwright test --list --reporter=list | Discovery only: 138 cases in six files |
| git diff --check -- frontend | Passed |
| Independent read-only review | No open findings; Enter recovery and narrow target selector wrapping corrected |
| Browser execution, screenshots, real-backend browser suite | Not run here, per HANDOFF; assigned to supervisor |

Regression tests were first observed failing for original missing-metadata/count/focus-mode/precision behavior and target hero/editor hierarchy. Full-suite failures from obsolete Apply selectors were updated individually. The first type-generation attempt lacked PEI_BACKEND_ORIGIN; rerun with the full documented synthetic environment passed. Existing Node localStorage-path warnings remain non-failing.

## Files changed

- `frontend/app/auth-view.tsx` — Center the ledger chooser card and add its mobile wordmark; preserve sign-in and ledger authorization flows.
- `frontend/app/globals.css` — Truncate TopBar titles, wrap target selectors, compact split rows, pin mobile Save/Discard, and bound detail scrolling above the footer.
- `frontend/app/transactions/layout.tsx` — Use the existing named Refresh icon in the TopBar.
- `frontend/components/ui/dialog.tsx` — Allow an already-headed detail sheet to retain its dialog name without a duplicate heading.
- `frontend/components/ui/money-input.tsx` — Trim display-only decimal zeros by currency minor units; preserve raw editing text, forwarded refs and exact controlled values; optional currency prefix.
- `frontend/components/ui/navigation.tsx` — Use the plus SVG and omit the mobile TabBar on create/edit routes.
- `frontend/features/transactions/history.tsx` — Omit unrecorded payment metadata and unfiltered counts; retain filtered count announcements without trailing punctuation.
- `frontend/features/transactions/detail.tsx` — Omit absent facts and separate the scrolling body from Edit/Void/Back footer.
- `frontend/features/transactions/transaction-form.tsx` — Pass selected currency/placeholder to MoneyInput; show latest-version replacement only in conflict/uncertain notices.
- `frontend/features/transactions/allocation-editor.tsx` — Hide redundant visual labels while retaining accessible names; use formatted MoneyInput and Remove split copy.
- `frontend/features/transactions/reference-selectors.tsx` — Accept a ReactNode label for visually hidden split-row labels.
- `frontend/features/reports/monthly-report.tsx` — Auto-apply month via the existing controller and use named quiet Refresh icon.
- `frontend/features/targets/monthly-targets.tsx` — One card with auto-applied selectors, hero/empty reference and inline editing, using existing controller/confirmation paths.
- `frontend/tests/backend/transactions-backend.spec.ts` — Per-test presentation updates/regression proof audited below.
- `frontend/tests/e2e/reports.spec.ts` — Per-test presentation updates/regression proof audited below.
- `frontend/tests/e2e/shell.spec.ts` — Per-test presentation updates/regression proof audited below.
- `frontend/tests/e2e/targets.spec.ts` — Per-test presentation updates/regression proof audited below.
- `frontend/tests/e2e/transactions.spec.ts` — Per-test presentation updates/regression proof audited below.
- `frontend/tests/unit/monthly-report-security.test.tsx` — Per-test presentation updates/regression proof audited below.
- `frontend/tests/unit/monthly-report-view.test.tsx` — Per-test presentation updates/regression proof audited below.
- `frontend/tests/unit/monthly-target-security.test.tsx` — Per-test presentation updates/regression proof audited below.
- `frontend/tests/unit/transaction-allocation-editor.test.tsx` — Per-test presentation updates/regression proof audited below.
- `frontend/tests/unit/transaction-detail.test.tsx` — Per-test presentation updates/regression proof audited below.
- `frontend/tests/unit/transaction-form.test.tsx` — Per-test presentation updates/regression proof audited below.
- `frontend/tests/unit/transaction-history.test.tsx` — Per-test presentation updates/regression proof audited below.
- `frontend/tests/unit/ui-foundation.test.tsx` — Per-test presentation updates/regression proof audited below.
- `frontend/tests/e2e/zz-baseline-capture.spec.ts` — Keep all existing captures and zero-write/privacy guards; assert trimmed edit values; rename capture to Task 10. This file was already untracked.
- `docs/validation/task-10-polish.md` — Scope, validation, file inventory and complete test audit.

## Per-test browser audit

Every create/edit browser flow from Task 09 is listed below, including unchanged test bodies. Parameterized rows cover every named variant. No money, allocation, authorization, privacy, draft, uncertainty, write-count or confirmation assertion was removed. Display values change only as requested; exact saved payload assertions remain. Hidden unfiltered count assertions are replaced by row-count assertions where needed. Navigation exits from create/edit use the existing History breadcrumb because focus mode removes the mobile TabBar.

Parameterized browser rows include newer-filter **success/error**, uncertain-create **abort/malformed/500/503**, authorization-loss **resource401/scope404**, and late real-create **navigation-success/account-success/account-error**. Unit tables include both create/edit focus routes and all six literal money/currency cases shown in `ui-foundation.test.tsx`.

### frontend/tests/e2e/transactions.spec.ts

| Test | Body changed? | Notes |
| --- | --- | --- |
| history filters keep inclusive dates, whole split amounts and applied paging while drafts change | Yes | Requested presentation selectors/flow; invariant assertions retained. |
| confirmed save and void return to the applied history without changing its draft controls | Yes | Requested presentation selectors/flow; invariant assertions retained. |
| a newer applied filter suppresses a gated old history outcome (${failure ? "error" : "success"}) | Yes | Requested presentation selectors/flow; invariant assertions retained. |
| history retains a selected category through a reference failure and explicit retry | Yes | Requested presentation selectors/flow; invariant assertions retained. |
| initial voided Edit offers keyboard-reachable read-only Detail without a mutation | No | Body unchanged; create/edit entry reviewed. |
| initial Edit read recovery is explicit, focused and keyboard operable without writes | No | Body unchanged; create/edit entry reviewed. |
| route changes focus the page heading once and confirmed void uses that heading | No | Body unchanged; create/edit entry reviewed. |
| purchase create, metadata and split edits, void and retained history work with exact strings | No | Body unchanged; create/edit entry reviewed. |
| maximum exact money, compatible kinds, zero and nullable timestamp are deliberate | No | Body unchanged; create/edit entry reviewed. |
| invalid direction preserves text and linked error summary focuses the right advanced field | No | Body unchanged; create/edit entry reviewed. |
| Category initial/refresh failures and optional method failure recover without clearing the draft | No | Body unchanged; create/edit entry reviewed. |
| uncertain create keeps its exact draft across every inspection action (${failure}) | Yes | Requested presentation selectors/flow; invariant assertions retained. |
| pending save can finish after navigation without pulling the user back | Yes | Requested presentation selectors/flow; invariant assertions retained. |
| two-tab logout and account replacement purge a pending financial draft before a late response | No | Body unchanged; create/edit entry reviewed. |
| direct routes stay neutral, scoped requests use no-store, and only visible history is accessible at all widths | Yes | Requested presentation selectors/flow; invariant assertions retained. |
| inactive references preserve history and an ordinary complete set works without fallback | No | Body unchanged; create/edit entry reviewed. |
| viewer deep link requires an explicit ledger choice and cannot open mutations | No | Body unchanged; create/edit entry reviewed. |
| real SDK rotation preserves the continuously mounted financial draft | No | Body unchanged; create/edit entry reviewed. |
| expired refresh outage hides financial values then restores the same draft after verification | No | Body unchanged; create/edit entry reviewed. |
| unsupported exact-integer browsers show a fixed message and cannot dispatch financial writes | No | Body unchanged; create/edit entry reviewed. |
| stale gated history cannot replace a newer same-ledger page or draft | Yes | Requested presentation selectors/flow; invariant assertions retained. |
| 403 preserves a disabled draft, while malicious error text never becomes explanation | No | Body unchanged; create/edit entry reviewed. |
| resource authorization loss closes all private presentation (${outcome}) | Yes | Requested presentation selectors/flow; invariant assertions retained. |
| restyled History preserves the scroll surface while appending and opens responsive Detail | Yes | Requested presentation selectors/flow; invariant assertions retained. |
| restyled entry keeps exact split balance, accessible errors and responsive Save actions | Yes | Requested presentation selectors/flow; invariant assertions retained. |

### frontend/tests/e2e/reports.spec.ts

| Test | Body changed? | Notes |
| --- | --- | --- |
| two currencies retain exact split/Unclassified totals and accessible responsive category presentation | No | Body unchanged; startReport exits create through History before Reports. |
| month auto-applies, invalid month retains totals and refresh keeps the latest selection | Yes | Auto-apply/Refresh/focus-mode flow; exact totals, draft/privacy and retry assertions retained. |
| empty, genuine zero and 409 are distinct, sanitized and explicitly recoverable | Yes | Auto-apply/Refresh/focus-mode flow; exact totals, draft/privacy and retry assertions retained. |
| cooldown guards all actions, retains focus and waits for one explicit retry | Yes | Auto-apply/Refresh/focus-mode flow; exact totals, draft/privacy and retry assertions retained. |
| superseded and navigation-aborted gated report responses cannot publish stale totals or denial | Yes | Auto-apply/Refresh/focus-mode flow; exact totals, draft/privacy and retry assertions retained. |
| Reports navigation preserves a financial draft and scope loss removes private controls and totals | Yes | Auto-apply/Refresh/focus-mode flow; exact totals, draft/privacy and retry assertions retained. |
| long exact report values fit narrow and desktop widths without page overflow | Yes | Auto-apply/Refresh/focus-mode flow; exact totals, draft/privacy and retry assertions retained. |

### frontend/tests/e2e/targets.spec.ts

| Test | Body changed? | Notes |
| --- | --- | --- |
| reference set edit clear keeps zero and absence distinct | Yes | Inline editor/auto-selection flow; exact writes, draft, zero/absence and privacy assertions retained. |
| dirty selection and navigation retain only same-scope draft | Yes | Inline editor/auto-selection flow; exact writes, draft, zero/absence and privacy assertions retained. |
| uncertain writes require explicit readback and reviewed new action | Yes | Inline editor/auto-selection flow; exact writes, draft, zero/absence and privacy assertions retained. |
| logout and late denial hide target data; viewer has no mutations | No | Body unchanged; shared startTargets now auto-applies selection. |
| targets remain responsive and keyboard operable with fresh route nonces | Yes | Inline editor/auto-selection flow; exact writes, draft, zero/absence and privacy assertions retained. |

### frontend/tests/backend/transactions-backend.spec.ts

| Test | Body changed? | Notes |
| --- | --- | --- |
| real purchase, minimal and split PATCH, provenance and deliberate void persist with audit | No | Body unchanged; historyReady now waits for actual history rows rather than the hidden unfiltered count. |
| exact maximum, zero kinds, methods, null clearing and UTC microseconds traverse real persistence | No | Body unchanged; exact persistence assertions retained. |
| fresh JWT membership and reference authority deny without any financial changes | No | API-only test unchanged. |
| inactive pairs, deficient history and more than one hundred allocations remain honest and editable | No | Body unchanged; historyReady now waits for actual history rows rather than the hidden unfiltered count. |
| actual viewer presentation is read-only and server HTML and RSC contain no private financial content | No | Body unchanged; historyReady now waits for actual history rows rather than the hidden unfiltered count. |
| an acknowledged create with a lost response remains uncertain through inspection until deliberate resend | No | Body unchanged; historyReady now waits for actual history rows rather than the hidden unfiltered count. |
| late real create delivery cannot take over a newer view (${outcome}) | Yes | Breadcrumb exit or trimmed displayed value; persistence/authorization/audit assertions retained. |
| stale actual history cannot replace a newer page or its retained draft | Yes | Breadcrumb exit or trimmed displayed value; persistence/authorization/audit assertions retained. |
| a concurrent real void rejects stale financial PATCH without deleting allocations | Yes | Breadcrumb exit or trimmed displayed value; persistence/authorization/audit assertions retained. |
| tampered displayed role cannot override the actual viewer or revoked membership | Yes | Breadcrumb exit or trimmed displayed value; persistence/authorization/audit assertions retained. |

### frontend/tests/e2e/shell.spec.ts

| Test | Body changed? | Notes |
| --- | --- | --- |
| production shell loads with responsive Tailwind styles | No | Body unchanged; login card/primary action/CSP checks retained. |
| responsive shell exposes navigation and account actions in both themes | Yes | Add SVG contrast, title ellipsis and icon-only Refresh checks at mobile widths in both themes. |

### frontend/tests/e2e/zz-baseline-capture.spec.ts

Both mobile and desktop variants of **capture Task 10 synthetic screen baselines** changed: renamed the test and updated only the three edit-input display expectations to 54.75, 40.00 and 14.75. Captures remain login, ledger-select, history, mobile history-filters, detail, void-confirmation, edit-with-split, create-empty, create-validation-error, reports and targets. Zero-write, bearer, credential and privacy assertions remain.

## Every changed unit test

### frontend/tests/unit/monthly-report-security.test.tsx

Update focus-mode link count and exercise guarded auto-apply during cooldown; retain resource identity, retry deadline, focus, privacy and request-count assertions.

- test_reports_navigation_preserves_financial_draft
- cooldown view keeps focus and guards auto-apply Refresh and Retry handlers

### frontend/tests/unit/monthly-report-view.test.tsx

Replace Apply with month change and named Refresh; retain exact totals, stale-result suppression, errors and focus checks.

- month auto-applies, preserves focus and suppresses superseded totals before icon refresh
- empty month differs from zero transactions and fixed state conflict allows explicit retry

### frontend/tests/unit/monthly-target-security.test.tsx

Open the inline editor deliberately; auto-apply selection and retry with Enter after Keep editing; preserve draft identity, exact values, writes, zero/absence and readback assertions.

- reference absence, required summary focus, zero, edit and clear confirmation are distinct
- dirty selection Keep/Discard preserves the applied pair until explicit consent
- uncertain writes render readback separately and require reviewed identity before a new save
- an absent readback offers no clear action and reviewed editing becomes an explicit create
- target navigation preserves the actual financial draft and target draft across same-scope routes

### frontend/tests/unit/transaction-allocation-editor.test.tsx

Rename only Remove split; preserve Cancel-first destructive allocation confirmation.

- split replacement and zero clearing require deliberate confirmation

### frontend/tests/unit/transaction-detail.test.tsx

Add absence regression without hiding recorded facts or losing the transaction heading.

- detail omits unrecorded facts

### frontend/tests/unit/transaction-form.test.tsx

Update display-only expectation while retaining canonical create payload; prove trimmed untouched money produces no write and notes-only PATCH omits money; move dirty replacement test into a real 409 conflict.

- defaults and controlled exact text produce complete create with one full Category
- stored precision displays trimmed while untouched and metadata-only saves preserve exact money
- explicit latest load confirms dirty replacement and nullable clear sends null

### frontend/tests/unit/transaction-history.test.tsx

Prove absent payment metadata/count omission and one panel heading; retain filter query, void and focus assertions.

- history distinguishes a missing payment reference from an unrecorded method
- removing a filter chip reapplies the remaining filters and resets the cursor
- desktop detail reuses a Sheet; void and closing restore focus within the correct surface

### frontend/tests/unit/ui-foundation.test.tsx

Add six exact display/prefix cases (USD, EUR, JPY, KWD, maximum); replace obsolete mobile current-marker test with create/edit TabBar absence and retained SideNav.

- money input displays %s %s without changing the supplied decimal
- entry focus mode omits the mobile tab bar on %s

## Supervisor browser commands

Run from the repository root. Both configured projects exercise mobile and desktop. Capture defines its own two viewports, so use one project to avoid duplicate PNG writes.

```sh
export NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co
export NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only
export PEI_BACKEND_ORIGIN=http://127.0.0.1:8103
pnpm --filter frontend build
pnpm --filter frontend exec playwright test tests/e2e/transactions.spec.ts tests/e2e/reports.spec.ts tests/e2e/targets.spec.ts tests/e2e/shell.spec.ts
pnpm --filter frontend exec playwright test tests/e2e/zz-baseline-capture.spec.ts --project=desktop-chromium
```

Review the 900px desktop detail footer with long content, mobile target selector widths, TopBar ellipsis and create/edit bottom bars. Screenshots overwrite the existing synthetic baseline paths.

The changed real-backend spec uses the existing disposable PostgreSQL/JWT fixture runner; configure its guarded PEI_TEST_DATABASE_URL as documented in docs/validation/pei-025.md:

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_transaction_e2e.py -q
```

No remote runs or Git writes were performed. Pre-existing staged skill files and unrelated untracked orchestrator/Claude files were left intact. Remaining risk is browser rendering/interaction validation pending the supervisor run, not a claim of screenshot or human acceptance.
