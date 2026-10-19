# PEI-027 Monthly Basic Cash-Flow Report Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Return and display exact selected-month cash flow and category totals, separately by currency.

**Architecture:** A scoped PostgreSQL aggregate service publishes a strict report through one authenticated endpoint. A separate in-memory report controller consumes the existing workspace's explicit scope lifecycle and authenticated API, preserving financial drafts and uncertainty semantics. Reuse the current portable architecture and approved neutral/pastel shell.

**Tech Stack:** Existing Python 3.12/FastAPI/Pydantic v2/SQLAlchemy 2/psycopg/PostgreSQL; Next.js App Router/React/strict TypeScript/Zod; pytest/Vitest/Playwright. No new dependencies.

**Spec:** [Human-approved written design](../specs/2026-10-16-pei-027-monthly-report-design.md), source checkpoint `c6e7536a5c32fe5c49f4503529aa0b414fd0ff8f`; read it with this plan. Human “Continue” approved this implementation plan at `626ad7f52727dc5bd0101df85e5107d99ffd81c4`. **Execution bootstrapped; tests and implementation not yet started.**

## Global Constraints

- “No FX, AI/Decision-1, schema/migration, infrastructure, dependencies, trends, merchant/payment breakdown, export or unrelated workspace refactor is included.”
- “Keep all four fractional places; never apply currency-specific rounding or FX.”
- “A valid zero transaction has no allocations and still counts.”
- “Currencies sort by code ascending; category rows sort by canonical UUID ascending.”
- “Success and failures use `Cache-Control: no-store`.”
- “Use one fresh clean PostgreSQL/psycopg transaction, REPEATABLE READ / READ ONLY, UTC, existing 5s lock and 10s statement timeouts.”
- “No report values, months or IDs enter navigation URLs, history state, browser storage, logs, telemetry or captures.”
- “Human functional acceptance: NOT RUN. Monitor: PAUSED.” Mac runtime hold stays in force; only Dell executes checks. No automatic PEI-028 follow-on, main merge, deployment or deletion.

## Review Focus

- Invalid ledger timezone: show an initialization error, never silently select browser/UTC month (Task 2).
- Category rename/deactivation during reads: all labels, flags and amounts come from one snapshot; money stays included (Task 1).
- Browser Strict Mode, SSR and navigation remount: no render-time work, leaked subscriptions or duplicate current initial loads; cancelled probe work cannot publish (Task 2).
- Permission failure racing a scope switch: an obsolete failure cannot lock/purge the new scope (Task 2).
- Small positive and negative fractions at the aggregate boundary: exact strings, no negative zero or ambient Decimal rounding (Tasks 1–2).

## Ownership and execution discipline

Lead orchestrates existing chosen method: Mac implementer source work, Dell runtime/testing, separate fresh unit and security-test authors, Sol/high design/quality review and fresh Astra/high security review. No additional planning workers. Lead does not run repository checks or manufacture runtime evidence.

Fresh unit author exclusively owns `backend/tests/test_monthly_report_contracts.py`, `backend/tests/test_monthly_report_service_postgres.py`, `frontend/tests/unit/monthly-report.test.ts`. Fresh security author exclusively owns `backend/tests/test_monthly_report_security_http_postgres.py`, `frontend/tests/unit/monthly-report-security.test.tsx`. Implementer owns production files, rendered/e2e coverage and documentation; independent files are preserved and corrections go to their authors through the lead.

Authors write tests before implementation. Lead serializes every shared-checkout Git/index/ref operation, pins/publishes a test-only checkpoint and assigns focused Dell RED. Actual missing behavior must fail; absent tools/database/setup are not RED evidence. Keep future-module imports inside relevant tests rather than breaking collection; the first backend RED exercises the existing app's missing report route. Only after lead reconciles RED does Mac product implementation start. Repeat RED/GREEN for the frontend deliverable. Never add unused stubs to make a test checkpoint importable.

Keep isolated Mac checkout, `codex/pei-027-monthly-report`, original Mac `4b5de79`, Dell main/frozen `93016d3` and ignored artifacts intact. Use explicit staging, per-command disabled hooks and ordinary FF publication; no forced ref changes or cleanup. Review commits by task, then exact whole-feature range from `f335257ad7d8ea2bf2765a94b1035fe5b05e1de7`.

