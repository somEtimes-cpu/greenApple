# Task 09 — Create/edit form presentation

Light tier. Implements `codex-orchestrator/DESIGN_BRIEF.md` §7 Create/Edit and §8.

## Plan and scope

Trace the existing draft, allocation and save paths; restyle their existing controls;
review each affected test flow; run frontend gates and one independent review.
Reuse `frontend/components/ui/`. No new dependencies or ADR-worthy deviations.

The existing `validateDraft`, draft serialization, allocation arithmetic, workspace,
API, membership checks and confirmation logic are unchanged. Currency still defaults
to the ledger. Merchant is the primary counterparty field; Source and exact time remain
available in More, and both values survive direction changes.

## Presentation

- Shared Out/In SegmentedControl, hero MoneyInput, Date, Merchant, Category, quiet Split,
  then More containing Kind, Payment method, Currency, Notes, Source and Exact time.
- Category refresh is a named quiet icon beside the field. Unclassified remains a normal,
  muted choice. Split rows retain category eligibility, inactive amount locking, add/remove
  focus, the 100-row cap, explicit remainder assignment and destructive confirmations.
- One polite live balance line uses the existing `allocationBalance` result and exact-string
  `formatMoney`. It handles remaining, balanced, overallocated, incomplete, maximum and
  sub-cent values without new arithmetic. An unfinished currency cannot crash rendering.
- Mobile Save/Discard bar sits above the TabBar; desktop actions align right beneath the
  form. Compact split amounts stay 16px while the total is 40px.
- Removed always-on specification copy. Recovery/read-only/uncertain-save notices appear
  when applicable; draft discard/resend confirmations remain. Errors still focus the linked
  summary, and errors in More open it before focus moves. Native direction fieldset keeps
  its error association. Required markers come from Field.

## Validation

| Gate | Result |
| --- | --- |
| Synthetic-env `pnpm --filter frontend typecheck` | Passed |
| `pnpm --filter frontend lint` | Passed |
| `pnpm --filter frontend test` | 678 passed in 37 files |
| Synthetic-env `pnpm --filter frontend build` | Passed; all existing routes retained |
| `pnpm --filter frontend exec playwright test --list --reporter=list` | Discovery only: 138 cases in six files |
| `git diff --check` | Passed |
| Independent read-only review | Passed; no open findings after fixes |
| Browser execution / screenshots / real-backend browser runner | Not run here, per HANDOFF sandbox policy |

The first production build caught three unsupported Testing Library `exact` options
in new assertions; these were removed (string role names already match exactly).
Review caught a split-input CSS specificity collision and a backend browser assertion
for a newly collapsed payment-method hint. Both were fixed with focused proof.

## Files changed

- `frontend/features/transactions/transaction-form.tsx` — Shared controls, requested order/actions/copy and More error focus; save handlers retained.
- `frontend/features/transactions/allocation-editor.tsx` — Compact split rows, icon refresh/remove and one exact live balance.
- `frontend/features/transactions/reference-selectors.tsx` — Shared Fields/Selects, short labels and muted Unclassified.
- `frontend/components/ui/segmented-control.tsx` — Forward native fieldset ID and error association attributes.
- `frontend/components/icon.tsx` — Add close and balanced-check glyphs.
- `frontend/app/globals.css` — Responsive form actions, compact split layout and muted category styling.
- `frontend/tests/e2e/transaction-support.ts` — Rename Amount selector and More summary helper; history-filter helpers unchanged.
- `frontend/tests/e2e/zz-baseline-capture.spec.ts` — Add requested create/error/edit-split/void-dialog captures at both sizes; preserve zero writes and privacy assertions.
- `frontend/tests/e2e/transactions.spec.ts` — Per-flow selector/More updates and responsive exact-balance regression.
- `frontend/tests/e2e/reports.spec.ts` — Rename retained transaction Amount selector in one draft-resume test.
- `frontend/tests/e2e/targets.spec.ts` — Rename retained transaction Amount selector in one draft-resume test.
- `frontend/tests/backend/transactions-backend.spec.ts` — Rename form selectors and open More before moved fields/hints.
- `frontend/tests/unit/transaction-form.test.tsx` — Rename selectors and prove hierarchy, required fields, ledger currency and hidden-field error focus.
- `frontend/tests/unit/transaction-allocation-editor.test.tsx` — Rename Split and prove the single exact live balance and formatting edges.
- `frontend/tests/unit/transaction-recovery.test.tsx` — Rename controls; uncertain-save, draft-loss, permission and write assertions retained.
- `frontend/tests/unit/transaction-selectors.test.tsx` — Rename Payment method in two tests; eligibility/reference assertions retained.
- `frontend/tests/unit/ui-foundation.test.tsx` — Assert native error-association props reach the direction fieldset.
- `docs/validation/task-09-entry-form.md` — Scope, evidence, per-test audit, browser handoff and deviations.

