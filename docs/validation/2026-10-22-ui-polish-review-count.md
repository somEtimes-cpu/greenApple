# UI polish and review-count validation — 2026-10-22

Baseline: `27501f0`; working branch: `codex/ui-polish-review-count`.
Ticket implementation is complete; independent supervisor review and browser execution remain.

## Decisions and review

- Phone instruments use Out/In columns followed by full-width Net. Desktop keeps three columns; the DOM order never changes. Values wrap within their readout, including 34 integer digits. No snap code remains.
- Reports uses the existing exact-money module's string zero predicate. Backend money, Money out and currency separation are unchanged.
- The count is a single `count(*)` of same-ledger pending proposals with a non-null bundle. Same-ledger FK and the unique pending-bundle index establish one counted row per bundle.
- The real PostgreSQL EXPLAIN test uses `uq_transaction_proposals_pending_bundle` with 500 completed proposals and a small pending set. This index is not ledger-leading/covering; the planner also has the existing ledger index. No index migration or forced planner configuration is added.
- The hook is mounted once per workspace shell. Both navigation surfaces consume the result. Existing `onSettled` publishes a data-free notification through the existing external-store primitive. No polling or per-bundle fetches.
- Self-review traced membership/error mapping, SQL ledger predicates, same-ledger integrity, abort/current-owner checks, auth/session purge, request cardinality and every affected caller. No financial writes, storage access, new dependencies or ADR-worthy deviations.
- Backend must ship before frontend because a missing endpoint's 404 deliberately rejects the workspace, as required. Roll back frontend first; no data rollback.
- No edits to the other worktree, proposal/transaction feature directories, baseline capture spec or Git state.

## Files

- `backend/app/evidence/http.py` — Viewer-authorized review-count route with the existing private response/error boundary.
- `backend/app/evidence/reads.py` — Typed count projection and one ledger-scoped count query.
- `backend/tests/test_evidence_review_count_http_postgres.py` — Real JWT/membership, status accuracy, null-bundle exclusion, query/index and strict-contract coverage.
- `backend/tests/test_ledger_access_http.py` — Route inventory includes the new GET.
- `backend/tests/test_tenant_harness_http.py` — Both route inventories include the new GET.
- `backend/tests/test_transaction_models.py` — Method inventory includes the new GET.
- `docs/superpowers/specs/2026-10-22-ui-polish-review-count-design.md` — 40-line design, rollout/rollback and full list of changed existing assertions.
- `frontend/app/auth-view.tsx` — Mount one workspace count hook and supply the shared shell.
- `frontend/app/globals.css` — Phone instrument grid/wrapping, compact target empty state and nav chip placement; remove snap rules.
- `frontend/components/app-shell.tsx` — Pass a single count to sidebar and tab bar.
- `frontend/components/ui/format-money.ts` — Extract the exact zero predicate for formatting and report filtering.
- `frontend/components/ui/instrument-panel.tsx` — Remove the obsolete carousel tab stop; retain the labelled definition list.
- `frontend/components/ui/navigation.tsx` — Reuse Chip and include positive count in Receipts link names.
- `frontend/features/evidence/api.ts` — No-store count read using the existing ledger path validation.
- `frontend/features/evidence/contracts.ts` — Strict nonnegative safe-integer count contract.
- `frontend/features/evidence/evidence-view.tsx` — Notify from the existing accepted/rejected callback.
- `frontend/features/evidence/use-review-count.ts` — Abort, purge, stale-result rejection and event/route refresh; no polling or retained global private state.
- `frontend/features/reports/monthly-report.tsx` — Filter exact zero inflows and show the quiet empty line; preserve Money out.
- `frontend/features/targets/monthly-targets.tsx` — Identify the uncomplicated empty reference for compact layout.
- `frontend/tests/e2e/evidence.spec.ts` — Accepted/rejected proposal actions refresh the nav count.
- `frontend/tests/e2e/proposal-support.ts` — Mock the count from pending evidence and navigate with its accessible suffix.
- `frontend/tests/e2e/reports.spec.ts` — Replace carousel/zero-row expectations; cover filtered inflows and 34-digit responsive instruments.
- `frontend/tests/e2e/shell.spec.ts` — Count accessibility, tokens, route refresh, quiet failures, sign-out and pointer targets.
- `frontend/tests/e2e/targets.spec.ts` — Compact phone stack/desktop row and existing keyboard focus.
- `frontend/tests/e2e/transaction-support.ts` — Default count mock for existing browser flows.
- `frontend/tests/e2e/transactions.spec.ts` — Replace carousel expectations; cover History Net and exact long readouts.
- `frontend/tests/unit/evidence-review-count.test.tsx` — Strict contract, single shared request, scope purge/races, rejection, quiet failure, refresh and no polling.
- `frontend/tests/unit/format-money.test.tsx` — Exact zero variants, tiny nonzero, 34-digit and invalid-string cases.
- `frontend/tests/unit/instrument-panel.test.tsx` — Remove redundant tab-stop expectation while preserving order, precision and motion coverage.
- `frontend/tests/unit/monthly-report-view.test.tsx` — Listed zero-inflow changes plus empty and tiny/large-value coverage.
- `frontend/tests/unit/monthly-target-security.test.tsx` — Compact empty layout retains one DOM order, quiet action and inline focus checks.
- `docs/validation/2026-10-22-ui-polish-review-count.md` — this validation/handoff ledger.

## Listed changes

All line numbers below refer to baseline `27501f0`, not shifted working-copy lines. No other existing assertion was weakened or removed.