---

### Task 1: Authorized exact monthly aggregate

**Files:** Create `backend/app/reports/contracts.py`, `backend/app/reports/service.py`, `backend/app/reports/http.py`; modify only router/error registration in `backend/app/main.py`. Independent tests: the three backend files assigned above. Reuse `transaction_api_setup`, `AggregateSetup`, `snapshot_aggregate_database`, `tenant_support.auth_headers` and private assertion helpers; issue report GETs directly through the existing test client, not the transaction-path-only `call()` helper.

**Interfaces:**

- `reports/contracts.py`: `MonthString`, `CountString`, `AggregateMagnitude`, `AggregateSignedMoney` are strict validated string aliases; frozen/private-repr/extra-forbid Pydantic models `CategoryReport`, `CurrencyReport`, `MonthlyReport`. Export `parse_month(value: object) -> str`, `month_bounds(month: str) -> tuple[date, date]`, `format_report_money(value: Decimal, *, signed: bool = False) -> str`, and payload-free `InvalidReportRequest`, `ReportStateConflict`, `ReportUnavailable` exceptions. Invalid month input raises `InvalidReportRequest`; invalid stored money passed to the formatter raises `ReportStateConflict`.
- `reports/service.py`: `get_monthly_report(*, access: LedgerAccess, session: Session, month: str) -> bytes`, revalidating month and viewer minimum role. Consumes existing `Transaction`, `TransactionAllocation`, `Category`, `LedgerAccess`, `require_minimum_role` and `database_unavailable` public modules; no private transaction-resource imports.
- `reports/http.py`: export `router`, `ReportHTTPError`, `report_error_response(request: Request, exc: Exception) -> JSONResponse` (async), following current threadpool/session/error-unwind conventions.

**Exact shared wire contract** (frontend Task 2 consumes identically):

```text
MonthlyReport = {month: MonthString, transaction_count: CountString, currencies: CurrencyReport[]}
CurrencyReport = {currency: [A-Z]{3}, transaction_count: CountString,
  inflows: AggregateMagnitude, outflows: AggregateMagnitude, net: AggregateSignedMoney,
  categories: CategoryReport[]}
CategoryReport = {category_id: canonical UUID string, name: current category name,
  direction_scope: "inflow"|"outflow"|"both", is_active: boolean, is_unclassified: boolean,
  inflows: AggregateMagnitude, outflows: AggregateMagnitude, net: AggregateSignedMoney}
```

All fields required, unknown fields rejected. Month exactly ASCII `YYYY-MM`, years 0001–9999, months 01–12. Count canonical unsigned decimal string through 9223372036854775807. Money canonical fixed-four strings, at most 34 integer digits, no exponent/grouping/plus/redundant leading zeros; magnitude nonnegative, net may be negative, zero always `0.0000`. Current category metadata follows existing read contract (name length 1–100); no reclassification or name-based UUID substitution.

- [ ] **1. Write independent failing tests.** Security author adds `test_monthly_report_route_contract`: valid real synthetic JWT/current owner GET with `month=2026-09` must return 200 and the exact empty object below; this yields behavioral RED against the existing route table. Unit author adds `test_month_bounds_extremes`, `test_report_money_exact_and_large`, `test_monthly_report_totals_and_splits`, `test_inconsistent_parent_fails_whole_report` and `test_report_snapshot_and_bounds`. Pin assertions:

```python
assert body == {"month": "2026-09", "transaction_count": "0", "currencies": []}
assert month_bounds("9999-12") == (date(9999, 12, 1), date(9999, 12, 31))
assert format_report_money(Decimal("1999999999999999.9998")) == "1999999999999999.9998"
assert format_report_money(Decimal("-0.0001"), signed=True) == "-0.0001"
```