## Complete create/edit browser-flow audit

Every row states whether the test body changed. Parameterized rows cover every
variant named in parentheses. “No” still includes an affected shared helper where
stated. All existing exact money/allocation, authorization, privacy, write-count,
conflict, draft and confirmation assertions remain. Changes to labels are exact
selector renames; flow insertions were reviewed individually. No create-form test
opens History filters. Existing `openHistoryFilters` calls are unchanged.

### `frontend/tests/e2e/transactions.spec.ts`

All tests in this file initialize, use or attempt a create/edit flow.

| Test | Changed? | Reason |
| --- | --- | --- |
| history filters keep inclusive dates, whole split amounts and applied paging while drafts change | Yes | Rename only affected form controls; existing flow, money, authorization, recovery and privacy assertions retained. |
| confirmed save and void return to the applied history without changing its draft controls | Yes | Rename only affected form controls; existing flow, money, authorization, recovery and privacy assertions retained. |
| a newer applied filter suppresses a gated old history outcome (error) | No | Body unchanged; reviewed create initialization through startCapture or denied/unsupported entry. |
| a newer applied filter suppresses a gated old history outcome (success) | No | Body unchanged; reviewed create initialization through startCapture or denied/unsupported entry. |
| history retains a selected category through a reference failure and explicit retry | Yes | Rename only affected form controls; existing flow, money, authorization, recovery and privacy assertions retained. |
| initial voided Edit offers keyboard-reachable read-only Detail without a mutation | Yes | Rename only affected form controls; existing flow, money, authorization, recovery and privacy assertions retained. |
| initial Edit read recovery is explicit, focused and keyboard operable without writes | Yes | Rename only affected form controls; existing flow, money, authorization, recovery and privacy assertions retained. |
| route changes focus the page heading once and confirmed void uses that heading | Yes | Rename Save/Discard; retain route, async-focus and void assertions. |
| purchase create, metadata and split edits, void and retained history work with exact strings | Yes | Rename Notes/Save/Split; exact create, metadata-only PATCH, split and void assertions retained. |
| maximum exact money, compatible kinds, zero and nullable timestamp are deliberate | Yes | Rename form fields and In; explicitly open More for each new kind. All exact-money, zero and timestamp payloads remain. |
| invalid direction preserves text and linked error summary focuses the right advanced field | Yes | Rename fields/In/Kind/Save; keep both counterparties and exact-time error focus. |
| Category initial/refresh failures and optional method failure recover without clearing the draft | Yes | Rename only affected form controls; existing flow, money, authorization, recovery and privacy assertions retained. |
| uncertain create keeps its exact draft across every inspection action (abort) | Yes | Rename Amount/Notes/Save in all four outcomes; preserve exact draft, disabled Save, keyboard confirmation, inspection and deliberate resend assertions. |
| uncertain create keeps its exact draft across every inspection action (malformed) | Yes | Rename Amount/Notes/Save in all four outcomes; preserve exact draft, disabled Save, keyboard confirmation, inspection and deliberate resend assertions. |
| uncertain create keeps its exact draft across every inspection action (500) | Yes | Rename Amount/Notes/Save in all four outcomes; preserve exact draft, disabled Save, keyboard confirmation, inspection and deliberate resend assertions. |
| uncertain create keeps its exact draft across every inspection action (503) | Yes | Rename Amount/Notes/Save in all four outcomes; preserve exact draft, disabled Save, keyboard confirmation, inspection and deliberate resend assertions. |
| pending save can finish after navigation without pulling the user back | Yes | Rename only affected form controls; existing flow, money, authorization, recovery and privacy assertions retained. |
| two-tab logout and account replacement purge a pending financial draft before a late response | Yes | Rename only affected form controls; existing flow, money, authorization, recovery and privacy assertions retained. |
| direct routes stay neutral, scoped requests use no-store, and only visible history is accessible at all widths | No | Body unchanged; reviewed create initialization through startCapture or denied/unsupported entry. |
| inactive references preserve history and an ordinary complete set works without fallback | Yes | Rename Discard/refresh/Save; open More before inspecting inactive payment method. Keep readonly allocation and minimal PATCH assertions. |
| viewer deep link requires an explicit ledger choice and cannot open mutations | No | Body unchanged; reviewed create initialization through startCapture or denied/unsupported entry. |
| real SDK rotation preserves the continuously mounted financial draft | Yes | Rename only affected form controls; existing flow, money, authorization, recovery and privacy assertions retained. |
| expired refresh outage hides financial values then restores the same draft after verification | Yes | Rename only affected form controls; existing flow, money, authorization, recovery and privacy assertions retained. |
| unsupported exact-integer browsers show a fixed message and cannot dispatch financial writes | No | Body unchanged; reviewed create initialization through startCapture or denied/unsupported entry. |
| stale gated history cannot replace a newer same-ledger page or draft | Yes | Rename only affected form controls; existing flow, money, authorization, recovery and privacy assertions retained. |
| 403 preserves a disabled draft, while malicious error text never becomes explanation | Yes | Rename only affected form controls; existing flow, money, authorization, recovery and privacy assertions retained. |
| resource authorization loss closes all private presentation (resource401) | Yes | Rename only affected form controls; existing flow, money, authorization, recovery and privacy assertions retained. |
| resource authorization loss closes all private presentation (scope404) | Yes | Rename only affected form controls; existing flow, money, authorization, recovery and privacy assertions retained. |
| restyled History preserves the scroll surface while appending and opens responsive Detail | No | Body unchanged; reviewed create initialization through startCapture or denied/unsupported entry. |
| restyled entry keeps exact split balance, accessible errors and responsive Save actions | New | New: exact partial/balanced split, invalid sum sends no write, 320–1440px layout/touch targets/action position, collapsed-field error focus and exact saved payload. |