| File | Assertion line(s) | Change |
| --- | --- | --- |
| `frontend/tests/unit/instrument-panel.test.tsx` | 25 | Readout list tabindex 0 → -1; obsolete carousel keyboard stop removed. |
| `frontend/tests/unit/monthly-report-view.test.tsx` | 347, 350, 364–369 | Incoming rows 4 → 2; names and exact values exclude zero-inflow categories; Money out stays intact. |
| `frontend/tests/e2e/reports.spec.ts` | 362, 365, 370 | Incoming rows 4 → 2; Unclassified/zero-value rows absent only from Money in. |
| `frontend/tests/e2e/reports.spec.ts` | 496, 497, 500 | Remove carousel tabindex, snap and ArrowRight/scrollLeft assertions; replace with grid, no overflow and Net visibility. Title-motion expectations stay. |
| `frontend/tests/e2e/transactions.spec.ts` | 1339, 1340 | Replace carousel snap/tabindex with grid and Net visibility; sticky/overflow/title assertions stay. |
| `backend/tests/test_transaction_models.py` | 99 | Route/method inventory gains only GET review-count. |
| `backend/tests/test_ledger_access_http.py` | 670 | Route inventory gains review-count. |
| `backend/tests/test_tenant_harness_http.py` | 379, 419 | Both route inventories gain review-count. |

Supporting locator change: `frontend/tests/e2e/proposal-support.ts:231` accepts the Receipts count suffix. Test names describe the updated behavior; remaining test edits are additive.

## Unit and static results

- `pnpm install --frozen-lockfile`: passed in this worktree; lockfile unchanged.
- Frontend `format:check`, `lint`, `typecheck`: passed. Type generation used synthetic auth configuration and a loopback backend origin; no build.
- Frontend `test`: **62 files / 1,013 tests passed**, including unchanged D3/D4 motion-policy guards.
- Exact-money focused regression: **79 passed**. An inverted Money-in zero predicate was caught by the report tests, then restored byte-for-byte.
- Backend `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy app tests`: passed (270 formatted files, 267 typed source files).
- Focused backend count + three route-inventory suites: **85 passed**.
- The default uv cache was sandbox-inaccessible; subsequent commands used `UV_CACHE_DIR=.uv-cache` under backend. An initial fixture omitted required proposal completion timestamps; it was corrected. Every PostgreSQL test session requires a freshly reset database.

## Backend full suite

**3,169 passed, 32 failed, 2 warnings** in 856.15s (exit 1). Test database: `pei_supervisor_b_test` at 127.0.0.1:55432; Redis: 127.0.0.1:56379/14 only. Database reset immediately before the full run with the user-specified Docker command.

### Sandbox failures, separately listed

All 32 use `tests/acceptance_process.py:112`'s pre-launch process-ownership scan. The six direct process tests report `PermissionError: [Errno 1] Operation not permitted: 'ps'`; the privacy wrappers sanitize that failure as `runner_error` (or a failed baseline). No ownership/privacy guard was bypassed or weakened. Re-run these under the supervisor's unsandboxed runner.

- `tests/test_acceptance_process.py::test_command_owns_ordinary_and_detached_descendants[timeout]`
- `tests/test_acceptance_process.py::test_command_owns_ordinary_and_detached_descendants[success]`
- `tests/test_acceptance_process.py::test_command_owns_ordinary_and_detached_descendants[failure]`
- `tests/test_acceptance_process.py::test_command_owns_ordinary_and_detached_descendants[interruption]`
- `tests/test_acceptance_process.py::test_command_owns_ordinary_and_detached_descendants[uncooperative]`
- `tests/test_acceptance_process.py::test_launch_failure_is_sanitized_without_exception_context`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[setup-long]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[setup-full]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[validation-long]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[validation-full]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[operation-long]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[operation-full]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[commit-long]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[commit-full]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[observer-long]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[observer-full]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[cleanup-long]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[cleanup-full]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[scanner-long]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[scanner-full]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[interrupt-long]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[interrupt-full]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[exit-long]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[exit-full]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[skip-long]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[skip-full]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[passing-long]`
- `tests/test_frontend_transaction_privacy.py::test_native_financial_failure_reports[passing-full]`
- `tests/test_frontend_transaction_privacy.py::test_financial_native_disclosure_is_detected_and_restored`
- `tests/test_frontend_transaction_privacy.py::test_browser_financial_failure_artifacts[baseline]`
- `tests/test_frontend_transaction_privacy.py::test_browser_financial_failure_artifacts[artifact]`
- `tests/test_frontend_transaction_privacy.py::test_browser_financial_failure_artifacts[suppressed]`

## Browser tests written, not executed

Seven new scenarios, each discovered in desktop and mobile projects (14 cases), plus the listed existing-spec updates:

- Reports: exact-zero filtering/quiet empty line; every currency's Net and 34-digit readouts at 320/375/390/430/1440px.
- History: Net/DOM order and exact 34-digit values at the same widths.
- Targets: compact 320/430px stack, 1440px row and keyboard focus in the same inline editor.
- Shell: positive/zero/failed counts, accessible names, leaf token, 44px hit targets, route refresh and sign-out.
- Evidence: refresh after accepted and rejected proposals without per-row proposal reads.

Playwright discovery: **172 cases in six specs**; `--list` does not run browsers. Handoff assigns browser execution to the supervisor; no `next build`, `make check-frontend` or `make test-e2e` was run.

Supervisor command from this worktree, after preparing its production build/server environment:

```sh
pnpm --filter frontend exec playwright test tests/e2e/reports.spec.ts tests/e2e/targets.spec.ts tests/e2e/transactions.spec.ts tests/e2e/shell.spec.ts tests/e2e/evidence.spec.ts tests/e2e/proposal-review.spec.ts
```

## Proposed commit

`fix(ui): polish summaries and targets and show real receipt review counts`