Parameterize leap/non-leap February, January 0001, invalid months, count/money boundaries and hostile ambient Decimal context. Real PostgreSQL fixtures prove `0.1000 + 0.2000 = 0.3000`, signed net, mixed currencies/legacy codes, parent counts, genuine zero bucket with no categories, stable order and split sums without parent multiplication. Test every kind/status, actual received-month refund/reimbursement, business-date/timestamp disagreement, inactive/renamed/both-direction/Unclassified categories and concurrent metadata changes. Missing/unbalanced/offsetting per-parent allocation errors, orphan/foreign category and incompatible fallback cause whole-report 409; excluded voided/transfer/out-of-month errors do not poison it. Use constrained PostgreSQL fixtures for representable inconsistent states and actual tenant isolation. Exercise orphan/foreign corrupt-row shapes that current FKs make impossible through controlled unit/fake-row validation tests or SQL-scoping assertions; never drop/disable constraints or count rejected fixture setup as product RED.

- [ ] **2. Publish test-only checkpoint and obtain Dell RED.** Dell runs `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_monthly_report_security_http_postgres.py -k test_monthly_report_route_contract -q`. Expect the missing report endpoint to violate 200/contract assertions, not fixture/setup failure. Lead records exact test SHA/output and reconciles before implementation.
- [ ] **3. Implement contracts and service.** Use strict fixed strings; compute inclusive month boundaries without year 10000. PostgreSQL NUMERIC aggregates and isolated Decimal precision handle full 34+4 digits without transaction maximum/precision reuse. Contributing parents are authorized-ledger, confirmed, non-transfer and `occurred_on` in range. Per currency, inflows/outflows sum parent magnitudes by direction; net = inflows − outflows. Category sums use allocations by parent direction; validate each parent's exact allocation set before publication, not only grand-total reconciliation. Count zero parents once; no allocations for zero. Only actual contributing currencies/categories, sorted as specified; no base-currency zero bucket, FX or cross-currency sum.
- [ ] **4. Implement HTTP boundary.** Exact GET `/api/v1/ledgers/{ledger_id}/reports/monthly?month=YYYY-MM`; `require_ledger_role("viewer")` before parsing; exactly one month, no other keys/body, query at most 4096 bytes. Service reads one clean repeatable/read-only snapshot, UTC/5s/10s settings, ledger predicates on every aggregate/join, scoped outer checks for missing references; materialize groups only with a constant query count. No writes, FK weakening, repairs, arbitrary exception masking or private exception logging. Return detached bytes only after transaction completion.
- [ ] **5. Verify errors/isolation and focused GREEN on Dell.** Before any GREEN check, lead serializes an explicit backend product-candidate commit/private FF publication, records it as **UNTESTED CANDIDATE**, and has Dell sync/verify that exact full SHA. Security tests `test_report_roles_and_private_denials`, `test_report_same_token_revocation`, `test_report_auth_first_and_no_writes`, `test_report_failure_privacy`; owner/editor/viewer exact results, A/B separation, absent/nonmember identical private 404, current-token revocation, full unchanged DB snapshot and no foreign labels/IDs. All responses no-store. Exact resource errors: 422 `validation_error` / `Invalid monthly report request.`; 409 `report_state_conflict` / `Stored transaction state requires correction.`; 503 `report_unavailable` / `Monthly report unavailable.` plus `Retry-After: 1`; details `{}`. Existing 400/401/403/404/500 envelopes remain; cancellation propagates. Dell runs the three new backend test files together with `-q`; require all applicable tests pass, no PostgreSQL skips. Lead records task-scoped Sol/high review and reconciles findings; each later fix gets its serialized commit/private FF publication, exact-SHA Dell sync and affected reruns before claiming GREEN.

### Task 2: Scoped monthly report controller and responsive view

**Files:** Create `frontend/features/reports/{contracts.ts,api.ts,controller.ts,provider.tsx,monthly-report.tsx}`, `frontend/app/reports/{layout.tsx,page.tsx}`. Modify `frontend/features/transactions/workspace.tsx` only for the scope seam below; `frontend/app/layout.tsx` for report provider nesting; `frontend/app/transactions/layout.tsx` for Reports navigation; `frontend/lib/api.ts` for two report error-code allowlist entries; `frontend/app/globals.css` for report tokens/layout only. Implementer tests: `frontend/tests/unit/monthly-report-view.test.tsx`, `frontend/tests/e2e/{report-support.ts,reports.spec.ts}`; adapt existing named navigation/form assertions only if necessary. Independent tests remain author-owned.

**Interfaces — define these exports before consuming them:**