### `frontend/tests/e2e/reports.spec.ts`

Every report test enters create through `startReport` → `startCapture`, or directly
through `startCapture`, before navigating to Reports.

| Test | Changed? | Reason |
| --- | --- | --- |
| two currencies retain exact split/Unclassified totals and accessible responsive category presentation | No | Body unchanged; shared create initialization remains compatible. |
| month draft applies explicitly, invalid month focuses its error and refresh retains draft edits | No | Body unchanged; shared create initialization remains compatible. |
| empty, genuine zero and 409 are distinct, sanitized and explicitly recoverable | No | Body unchanged; shared create initialization remains compatible. |
| cooldown guards all actions, retains focus and waits for one explicit retry | No | Body unchanged; shared create initialization remains compatible. |
| superseded and navigation-aborted gated report responses cannot publish stale totals or denial | No | Body unchanged; shared create initialization remains compatible. |
| Reports navigation preserves a financial draft and scope loss removes private controls and totals | Yes | Rename retained transaction Amount; keep exact value, zero writes and scope-loss assertions. |
| long exact report values fit narrow and desktop widths without page overflow | No | Body unchanged; shared create initialization remains compatible. |

### `frontend/tests/e2e/targets.spec.ts`

| Test | Changed? | Reason |
| --- | --- | --- |
| dirty selection and navigation retain only same-scope draft | Yes | Rename resumed transaction Amount; keep exact retained value, target selection/discard and zero-write assertions. |

