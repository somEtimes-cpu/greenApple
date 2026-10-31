# UI polish (D3 follow-ups) + real review count

User-approved ticket; baseline `27501f0`, branch `codex/ui-polish-review-count`.
Scope: this worktree only; supervisor owns Git. Proposal/transaction feature directories stay untouched.
Inherit D1–D4 tokens, spring/feel rules, reduced preferences, exact money, privacy, ≥44px targets and accessibility.
This ticket explicitly supersedes D3's carousel and D1's deferred count; no other product decision changes.

## Presentation
- Reports filters Money in through `isZeroMoney`, extracted into the existing exact format-money helper; never Number/float.
- Empty Money in shows “No money in this month.”; Money out's BarList remains unchanged.
- Shared InstrumentPanel uses a compact phone grid: Out/In first row, Net full-width second row; desktop stays three columns.
- DOM order stays Out/In/Net at every width. Exact readouts wrap anywhere; remove carousel CSS and its redundant tab stop.
- Targets adds an empty-state layout: text/action on one desktop row, compact phone stack; preserve editor and focus.

## Review count and ownership
- Evidence reads owns GET `/api/v1/ledgers/{ledger_id}/evidence/review-count` → strict `{count: int}`.
- Require viewer membership; existing evidence error handling supplies neutral 404 and no-store responses.
- One ledger-scoped `count(*)` over pending proposals with non-null evidence bundle; same-ledger FK and unique pending index make this a bundle count.
- Verify the existing partial index supports this query; no migration or data writes.
- A small hook follows D2's abort, epoch/user/ledger checks, purge and 401/403/404 scope rejection.
- One shell read feeds both navigation surfaces; positive counts alone show a leaf-soft chip with the link name “Receipts, N to review”.
- Fetch on ledger load and receipt route boundary changes; existing review onSettled callback publishes through the existing external-store primitive.
- No polling, bundle fan-out, persistence, financial URLs or logged payloads. Failures silently remove the chip.
- Deploy backend before frontend (404 rejects scope); old clients remain compatible. Roll back frontend first; no data rollback.

## Plan and proof
1. Implement evidence count plus authorization, accuracy, one-query/index tests and all three route inventories.
2. Implement shared layout, canonical-zero filtering, target spacing and count hook/navigation wiring.
3. Add unit tests and desktop/mobile cases to reports, targets, transactions, shell and evidence e2e specs.
4. Run required frontend checks, focused backend checks and full backend suite on supervisor B DB/Redis 14 only.
5. Self-review security, resource bounds, affected callers and tests; supervisor performs independent review/browser execution.

## Listed assertion changes (baseline line numbers)
- `frontend/tests/unit/instrument-panel.test.tsx:25`: carousel list tabIndex 0 → noninteractive list (-1); preserve its labelled definition list and DOM order.
- `frontend/tests/e2e/reports.spec.ts:496–500`: remove carousel tabindex, snap and ArrowRight/scrollLeft assertions; retain title-motion guards and add all-readout visibility checks.
- `frontend/tests/e2e/transactions.spec.ts:1339–1340`: replace snap/tabindex assertions with grid/Net visibility; retain overflow, sticky/title guards.
- Backend route-inventory equalities: `test_transaction_models.py:99`, `test_ledger_access_http.py:670`, `test_tenant_harness_http.py:379,419` gain only the count GET route.
- `frontend/tests/unit/monthly-report-view.test.tsx:347,350,364–369`: incoming count 4 → 2; names/amounts omit zero-inflow rows; all Money out expectations stay.
- `frontend/tests/e2e/reports.spec.ts:362,365,370`: incoming count 4 → 2, Unclassified/zero amounts absent only from Money in; `proposal-support.ts:231` navigation locator accepts the count suffix.
- Other tests are additive; any further changed existing assertion must be recorded before completion.