- `contracts.ts`: Zod `MonthStringSchema`, `CountStringSchema`, `AggregateMagnitudeSchema`, `AggregateSignedMoneySchema`, `CategoryReportSchema`, `CurrencyReportSchema`, `MonthlyReportSchema`, with corresponding inferred types named exactly as Task 1. Configure jitless Zod as existing boundaries do; reuse public `UUIDSchema`. Export `monthForLedger(now: Date, timezone: string): MonthString`; reject invalid timezone instead of fallback. No monetary arithmetic in frontend schemas/view.
- `api.ts`: `ReportRequest = <T>(options: ApiRequest<T>) => Promise<T>` using existing `ApiRequest`; `loadMonthlyReport(request: ReportRequest, ledgerId: string, month: MonthString, signal?: AbortSignal): Promise<MonthlyReport>` validates ID/month, uses only the prescribed authenticated no-store GET and schema, and rejects an echoed month different from the request as `ApiFailure("contract")`. `reportError(error: unknown): string` returns fixed approved error copy or `Monthly report could not be loaded.`, never server text. Add only `report_state_conflict`/`report_unavailable` to existing shared 409/503 code allowlists.
- Workspace seam in existing `workspace.tsx`: export `WorkspaceScopeOwner = {epoch: number; userId: string; ledgerId: string}`; `WorkspaceScope = {tag: "closed"} | (WorkspaceScopeOwner & {tag: "ready"; ledger: MeResponse["ledgers"][number]})`; `WorkspaceScopeSource = {getSnapshot(): WorkspaceScope; subscribe(listener: () => void): () => void; reject(owner: WorkspaceScopeOwner, reason: "authentication"|"missing"|"permission"): void}`; `useWorkspaceScope(): WorkspaceScopeSource` returns a stable scope-only port. Reuse existing closure `epoch/user/data.ledger`, `publish`, listener pattern and lock/purge paths; keep scope snapshot identity stable between changes. Notify scope listeners synchronously before ordinary React listeners. `reject` verifies current owner before calling existing `lock(true)` for authentication/permission, or existing missing-collection purge/resource-lock handling; never mutates another scope. No transaction operations or draft data cross this seam.
- `controller.ts`: `ReportAuth = Pick<ReturnType<typeof useAuth>, "getSnapshot"|"request">` (type-only import); `ReportResource = {tag:"idle"|"loading"} | {tag:"ready";data:MonthlyReport} | {tag:"failed";error:string}`; `ReportState = {tag:"closed"|"ready";draftMonth:string;appliedMonth:MonthString|null;monthError:string|null;retryAt:number;resource:ReportResource}`. `createMonthlyReportController(auth: ReportAuth, scope: WorkspaceScopeSource)` returns `{getSnapshot():ReportState, subscribe(listener:()=>void):()=>void, connect():()=>void, updateDraftMonth(raw:string):void, applyMonth():Promise<boolean>, refresh():Promise<void>, setNavigation(path:string):void}`. Methods are stable; `connect` owns subscription cleanup. Provider exports `MonthlyReportProvider({children}:{children:ReactNode})` and `useMonthlyReport()` returning `{state:ReportState,getSnapshot,...controller actions}` (excluding connect/subscribe).
- Nest report provider inside existing TransactionWorkspaceProvider; it uses `useWorkspaceScope`, `useAuth`, `usePathname`, committed layout effects and `useSyncExternalStore` with closed SSR snapshot. Closed/purged report state has blank draft, null applied month/error, retryAt 0 and idle resource. `setNavigation` starts one initial read when ready on `/reports`, aborts work away and reloads applied month on return. Root provider lifetime retains only same-scope month controls across navigation, never across privacy/scope changes. Export `MonthlyReportView(): ReactNode` from `monthly-report.tsx` for the report page; layout reuses AuthView/ledger selection/sign-out/draft notice semantics; view consumes `useMonthlyReport`, never transaction history rows.