The other four Targets tests use target forms only; no transaction create/edit flow.
Auth, Shell and financial-privacy diagnostic specs do not use the transaction form.

### `frontend/tests/backend/transactions-backend.spec.ts`

Included separately because these browser flows also touch the form (or its denied/SSR
routes). The API-only case is listed to make the file audit complete.

| Test | Changed? | Reason |
| --- | --- | --- |
| real purchase, minimal and split PATCH, provenance and deliberate void persist with audit | Yes | Rename form labels/Save/Split as used; keep exact persistence, denied writes, audit/provenance and private-state assertions. |
| exact maximum, zero kinds, methods, null clearing and UTC microseconds traverse real persistence | Yes | Rename fields, Out/In, Kind and Save; open More before payment method and each kind; all database/wire assertions retained. |
| fresh JWT membership and reference authority deny without any financial changes | No | No form selector change needed; API-only authorization or viewer/neutral SSR proof unchanged. |
| inactive pairs, deficient history and more than one hundred allocations remain honest and editable | Yes | Rename controls; open More before another actor's empty-method hint; keep historical eligibility, 101-allocation repair and provenance assertions. |
| actual viewer presentation is read-only and server HTML and RSC contain no private financial content | No | No form selector change needed; API-only authorization or viewer/neutral SSR proof unchanged. |
| an acknowledged create with a lost response remains uncertain through inspection until deliberate resend | Yes | Rename form labels/Save/Split as used; keep exact persistence, denied writes, audit/provenance and private-state assertions. |
| late real create delivery cannot take over a newer view (navigation-success) | Yes | Rename form labels/Save/Split as used; keep exact persistence, denied writes, audit/provenance and private-state assertions. |
| late real create delivery cannot take over a newer view (account-success) | Yes | Rename form labels/Save/Split as used; keep exact persistence, denied writes, audit/provenance and private-state assertions. |
| late real create delivery cannot take over a newer view (account-error) | Yes | Rename form labels/Save/Split as used; keep exact persistence, denied writes, audit/provenance and private-state assertions. |
| stale actual history cannot replace a newer page or its retained draft | Yes | Rename form labels/Save/Split as used; keep exact persistence, denied writes, audit/provenance and private-state assertions. |
| a concurrent real void rejects stale financial PATCH without deleting allocations | Yes | Rename form labels/Save/Split as used; keep exact persistence, denied writes, audit/provenance and private-state assertions. |
| tampered displayed role cannot override the actual viewer or revoked membership | Yes | Rename form labels/Save/Split as used; keep exact persistence, denied writes, audit/provenance and private-state assertions. |

### Capture spec

- `mobile › capture Task 09 synthetic screen baselines` — changed: adds create-empty,
  create-validation-error, edit-with-split and void-confirmation at 390×844.
- `desktop › capture Task 09 synthetic screen baselines` — changed: adds the same four
  states at 1440×900. Void is canceled; edit/create drafts are discarded without writes.
- Existing Login, Ledger select, History, mobile filters, Detail, Reports and Targets
  captures remain. Total expected output: 21 synthetic PNGs (eight newly requested).
  Exact split values, hero amount, focused validation/Cancel, zero writes, bearer and
  credential-free screenshot checks remain explicit.

## Every changed unit test

Parameterized entries include all variants. Unchanged tests are omitted from this
section; the complete unit suite was run.