- [ ] **1. Write independent failing controller/API/lifecycle tests.** Unit author tests `test_monthly_report_api_contract`, `test_month_draft_apply_refresh`, `test_large_signed_wire_money`, `test_initial_month_timezone_and_strict_mode`; security author tests `test_reports_navigation_preserves_financial_draft`, `test_scope_seam_purges_before_notification`, `test_stale_report_success_and_error`, `test_obsolete_denial_cannot_close_new_scope`, `test_report_cooldown_guards_all_actions`. First frontend RED renders the existing TransactionsLayout with the real workspace and established auth/navigation mocks, captures `draftBefore`, and expects the missing Reports link without altering the draft. Future report imports stay test-local so collection succeeds. Pin:

```typescript
expect(screen.getByRole("link", { name: "Reports" }).getAttribute("href")).toBe("/reports");
expect(workspace.getSnapshot().draft).toBe(draftBefore);
```

Use fake clocks/deferred requests, not sleeps; assert invalid draft leaves applied/results intact, editing makes zero requests, exact URL/no-store/schema, no numeric money/count tokens, valid 34-digit values accepted, 35 digits/negative zero rejected, and the default month follows ledger timezone rather than browser date. Invalid timezone shows a fixed initialization error/no automatic request; an explicitly entered valid month remains usable. Strict Mode/SSR tests assert no render-time request and at most one current initial owner; cancelled probe responses cannot publish.

- [ ] **2. Publish separate frontend test-only checkpoint; Dell confirms focused RED.** Run `pnpm --filter frontend exec vitest run tests/unit/monthly-report-security.test.tsx -t test_reports_navigation_preserves_financial_draft`. Require the missing Reports-link assertion to fail, not missing dependencies/collection/setup. Lead reconciles the checkpoint before authorizing product work.
- [ ] **3. Implement the defined seam/controller/API.** Existing synchronous workspace purge-before-signOut and auth observer must also clear the report controller before React publication/provider logout. Bind request ownership to scope epoch/user/ledger, applied month and sequence; check synchronous auth/scope snapshots before actions, success, error and reject. Existing requestApi handles credential revision, cancellation and response schema. Abort superseded/navigation reads; old success/error/denial cannot publish or affect a new scope. Clear results before valid Apply/Refresh; invalid draft preserves old applied/results. Refresh preserves draft. Lock/user/ledger/removal/sign-out clears controls and results; ordinary navigation keeps same-scope controls only. Preserve financial drafts and uncertain mutations. New scope initializes ledger-local month once. 503 clamps Retry-After to existing 1–30s bounds; Apply/Refresh/Retry guard before applied/result reset, drafts remain editable. Preserve deadline across navigation; no scheduled fetch after expiry, one explicit action makes one read.
- [ ] **4. Implement UI/rendered and e2e assertions.** Heading `Monthly cash flow`; labeled month, `Apply month`, `Refresh report`, exact copy `Currencies are shown separately; no currency conversion`. Render currency summaries and category directional amounts as strings, inactive flags/Unclassified and current-label explanation; mobile labeled cards, desktop caption/headers. Loading hides old totals; empty differs from genuine zero; fixed errors/retry/cooldown, first-invalid focus, retained Apply/Refresh focus and status announcements. Report-specific fixture uses predetermined synthetic responses matching backend gold, no JS reimplementation of authoritative aggregation; register only report routes after existing auth/financial fixtures. Named tests cover two currencies/split/Unclassified, invalid month, empty/zero/409, cooldown, gated stale responses, scope purge and draft-preserving navigation. Use named application/form locators, not global framework alerts; no timeout inflation or raw captures.
- [ ] **5. Dell focused GREEN and task review.** Before any GREEN check/build, lead serializes an explicit frontend product-candidate commit/private FF publication, records it as **UNTESTED CANDIDATE**, and has Dell sync/verify that exact full SHA. Run `pnpm --filter frontend exec vitest run tests/unit/monthly-report.test.ts tests/unit/monthly-report-security.test.tsx tests/unit/monthly-report-view.test.tsx`. Build that pinned candidate and run `pnpm --filter frontend exec playwright test tests/e2e/reports.spec.ts --project=desktop-chromium --project=mobile-chromium`. Require no failed/skipped required cases, overflow, stale publication or private persistence; compare full DOM/model purge at synchronous boundaries, not stale React hook captures. Preserve existing financial tests. Lead obtains task-scoped Sol/high review and returns independent test corrections to owners; each later fix gets its serialized commit/private FF publication, exact-SHA Dell sync and affected reruns. Record exact source/evidence revisions throughout.