| File | Test | Change |
| --- | --- | --- |
| `transaction-allocation-editor.test.tsx` | single explicit selection assigns full exact amount; Split preserves it and row add/remove focuses | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-allocation-editor.test.tsx` | fallback assignment is explicit, preserves ordinary rows and increases existing fallback exactly | Expect the new single live balance copy; retain exact fallback arithmetic and ordinary row values. |
| `transaction-allocation-editor.test.tsx` | one live split balance updates exact amounts while typing, including sub-cent overages | New: $40/$54.75 → Balanced → $0.0001 over → incomplete; exactly one live status. |
| `transaction-allocation-editor.test.tsx` | balance presentation preserves the maximum exact magnitude and tolerates an unfinished currency | New: maximum 15-digit whole magnitude and $0.0001 difference remain exact; unfinished currency renders safely. |
| `transaction-form.test.tsx` | defaults and controlled exact text produce complete create with one full Category | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-form.test.tsx` | entry uses shared controls in reading order and keeps secondary fields in More | New: DOM reading order, shared MoneyInput, all More fields, EUR ledger default, native required markers, icon action and removed invariant copy. |
| `transaction-form.test.tsx` | hidden %s errors open More and retain linked focus | New (Kind, Currency, Notes, Source): hidden errors expand More, focus summary then exact control, and dispatch zero writes. |
| `transaction-form.test.tsx` | failed submit focuses linked summary and preserves fields; advanced invalid instant expands | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-form.test.tsx` | create body errors link to a visible explanation and focusable target | Rename labels; expect More open because the oversized Notes field now lives there; retain linked body explanation, focus and zero writes. |
| `transaction-form.test.tsx` | fresh edit metadata PATCH omits allocation set; equal save sends no request | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-form.test.tsx` | Category refresh failure keeps draft and blocks positive submit until recovery | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-form.test.tsx` | direction change preserves both counterparty values and reports incompatible kind | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-form.test.tsx` | explicit latest load confirms dirty replacement and nullable clear sends null | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-form.test.tsx` | pre-submit metadata PATCH omits unchanged historical content (case %#) | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-form.test.tsx` | pre-submit still rejects unchanged deficient classification and changed over-limit text | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-recovery.test.tsx` | unknown create survives inspection, editing and Cancel-first resend (case %#) | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-recovery.test.tsx` | beforeunload warns for dirty state, explicit discard cancels safely and sign-out purges first | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-recovery.test.tsx` | uncertain PATCH reviews latest separately and requires a new deliberate save without adopting matches | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-recovery.test.tsx` | navigation and account change after save resolves invalidate its redirect permission | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-recovery.test.tsx` | known 422 associates a safe local error (case %#) | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-recovery.test.tsx` | fresh observed voided detail blocks editing and another PATCH while preserving rejected text | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-recovery.test.tsx` | stale form callback cannot save a replacement draft | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-recovery.test.tsx` | latest membership role is checked even before its React observation | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-selectors.test.tsx` | payment options preserve distinct IDs, safe masked type and original inactive reference | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `transaction-selectors.test.tsx` | failed and empty payment lookups differ and neither invents Cash | Rename only affected control selectors; existing financial, draft, recovery, focus and authorization assertions retained. |
| `ui-foundation.test.tsx` | segmented direction uses a named native radio group and preserves disabled state | Add fieldset ID/aria-invalid/aria-describedby assertions; keep radio/disabled behavior checks. |

## Supervisor Playwright commands

Run from the repository root, outside the restricted browser-launch sandbox.
Both configured projects run the transaction/report/target flows on mobile and desktop.
The capture spec itself defines both sizes, so use one project to avoid duplicate PNG writes.

```sh
export NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co
export NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only
export PEI_BACKEND_ORIGIN=http://127.0.0.1:8103
pnpm --filter frontend build
pnpm --filter frontend exec playwright test tests/e2e/transactions.spec.ts tests/e2e/reports.spec.ts tests/e2e/targets.spec.ts
pnpm --filter frontend exec playwright test tests/e2e/zz-baseline-capture.spec.ts --project=desktop-chromium
```

The changed real-backend browser spec needs the existing disposable PostgreSQL/JWT
fixture runner, as documented in `docs/validation/pei-025.md`. With its guarded
`PEI_TEST_DATABASE_URL` configured, run:

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_transaction_e2e.py -q
```

No remote commands, Git writes, browser execution, physical-device tests or screen-reader
certification were performed. Visual screenshots and actual Playwright outcomes remain
for the supervisor. The work-state write tool required approval and was unavailable
under the never-approve policy; the worker was not restarted.

Proposed commit: `style(frontend): restyle transaction entry with shared controls`