### Task 3: Exact-revision validation, independent review and handoff

**Files:** Create only final `docs/validation/pei-027.md` after actual evidence; update PEI-027 status/link in `IMPLEMENTATION_PLAN.md` honestly. No harness/controller scripts, CI additions or production instrumentation. Targeted fixes stay in Tasks 1–2's owned files; do not dilute independent tests.

**Interfaces:** Consumes the exact approved endpoint/types/controller above and runtime evidence keyed to full commit SHAs. Produces a concise validation note recording actual commands, counts/failures/skips/warnings, review ranges, source-equivalence carry-forward where applicable and remaining limitations; this is evidence documentation, not an acceptance API or new gate.

- [ ] **1. Dell prepares exact candidate without disturbing retained environments.** Reuse owned `/tmp/pei-026-tests.LyVeNG/source` frontend tools and `/tmp/pei-026-backend.zttki3fv/source` official Python 3.12/PostgreSQL 17.6 environment where safe; verify existing tools and clean source, then scoped Git sync to the pinned candidate. Preserve ignored artifacts/main/frozen source. Runtime only on newly owned synthetic fixture state with existing private 127.0.0.1 `pei_*_test` DB guard/empty-schema checks and exact ownership cleanup. No live IdP/model/real receipt, new service or install by default; report environmental unavailability separately. Existing Playwright owns port 3103/server; retries 0, one worker, trace/video/screenshots off, safe reporter, preserveOutput never. Record owned process/DB lifecycle and final stopped/closed postflight; do not broadly clean resources.
- [ ] **2. Run full relevant checks on Dell only.** From the pinned source in the retained tool environment, with approved guarded `PEI_TEST_DATABASE_URL` for backend, run:

```sh
uv run --frozen --package personal-expense-intelligence-backend ruff check backend
uv run --frozen --package personal-expense-intelligence-backend ruff format --check backend
uv run --frozen --package personal-expense-intelligence-backend mypy --config-file backend/pyproject.toml backend/app backend/tests
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests -q
pnpm --filter frontend lint
pnpm --filter frontend typecheck
pnpm --filter frontend test
pnpm --filter frontend exec next build --webpack
pnpm --filter frontend test:e2e
```

These are existing Makefile/package checks, with the actual PEI-026 validated Webpack build path made explicit; no package/config change. Playwright's existing config starts/stops the just-built production server and runs both desktop/mobile projects. Require applicable PostgreSQL tests execute rather than skip; report every warning/skip honestly. If a retained environment cannot run a check, stop that claim and report the gap, never fabricate GREEN. Do not run root-led or Mac repository checks. Record individual check SHA; later source changes require affected reruns or explicit verified equivalence, never “all tests on final SHA” by assumption.

- [ ] **3. Final reviews and correction loop.** Lead assigns exact `f335257..candidate` range to Sol/high quality/design and fresh Astra/high security review, including scope seam, financial correctness, resource bounds/callers/tests and privacy. Preserve separate test ownership and serialized Git slot. Resolve concrete findings, obtain delta review and affected Dell reruns; reviews do not stand in for tests. No automatic peer dispatch, branch expansion or PEI-028 work.
- [ ] **4. Record and hand off actual evidence.** After actual automated results/reviews, write concise validation note; distinguish every tested SHA and docs-only successor. No private payloads, credentials, raw logs or invented guarantees. Record human functional acceptance NOT RUN, monitor PAUSED, originals/artifacts preserved and Mac runtime hold. Source-review/diff-check/privacy-check, explicitly stage only owned files, commit/push normally, verify remote SHA/clean state; lead presents final report without treating automated passes as human acceptance.

## Inline plan self-review

Spec §§1–4 map to Task 1 and shared constraints; §5 maps to Task 2; every §6 acceptance class maps to independent/rendered/e2e tests and Task 3 evidence. All consumed new types/ports/exports above have producers; actual existing auth/workspace/API/model/test/config entry points were source-inspected. Review Focus is pinned in Tasks 1–2. No product code bodies, new framework, policy waiver or numeric performance promise is included. No unresolved spec conflict found. Human plan approval is recorded above; retain the selected lead/Mac/Dell execution method and assigned test-first sequence.
