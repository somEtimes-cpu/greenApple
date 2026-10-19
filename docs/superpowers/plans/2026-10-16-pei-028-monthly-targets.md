# PEI-028 Monthly Reference Targets Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let authorized members read and explicitly set/edit/clear one exact monthly reference per ledger and currency, without spending comparisons.

**Architecture:** A target-owned PostgreSQL model/service supplies an authenticated selected-pair API with atomic payload-free audit. A separate in-memory target controller/provider uses the existing public workspace scope and shared API client; the responsive `/targets` view reuses the authenticated shell without changing cash-flow or transaction-draft behavior.

**Tech Stack:** Existing Python 3.12/FastAPI/Pydantic v2/SQLAlchemy 2/psycopg/PostgreSQL/Alembic; Next.js App Router/React/strict TypeScript/Zod; pytest/Vitest/Playwright. No new dependencies.

**Spec:** [Written target-only design](../specs/2026-10-16-pei-028-monthly-targets-design.md) and [ADR-0011](../../adr/0011-pei-028-target-only-staging.md), accepted for planning after independent Sol/high design review at `cee1024fedcdb97eacd04a8087d308b362ddd106`. The human approved this written plan at `74a660b451eedaf12c2c6df1ee13b2ccf161f117`.

**Current execution — Task 06, 2026-10-18:** backend persistence and HTTP already
exist at base `ad5a63f`; the remaining frontend workflow and tests are implemented.
The current human assignment uses the light tier: one implementer, one independent
review, local target backend/frontend checks, and supervisor-run Playwright.
This supersedes the historical worker/runtime assignment below for Task 06 only;
financial, privacy and lifecycle requirements remain. The detailed checklist
retains the original design and gate definitions; actual execution and omissions
are recorded in [PEI-028 validation](../../validation/pei-028.md).

## Global Constraints

- “No target-versus-actual, difference, remaining amount, percentage, scoring, progress bar or comparison placeholder is included.” Cash outflows are not personal cost; partial/advance/multi-month reimbursement rules require later design, not this implementation.
- “No category targets, carry-forward, FX/cross-currency total, trend, AI, export, Go, new dependency/infrastructure or unrelated refactor.” PEI-027 report schemas/formulas/controller and financial drafts stay unchanged.
- `target_amount`: strict ASCII full match `(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,4})?`; exact Decimal 0–`999999999999999.9999`, inclusive; reject extra fractional places even trailing zero. “Never round.” Canonical output has four fractional digits, zero `0.0000`; no JS financial arithmetic/Number/parseFloat.
- `month`: exact ASCII `YYYY-MM`, year 0001–9999/month 01–12; stored first-day DATE. Currency `[A-Z]{3}` plus existing pinned `validate_currency`, excluding XTS/XXX; no coercion/FX/rounding. Month/currency immutable on PATCH.
- Notes: strict string/null, trim, blank→null, at most 500 Unicode code points; reject retained Cc/Cs, no normalization/HTML. PATCH omitted notes preserve, null/blank clear.
- One direct-ledger reference per `(ledger_id, month, currency)`; uniqueness `uq_monthly_targets_ledger_month_currency`. Genuine zero ≠ absence ≠ unavailable/unknown. No seed/backfill/initialization.
- Viewer GET; owner/editor POST/PATCH/DELETE. Real JWT/current membership before parsing, independently enforced service minimum, scoped SQL and equal private 404; client membership is not authority.
- READ COMMITTED; GET READ ONLY/mutations READ WRITE; fresh clean inactive non-autocommit PostgreSQL/psycopg root, one Connection, UTC, local 5s lock/10s statement limits. Scoped FOR UPDATE, no ledger-wide lock/version/idempotency/retry framework.
- Atomic `monthly_target.created`/`.updated`/`.cleared` AuditEvent with required IDs/correlation and SQL NULL metadata, no values/month/currency/notes. Detached bytes inside owner; success only after commit returns. Clear removes reference only; no-op preserves timestamps/audit; last writer limits explicit.
- All matched successes/errors `Cache-Control: no-store`. API GET query cap 4096 bytes, POST/PATCH streaming cap 4096 bytes; auth first, strict JSON/keys/media/encoding, private fixed errors from spec §4. DELETE empty body→200 `{"cleared":true}`, not 204.
- “Do not put target amounts, notes, months or IDs into navigation URLs/history, browser storage, logs, telemetry, error details or retained captures.” Only required authenticated API data and specified private durable audit IDs are exceptions. No new target value storage/broadcast; escaped notes only.
- Synchronous purge on privacy/scope/role changes; suppress obsolete success/error/denial. One in-memory draft, explicit dirty selection confirmation, same-scope navigation retention, uncertain writes frozen until explicit readback/review/reconfirmation; no automatic replay.
- Human functional acceptance NOT RUN, Mac runtime hold, monitor PAUSED. No later-ticket work/main merge/force/PR/deploy/exposure/delete/cleanup. Human acceptance is distinct from automated/source progression.

## Review Focus

1. Lost acknowledgement followed by another tab's create/clear: no retry/compensating delete or causation claim from readback (T1 `test_target_lost_ack_preserves_uncertainty`, T3 `test_target_uncertain_readback_requires_reconfirmation`, T4 browser recovery).
2. Old 403/404 after scope or same-ledger role change: cannot lock/purge the new scope or preserve an editor draft for a viewer (T3 `test_target_obsolete_denial_and_role_purge`).
3. Supplementary Unicode notes and lexically over-precise money: 500 code points allowed, 501/Cc/Cs rejected; `1.00000` rejected without rounding (T1 `test_target_original_input_and_notes`, T3 boundary counterpart, T4 rendered errors).
4. Invalid timezone or dirty month/currency Apply: no fallback/automatic fetch/carry-forward and no silent loss of either target or transaction draft (T3 `test_target_selection_initialization_and_dirty_apply`, T4 navigation preservation).
5. Clear/recreate of the same month/currency with a new UUID: stale PATCH/clear cannot touch replacement; old item404 is not ledger-denial proof (T1 race, T2 foreign/missing-item test, T3 `test_target_item_missing_reads_back_without_scope_reject`).

## Source map, ownership and runtime handoff

Planning BASE was exact `cee1024fedcdb97eacd04a8087d308b362ddd106` in isolated
`pei028-monthly-targets`, branch `codex/pei-028-monthly-targets`. At that planning
revision, Alembic head was `20261007_0006` and no target module existed.
Task 06 starts at `ad5a63f` with target backend modules and migration
`20261016_0007` already present; these are unchanged by the frontend completion.
The following is the sole checklist plan, not a second tasks/todo file.

| Deliverable | Cohesive new source | Existing integration seams |
|---|---|---|
| T1 scoped persistence/service | `backend/app/models/monthly_target.py`, `backend/app/monthly_targets/contracts.py`, `backend/app/monthly_targets/service.py`, `backend/alembic/versions/20261016_0007_monthly_targets.py` | `backend/app/models/__init__.py`; public LedgerAccess/role/currency/database-error helpers |
| T2 authenticated HTTP | `backend/app/monthly_targets/http.py` | `backend/app/main.py` router/error registration; existing JWT/ledger dependency |
| T3 strict client/controller | `frontend/features/targets/contracts.ts`, `api.ts`, `controller.ts` | public `useAuth`, `WorkspaceScopeSource`, `MonthStringSchema`/`monthForLedger`, `UUIDSchema`, `frontend/lib/api.ts` allowlist |
| T4 rendered flow | `frontend/features/targets/provider.tsx`, `monthly-targets.tsx`, `confirmation.tsx`, `frontend/app/targets/layout.tsx`, `page.tsx` | root provider nesting, Home/Transactions/Reports navigation, CSS, proxy matcher/exact test |
| T5 evidence | `docs/validation/pei-028.md` | PEI-028 status and spec/plan status only after actual gates |

Reuse existing public `LedgerAccess`, `require_minimum_role`, `require_ledger_role`,
`database_unavailable`, `transactions.currency.validate_currency`; follow owner
patterns in payment_method_service/transaction_service without importing private
parsers/owners/audit producers. Do not reuse the permissive transaction
`parseDraftMoney` for strict target input, nor report aggregate money bounds.
Frontend shared requestApi already accepts DELETE but always parses JSON; only
its 409/503 code allowlists need the three target-specific entries.

Fresh independent unit author owns new backend `test_monthly_target_contracts.py`,
`test_monthly_target_models.py`, `test_monthly_target_migrations_postgres.py`,
`test_monthly_target_service_postgres.py` and frontend `monthly-target.test.ts`.
Fresh independent security author owns new backend `monthly_target_support.py`,
`test_monthly_target_concurrency_postgres.py`, `test_monthly_target_security_http_postgres.py`,
`test_monthly_target_privacy.py`, `monthly_target_privacy_control.py` and frontend
`monthly-target-security.test.tsx`. Paths are under existing `backend/tests/` and
`frontend/tests/unit/`; these are deliberately new files, not existing helpers.
Implementers own production and new rendered/e2e coverage plus exact caller
inventory reconciliations below. Nobody edits/weaken another author's assertions;
suspected fixture/contract corrections go via lead to the original author.

Actual reusable fixtures: `transaction_api_support.transaction_api_setup` yields
`AggregateSetup` with `.engine`, `.client`, `.scenario`, `.pair`, `.token_for` and
`.access(actor="a", *, ledger_id=None) -> LedgerAccess`. It already creates A/B
and shared editor/viewer membership. Its cleanup/witness is transaction-specific,
NOT target ownership. New small target support exposes:

```text
TargetSetup: redacted holder {base: AggregateSetup, targets: set[UUID], audits: set[UUID]}
TargetSnapshot: frozen redacted equality holder {rows: tuple[tuple[object,...],...]}
monthly_target_setup(request: pytest.FixtureRequest) -> Iterator[TargetSetup]  # fixture
target_path(ledger_id: UUID|str, target_id: UUID|str|None=None) -> str
snapshot_targets(engine: Engine) -> TargetSnapshot  # complete ordered rows; redacted repr
```

It wraps the existing fixture without private `_prepare`/`_stack` imports; cleanup
only acknowledged operation-specific target/audit keys before parent teardown.
Use `snapshot_aggregate_database(engine)` for the eight predecessor tables,
`tenant_support.auth_headers`, `assert_same_private_not_found`, real token_for/
mock JWKS and committed role/removal helpers; HTTP calls go directly through
client, not any transaction-only path helper. Use `transaction_support.ensure`/
`private_transaction_failures` with the existing plugin. Follow
[tenant-isolation](../../testing/tenant-isolation.md). No base fixture refactor.

For target HTTP-created keys require actual generated INSERT-key/root/connection
identity, acknowledged driver return and independent committed observer, not
body IDs/audit presence alone. Inspect parameters transiently; retain only owned
keys/counters, redacted holders and fixed diagnostics. Uncertain outcomes cannot
adopt rows for cleanup. Disposable database helpers
`test_payment_method_schema_postgres.owned_database`/`inventory` and
`conftest.migration_config` already exist; use their guarded known-owned lifecycle,
not a new general harness. Lost-acknowledgement tests use a dedicated disposable
database, outside the shared aggregate fixture: unknown rows are never adopted
for row cleanup and cannot obstruct that fixture's parent teardown. Preserve
artifacts; this plan authorizes no broad
cleanup, source-mutating sensitivity framework or operational tool repair.

**Mandatory per-task sequence:** independent tests → serialized test-only commit/
ordinary private FF publication → exact-SHA Dell acquisition → actual behavioral
RED/lead audit → source implementation → serialized UNTESTED candidate publish →
exact-SHA Dell focused GREEN → fresh independent review → scoped fixes and affected
reruns. Missing dependencies/DB/tools, import/collection/setup failures are NOT
RED. Future imports stay inside their selected tests, not module/shared-hook
initialization; never add product stubs to hide collection failure.

All commands below are future Dell-only commands. Worker verifies current owned
retained tools, cached binaries, external venv/Python, no-download/offline guards,
source SHA, fresh empty guarded PostgreSQL and runtime authority at execution.
No old temporary path is live configuration. Root coordinates/audits only, runs
no repo commands. Single serialized Git writer per slot; explicit staging, atomic
test/product/fix commits; normal non-force push only private codex028 after fresh
repository1390407122/owner55880537/private/canonical-ref guards, then separate exact
remote-SHA verification. No runtime acquires an unpublished/dirty candidate.
Stop on denial; no alternate context/permission workaround. Protect original Mac
4b5, original Dell 9f2 dirty docs, frozen walkthrough930, PEI-027 worktree/ledger,
retained tools/launcher backup/build archives/evidence. No install/chmod/SSH/probe
or runtime on Mac. Git/diff/checklist source checks are not runtime proof.

---

### Task 1: Exact scoped reference persistence and service

**Dependencies:** human plan approval and execution release. **Deliverable:** independently usable authorized service, real PostgreSQL schema/transaction/audit proofs; no public route yet.

**Files:** T1 source files above; modify `backend/app/models/__init__.py` only to
export MonthlyTarget. Implementer reconciles the exact metadata table set in
`backend/tests/test_transaction_models.py` by adding monthly_targets only and
adds it to upgrade/downgrade inventories in `backend/tests/test_migrations.py`.
Keep exact equality/assertions, predecessor counts and unrelated checks intact.
Tests: independent T1 contracts/models/migrations/service/concurrency files and
target support. Ownership/privacy helper is part of this tested deliverable,
not a setup-only task/review gate.

**Interfaces:**

- Model `MonthlyTarget` exposes exactly spec §3 columns, no created_by/value history/soft-delete column. Local `TargetAmount` typed binder in model enforces Decimal-only finite exact nonnegative 19,4 writes; no cross-resource private import.
- `monthly_targets/contracts.py`: strict/frozen/extra-forbid/private-repr/input-hidden `TargetSelectionQuery(month,currency)`, `MonthlyTargetCreate(month,currency,target_amount,notes=None)`, nonempty `MonthlyTargetPatch(target_amount?,notes?)`, `MonthlyTargetResponse`, `TargetSelectionResponse(month,currency,target)` and `TargetCleared(cleared: Literal[True])`. PATCH presence uses model_fields_set; amount explicit null forbidden, notes nullable. Export `parse_target_month(value: object) -> str`, `parse_target_amount(value: object) -> str` (canonical fixed4 after strict input validation), `format_target_money(value: Decimal) -> str`. Exceptions: `InvalidMonthlyTargetRequest`, `MonthlyTargetNotFound`, `MonthlyTargetConflict`, `MonthlyTargetStateConflict`, `MonthlyTargetUnavailable`, payload-free. Invalid formatter/stored state→StateConflict, not user-input errors.
- `monthly_targets/service.py`: `get_monthly_target(*, access: LedgerAccess, session: Session, selection: TargetSelectionQuery) -> bytes`; `create_monthly_target(*, access, session, data: MonthlyTargetCreate) -> bytes`; `update_monthly_target(*, access, session, target_id: UUID, data: MonthlyTargetPatch) -> bytes`; `clear_monthly_target(*, access, session, target_id: UUID) -> bytes`. All access/session types as GET; service revalidates DTOs/current minimum role before resource work. T2 consumes detached bytes only.
- Shared wire for T2–4: `MonthlyTarget = {id,month,currency,target_amount,notes,created_at,updated_at}`; `TargetSelection = {month,currency,target:MonthlyTarget|null}`; clear exactly `{cleared:true}`. UUID canonical lowercase; times UTC six-fraction Z; every response field required/extras forbidden. Month/currency/amount/notes strict values are in Global Constraints; no ledger/user authority fields.

DTO month/currency/target_amount fields are validated strings, notes `str|None`;
response id is UUID and timestamps aware datetime serialized as specified. ORM
month is date and target_amount Decimal, not the wire string. Frontend DTO id/
month/currency/target_amount/timestamps are strings and notes `string|null`.

- [ ] **1. Unit/security authors write T1 tests and target support.** First `test_target_schema_registered_and_migrated` uses existing Base/inspect/fresh migrated PostgreSQL, no future target import, and asserts the missing real schema. Other module imports remain test-local. Pin pure assertions and independent stored/type proofs:

```python
assert "monthly_targets" in Base.metadata.tables
assert "monthly_targets" in inspect(postgres_engine).get_table_names()
assert parse_target_amount("0") == "0.0000"
assert parse_target_amount("999999999999999.9999") == "999999999999999.9999"
with pytest.raises(InvalidMonthlyTargetRequest):
    parse_target_amount("1.00000")
```

`test_target_original_input_and_notes` parameterizes numbers/bool/signs/-zero/
exponents/Unicode digits/grouping/leading zeros/overflow, ambient Decimal context,
500 supplementary code points vs501, trim/blank/null/omitted/Cc/Cs. Public safe
examples may use assert; private rows/payloads use protected boolean ensure.
`test_target_model_constraints_and_exact_binding` proves Decimal typed writes,
raw PostgreSQL rounding distinction, zero, finite bound/date/currency shape/FK
and named uniqueness. SQLite only metadata/portability smoke.
- [ ] **2. Publish test-only checkpoint; Dell records actual T1 RED.** Run `uv run --frozen --no-sync --offline --package personal-expense-intelligence-backend pytest backend/tests/test_monthly_target_models.py -k test_target_schema_registered_and_migrated -q`. Expect the collected missing-target-schema assertion to fail; lead audits exact SHA/result before source release.
- [ ] **3. Implement model/migration/contracts.** Reverify Alembic head still `20261007_0006`; add revision `20261016_0007`, down_revision `20261007_0006`. Structural checks for finite amount bounds, first-day bounded DATE, uppercase ASCII CHAR(3), nullable nonblank/500-character notes, direct nondeferrable NO ACTION ledger FK and named unique key; aware UTC statement timestamps. No backfill/trigger/cascade/seed. `test_target_migration_preserves_eight_tables` compares populated predecessor8 snapshot+inventory around each migration, with empty target table after each upgrade. Snapshot again after test-owned target audit creation and before downgrade to prove that event also survives; do not compare it to an earlier pre-event audit snapshot. Downgrade destroys only target objects, not production rollback advice.
- [ ] **4. Implement four service entries.** Own clean root/Connection/UTC/5s/10s as constraints; GET one scoped selected-pair query; mutations scoped row locks, actual normalized no-op and narrow SQLSTATE23505+constraint-name create conflict. Insert AuditEvent in the same transaction with SQL NULL metadata, authorized IDs/event/correlation only. Prepare strict bytes before commit, escape all failures before mapping, return only after acknowledged commit. Do not import private resource/audit helpers.
- [ ] **5. Pin service/concurrency/failure acceptance.** `test_target_service_zero_absence_and_noop` asserts absent `{"month":"2026-09","currency":"USD","target":None}`, zero object amount `0.0000`, omitted notes retained/null cleared, unchanged timestamp/event count for equal normalized PATCH. `test_target_audit_atomicity_and_clear` asserts exactly one created/actual-update/clear event, zero events for no-op/repeated404, metadata SQL NULL, exact predecessor equality except owned audit additions and reference only deletion. Failure injection into audit/materialization/commit and invalid/dirty/active/autocommit owner contracts proves rollback/no success/no hidden repair. `test_target_lost_ack_preserves_uncertainty` proves safe failure and no cleanup adoption/retry even when an independent observer sees committed row.

`test_target_unique_create_and_scoped_locks` uses bounded gates/observers (no sleeps)
for concurrent one-winner create, scoped row contention, 5s lock timeout behavior,
same-field last-writer and disjoint PATCH preservation. `test_target_clear_recreate_rejects_old_uuid`
proves old PATCH/clear404 and replacement unchanged; PATCH-before-clear clears
latest, clear-before-PATCH404. Confirm current lock/statement settings and unrelated
ledger rows not locked. Public service roles viewer-read/editor-write and SQL
predicates are tested independently of HTTP.
- [ ] **6. Publish UNTESTED T1 candidate; Dell focused GREEN and fresh Sol/high scoped review.** Run `uv run --frozen --no-sync --offline --package personal-expense-intelligence-backend pytest backend/tests/test_monthly_target_contracts.py backend/tests/test_monthly_target_models.py backend/tests/test_monthly_target_migrations_postgres.py backend/tests/test_monthly_target_service_postgres.py backend/tests/test_monthly_target_concurrency_postgres.py backend/tests/test_migrations.py backend/tests/test_transaction_models.py -q`; run backend Ruff/format/mypy commands in T5 against current source. Require all applicable PostgreSQL cases execute, no required skips/errors. One coherent product commit `feat: persist scoped monthly reference targets`; author reports exact BASE/candidate/counts/warnings/limits. Review includes model/type/migration/owner/audit/support lifecycle. Fixes require new explicit commit/publish/SHA/rerun; then T2 release.

### Task 2: Bounded authenticated selected-pair HTTP

**Dependencies:** T1 GREEN/review. **Deliverable:** four real authenticated operations with tenant/privacy proofs.

**Files:** create `backend/app/monthly_targets/http.py`; modify only registration in
`backend/app/main.py`. Implementer adds exact two new route/method entries to
existing inventories `backend/tests/test_transaction_models.py` and
`backend/tests/test_ledger_access_http.py`, without changing old entries/assertion
strength. Independent tests/security support above; add target privacy control
and privacy tests as owned by security author, no existing harness rewrites.

**Interfaces:** Consume T1 DTOs/exceptions/service signatures. Export `router`,
`MonthlyTargetHTTPError` and async
`monthly_target_error_response(request: Request, exc: Exception) -> JSONResponse`.
Register those in create_app. Prefix `/api/v1/ledgers/{ledger_id}/monthly-targets`:
GET exactly month+currency→200 TargetSelection; POST required month/currency/
target_amount, optional notes→201 MonthlyTarget; PATCH `/{target_id}` amount and/
or notes→200 MonthlyTarget; DELETE same item empty body→200 TargetCleared.
No detail/all-history/upsert endpoint or Location-dependent client contract.

- [ ] **1. Security author adds real-route RED/denial tests.** `test_target_route_selected_pair` uses actual client/current owner token and existing ledger, asserts:

```python
ensure(response.status_code == 200)
ensure(response.json() == {"month": "2026-09", "currency": "USD", "target": None})
ensure(response.headers.get("Cache-Control") == "no-store")
```

Publish test-only checkpoint; Dell runs `uv run --frozen --no-sync --offline
--package personal-expense-intelligence-backend pytest
backend/tests/test_monthly_target_security_http_postgres.py -k test_target_route_selected_pair -q`
(one argv line). Expect real missing-route response to violate200, not import/
fixture failure. Lead reconciles before HTTP source work.
- [ ] **2. Implement parsing/role/response boundary.** Public explicit viewer/editor dependencies before raw body/query/item validation; threadpool owns fresh Session. Strict query/body/encoding/duplicate-key/streaming/empty DELETE behavior from spec §4, private response bytes/errors/no-store and existing auth challenges unchanged. Map only specified errors including exact `monthly_target_conflict`, `monthly_target_state_conflict`, `monthly_target_unavailable` copy; do not catch cancellation as500 or emit raw exception/validation/SQL payloads.
- [ ] **3. Pin full resource security and protocol behavior.** `test_target_real_roles_and_revocation` uses real verifier/mock JWKS, A/B+shared roles; AA/BB exact success for every operation, AB/BA404, viewerGET/403writes, same-token next-request revocation/downgrade without /me/token replacement. `test_target_foreign_and_missing_item_are_equal` compares malformed/missing/foreign child IDs under own ledger for PATCH/DELETE, no foreign content or writes. `test_target_auth_precedes_parsing` combines invalid credentials/nonmembership/role with malformed bodies/query/IDs and proves parser not reached. `test_target_strict_http_limits_and_errors` covers exact4096 boundary/overflow chunks, lying Content-Length, duplicate/unknown/missing keys, invalidUTF8/deep/nonstandard/numeric JSON, media/encoding, GET/DELETE nonempty body, immutable keys even unchanged, fixed details{} and no-store on all successes/failures. Observer snapshot proves no denied effects across target plus predecessor8/audit.

`test_target_commit_and_audit_failure_has_no_success` verifies ASGI success cannot
start before actual commit return; DB availability maps narrowly503/Retry-After1,
unrelated/audit defect500 (recognized availability503), stored-state409, full rollback after successful
preceding SQL. `test_target_native_failure_privacy` runs target-specific native
long/full/JUnit controls for setup/input/auth/row/audit/commit/witness/teardown/
passing paths using existing assertion/runner patterns; private synthetic notes,
amounts/month/IDs/JWT/URLs remain inside disposable work, never parent assertions.
Do not weaken or globally retarget transaction controls. No ownership from error
or partial response; remove scoped observers in finally, retain sanitized evidence.
- [ ] **4. Publish UNTESTED T2 candidate; Dell focused GREEN and scoped reviews.** Run `uv run --frozen --no-sync --offline --package personal-expense-intelligence-backend pytest backend/tests/test_monthly_target_security_http_postgres.py backend/tests/test_monthly_target_privacy.py backend/tests/test_ledger_access_http.py backend/tests/test_transaction_models.py -q`. Require zero required skips/failures/runner errors; run current backend static gates. Commit `feat: expose authenticated monthly target operations`; fresh Sol/high scoped quality and Astra/high scoped security review, corrections by original authors. Backend checkpoint closes only after actual evidence/reviews; T3 release does not imply full-ticket acceptance.

### Task 3: Strict client and private target lifecycle

**Dependencies:** T2 GREEN/reviews; T1 wire names unchanged. **Deliverable:** independently testable client/controller, no route UI yet.

**Files:** create `frontend/features/targets/{contracts.ts,api.ts,controller.ts}`;
modify only target code allowlist entries in `frontend/lib/api.ts`:409 adds
monthly_target_conflict/monthly_target_state_conflict,503 adds
monthly_target_unavailable. Independent unit/security files above; no workspace,
auth/session/report implementation changes.

**Interfaces — export exactly before T4 consumes:**

- contracts: jitless strict Zod `TargetAmountInputSchema`, `TargetMoneySchema` (canonical4), `TargetCurrencySchema`, `TargetNotesSchema`, `MonthlyTargetSchema`, `TargetSelectionSchema`, `TargetClearedSchema`; inferred `MonthlyTarget`, `TargetSelection`, `TargetCleared`; `TargetKey={month:MonthString;currency:string}`. Reuse public MonthStringSchema/monthForLedger and UUIDSchema (canonical-lower refinement for responses); strict target input regex, bounded code-point notes and UTC six-fraction Z. Catalog membership stays backend-authoritative. No permissive transaction-draft parser or money arithmetic.
- api: `TargetRequest=<T>(options:ApiRequest<T>)=>Promise<T>`; `loadMonthlyTarget(request:TargetRequest,ledgerId:string,key:TargetKey,signal?:AbortSignal):Promise<TargetSelection>`; `createMonthlyTarget(request,ledgerId,json:{month:string;currency:string;target_amount:string;notes:string|null},signal?):Promise<MonthlyTarget>`; `patchMonthlyTarget(request,ledgerId,baseline:MonthlyTarget,json:{target_amount?:string;notes?:string|null},signal?):Promise<MonthlyTarget>`; `clearMonthlyTarget(request,ledgerId,targetId:string,signal?):Promise<TargetCleared>`. Same request/ledger/signal types as load; validate path/selection/DTO, load/create echo and PATCH baseline ID/month/currency before accepting. Export `isDefiniteTargetRejection(error:unknown):boolean` and `targetError(error:unknown):string`, allowlisted fixed copy only; cancellation/contract/network/5xx remain uncertain after dispatch.
- controller: `TargetAuth=Pick<ReturnType<typeof useAuth>,"getSnapshot"|"request">`; `TargetDraft={baseline:MonthlyTarget|null;amount:string;notes:string}`; `TargetResource={tag:"idle"|"loading"}|{tag:"ready";data:TargetSelection}|{tag:"failed";error:string}`; `TargetMutation={tag:"idle"|"submitting"|"rejected"|"uncertain";intent:"create"|"update"|"clear"|null;error:string|null}`.
- `TargetState={tag:"closed"|"ready";selectionDraft:{month:string;currency:string};applied:TargetKey|null;selectionErrors:Partial<Record<"month"|"currency",string>>;resource:TargetResource;draft:TargetDraft|null;dirty:boolean;submitted:TargetDraft|null;mutation:TargetMutation;retryAt:number;readOnly:boolean;readbackReady:boolean}`. Closed state blanks selection/errors, nulls applied/draft/submitted, false dirty/readbackReady, idle resource/mutation, retryAt0/readOnlytrue. No secret auth fields.
- `createMonthlyTargetController(auth:TargetAuth,scope:WorkspaceScopeSource)` returns stable `getSnapshot():TargetState`, `subscribe(listener:()=>void):()=>void`, `connect():()=>void`, `setNavigation(path:string):void`, `updateSelectionDraft(key:"month"|"currency",raw:string):void`, `applySelection(discardDraft?:boolean):Promise<"applied"|"confirm_discard"|"invalid"|"blocked">`, `updateDraft(field:"amount"|"notes",raw:string):void`, `save():Promise<void>`, `clear():Promise<void>`, `checkSaved():Promise<void>`, `resumeReviewedDraft():boolean`, `discardDraft():void`, `refresh():Promise<void>`.

`checkSaved` is GET-only and sets readbackReady only for current successful
post-attempt selected-pair read. `resumeReviewedDraft` is the explicit review step:
only after that read, preserve submitted separately, keep desired fields while
rebasing baseline on visibly reviewed latest target/null; clear uncertain state.
It performs no IO. A subsequent separately confirmed Save/Clear is a new write
against that displayed identity, not a retry or proof of the old outcome. If readback
is absent there is no Clear action; duplicate create never silently upserts.
Changing selection/scope/new attempt invalidates readbackReady; freeze further
mutations while submitting/uncertain. T4 supplies confirmations, controller still
enforces these guards. Current item404 requests explicit readback, not scope.reject;
current collection404/auth/permission denial uses owner-checked scope.reject.

- [ ] **1. Unit author publishes behavioral transport RED before future imports.** `test_target_error_code_survives_shared_transport` feeds existing requestApi an authenticated synthetic409 monthly_target_conflict and asserts `ApiFailure.code === "monthly_target_conflict"` (currently undefined). No controller import in shared hooks; future imports inside their tests only. Dell runs `pnpm --filter frontend exec vitest run tests/unit/monthly-target.test.ts -t test_target_error_code_survives_shared_transport`; require collected assertion failure, not missing module. Lead reconciles before release.

Representative assertions in the transport and later uncertainty tests respectively
(local synthetic options/wiring/controller/counters are test setup, not new shared APIs):

```typescript
await expect(requestApi(options, authenticatedWiring)).rejects.toMatchObject({
  status: 409, code: "monthly_target_conflict",
});
expect(controller.getSnapshot().mutation.tag).toBe("uncertain");
expect(writeCalls).toHaveLength(1); // clock/focus/readback alone never resend
```
- [ ] **2. Implement contracts/API and controller.** Bind owner to epoch/user/ledger/role, selected pair, sequence/abort and submitted draft revision/target ID. Check auth/scope/navigation synchronously on actions and every resolution including denials before scope rejection. One private draft; init valid ledger-timezone month/base currency once, invalid metadata visible/no fallback/no implicit carry. Inert construction, subscribe only connect, purge on disconnect/privacy/role change. Preserve transaction draft identity; no new cache/framework/replay. Request wrappers all no-store, cookie-free existing transport, no raw error copy.
- [ ] **3. Pin unit/lifecycle/security assertions.** `test_target_api_strict_values_and_echo` covers exact URLs/methods/body/DELETE200JSON, strings, unknown fields/mismatched key/ID and numeric money rejection. `test_target_original_input_and_notes_client` mirrors T1 strict boundary incl supplementary500/501. `test_target_selection_initialization_and_dirty_apply` asserts invalid timezone/base currency no request, valid explicit selection usable, editing selectors zero fetches, Apply dirty→confirm_discard without state loss, cancel unchanged, explicit discard loads new pair/no carry. `test_target_zero_absent_unknown` asserts three different resource/data states; initial blank amount never becomes zero.

`test_target_obsolete_denial_and_role_purge` delivers deferred success/401/403/404
after user/ledger/epoch/selection/navigation/role changes, verifies old denial
cannot reject new owner and purge is synchronous before workspace/React observers.
Use real workspace/auth for purge/order/financial-draft identity; fake scope/deferred
IO only for bounded pure ownership cases. `test_target_item_missing_reads_back_without_scope_reject`
asserts old ID404 does not close current ledger or mutate replacement. `test_target_uncertain_readback_requires_reconfirmation`
parameterizes create/PATCH/clear transport loss, malformed success and5xx: one
mutation only, frozen draft/submitted identity, no retry on clocks/remount/focus/
refresh/auth restoration, GET cannot prove causation, explicit resume and new
action required. Failed GET never enables resume/clear or means absence.
`test_target_navigation_and_strict_lifecycle` proves inert SSR/construction,
subscribe/unsubscribe balance, one current initial owner under probe mounts,
pending-navigation→uncertain, late delivery ignored, same-scope draft retained,
logout/role purged, beforeunload behavior deferred to T4. Fixed error/cooldown
tests require explicit retry and guard every action while applicable.
- [ ] **4. Publish UNTESTED T3 candidate; Dell focused GREEN and Sol/high scoped review.** Run `pnpm --filter frontend exec vitest run tests/unit/monthly-target.test.ts tests/unit/monthly-target-security.test.tsx`; then frontend unit/lint/type commands T5 at the same SHA. Commit `feat: add private monthly target lifecycle`; inspect exact allowlist delta and unchanged workspace/report behavior. Independent author fixes remain theirs, not implementer edits. T4 release after actual GREEN/source review.

### Task 4: Accessible `/targets` flow and navigation integration

**Dependencies:** T3 GREEN/review. **Deliverable:** rendered reference-only flow with desktop/mobile/lifecycle evidence.

**Files:** T4 new source above; modify `frontend/app/layout.tsx` for nesting only,
`frontend/app/page.tsx`, `frontend/app/transactions/layout.tsx`,
`frontend/app/reports/layout.tsx` for static Targets links only,
`frontend/app/globals.css` target styles only, `frontend/proxy.ts` one matcher.
Reconcile exact expected matcher in `frontend/tests/unit/transport.test.ts` only
by appending `/targets/:path*` after Reports; keep all existing CSP assertions.
Implementer creates `frontend/tests/unit/monthly-target-view.test.tsx`,
`frontend/tests/e2e/target-support.ts`, `frontend/tests/e2e/targets.spec.ts`.
Existing auth/test runner/config/harness/dependency files are unchanged.

**Interfaces:** Consume T3 controller/TargetState. Provider exports
`MonthlyTargetProvider({children}:{children:ReactNode})` and
`useMonthlyTarget(): Omit<ReturnType<typeof createMonthlyTargetController>,"connect"|"subscribe"> & {state:TargetState}`.
Nest inside existing TransactionWorkspaceProvider with existing report provider
unchanged; committed layout effects connect/navigation and useSyncExternalStore
neutral server snapshot. Export `MonthlyTargetsView():ReactNode`. New layout uses
AuthView/ledgerDestination `/targets`, workspace setNavigation/signOut/readOnly
and unchanged financial-draft resume notice. Home currently has no nav, and
AuthView does not render its navigation prop in the ledger-selection presentation.
Add an authenticated-only sibling static Targets Link in Home using public
useAuth state; preserve the existing AuthView/ledger picker rather than overriding
its children or rewriting auth. Test that link absent during bootstrap/sign-out.

`confirmation.tsx` exports
`TargetConfirmation({open,intent,onCancel,onConfirm,returnFocus,fallbackFocus})`
with open:boolean, intent `"clear"|"discard_selection"|"resume_reviewed"`,
onCancel:()=>void and onConfirm:()=>void|Promise<void>,
focus targets HTMLElement|null. Small target-owned native dialog follows existing
transaction ConfirmDialog accessibility pattern without changing its transaction
copy/intent union. Cancel safe default, focus trap/restore, no confirm double-submit;
clear copy says reference only/transactions unchanged, review copy warns prior
request may have succeeded and another tab may have changed it.

- [ ] **1. Security author adds real rendered navigation RED.** `test_targets_navigation_preserves_financial_draft` mounts existing real AuthProvider/TransactionWorkspace/TransactionsLayout with established SDK/HTTP mocks, waits auth-ready, creates nonnull financial draft, then pins:

```typescript
const before = workspace.getSnapshot().draft;
expect(before).not.toBeNull();
expect(screen.getByRole("link", { name: "Targets", exact: true }).getAttribute("href")).toBe("/targets");
expect(workspace.getSnapshot().draft).toBe(before);
```

Test-only checkpoint→Dell `pnpm --filter frontend exec vitest run tests/unit/monthly-target-security.test.tsx -t test_targets_navigation_preserves_financial_draft`.
Lead confirms missing Targets-link assertion is actual RED with prior auth/draft
assertions reached; no import/setup substitute. Then authorize T4 source.
- [ ] **2. Implement provider/view/route and exact integrations.** Explicit Month/Currency controls and Apply, Amount/optional Note, Set reference/Save changes/Clear reference, read-only badge, separate empty/zero/loading/saved/read-failure/rejection/uncertain states. T3 return `confirm_discard` drives confirmation without premature selection mutation. Resume/Discard target draft on return, Check saved reference GET and explicit reviewed-resume then new-write confirmation, no implied zeros/comparison fields. Beforeunload listener only after commit while dirty/pending/uncertain, removed on cleanup; no persistence guarantee. Add only proxy matcher and exact caller inventory entry; nonce/directives untouched. Neutral/pastel CSS,44px controls, no overflow at spec widths, labels/errors/status/focus/escaped notes.
- [ ] **3. Add rendered/e2e acceptance, no new harness.** `test_target_view_reference_states_and_focus` proves zero vs absence vs unknown, required/invalid summary focus and errors,500-code-point note/XSS plain text, max amount, viewer no mutation, clear cancel/confirm, no comparison placeholders. `test_target_provider_neutral_ssr_and_strictmode` proves root neutral HTML/no private payload, layout-effect lifecycle/no render IO. `test_target_view_preserves_financial_uncertainty` uses actual workspace draft/uncertain save identity through Targets/Reports/Transactions. Exact matcher plus two fresh `/targets` request nonces/fixed production CSP prove route protection (existing strict list retained).

Browser `targets.spec.ts` named tests: `reference set edit clear keeps zero and
absence distinct`; `dirty selection and navigation retain only same-scope draft`;
`uncertain writes require explicit readback and reviewed new action`;
`logout role changes and late denial hide target data`; `targets remain responsive
and keyboard operable`. Use existing auth-support test/expect/provider/mockMe/gate/
login/observeErrors and transaction-support startCapture/
financialValuesAbsentFromPersistence; target-support intercepts only bounded
target API with literal synthetic DTOs, operation counters/deferred gates and
issued-token checks. It is not backend authorization proof. Never assume request
ordinal identifies a Page; gate actual request.frame().page() when tab ownership
matters. Both tabs visit login before initiating login for cross-tab scenarios.
Assert counts/booleans privately, no raw DOM/response/auth dump. Cover all five
Review Focus witnesses, dirty selection Keep/Discard, unknown vs empty GET,
double activation one mutation, readback after clear/recreate, role downgrade,
320/390/768/1000/1440px, focus restoration/announcements and no month/amount/note/ID
in URL/history/storage/console/telemetry. Captures off; no config/report suppression.
- [ ] **4. Publish UNTESTED T4 candidate; Dell focused GREEN then integrated checkpoint.** Run frontend units/lint/types, production Webpack build from frontend and `pnpm --filter frontend exec playwright test tests/e2e/targets.spec.ts`. Before T4 completion, lead separately authorizes the final gate batch specified in T5 step1 as this integration acceptance; T5 step1 is its evidence contract, not a second run. Commit `feat: render monthly reference target workflow`. Fresh Sol/high whole-feature quality and Astra/high whole-feature security review run once on exact accepted execution BASE..T4 candidate, considering task reports/scoped reviews and actual evidence; no duplicate whole-range reviewers/blanket audits. Address exact findings via scoped author fixes/reruns/rereview. Their clean verdict plus actual full gates releases T5 documentation, not human acceptance.

### Task 5: Full automated evidence and docs-only handoff

**Dependencies:** T1–4 actual GREEN, final full gates and clean whole-feature reviews.
**Files:** create `docs/validation/pei-028.md`; update PEI-028 paragraph in
IMPLEMENTATION_PLAN.md and status lines in this plan/spec/ADR only when supported.
Ignored task reports/evidence pointers/review packages live in the new028 workspace,
not old027 ledger; preserve all original artifacts. No ADR README cleanup.

**Interfaces:** Consume exact published source SHA, all native Dell command/result/
postflight receipts, source reviews and task reports. Produce concise validation
record naming tested source vs later docs SHA, counts/warnings/skips/invocations,
commands/reviews/privacy/lifecycle limits; no runtime result inferred from prose.

- [ ] **1. Record the final gate batch executed for T4 acceptance, not a duplicate run.** Lead separately authorizes Dell on one exact published source before that batch. Current guards/tool cache/ownership/known PostgreSQL/environment/loopback authority must be established before invocation. If permission denied, stop/report and obtain a new specific decision; shell trust is not generic runtime approval. Each listed logical command below gets its actual pinned retained wrapper/absolute executable, cwd and source SHA recorded. Never install or reuse stale temp paths; offline/no-sync/existing cached uv must also resolve for any original nested packaging subprocess with unchanged other command resolution. Do not infer old027 tooling corrections are current authority or alter tools now.

```sh
uv run --frozen --no-sync --offline --package personal-expense-intelligence-backend pytest backend/tests -q -ra --tb=short
uv run --frozen --no-sync --offline --package personal-expense-intelligence-backend ruff check backend --output-format json
uv run --frozen --no-sync --offline --package personal-expense-intelligence-backend ruff format --check backend
uv run --frozen --no-sync --offline --package personal-expense-intelligence-backend mypy --config-file backend/pyproject.toml backend/app backend/tests
pnpm --filter frontend test
pnpm --filter frontend lint
pnpm --filter frontend typecheck
pnpm --filter frontend test:e2e
```

Build separately: `pnpm exec next build --webpack`, cwd `frontend/`, before
browser. Reuse already complete same-SHA T4 gates and run only missing final gates,
not a duplicate batch. Full backend unfiltered `backend/tests` invocation must execute required
actual PostgreSQL migrations/tenant/concurrency/audit/privacy/JUnit controls with
zero required skips/xfails/exclusions; no focused suite substitutes. Full browser
uses BOTH configured `desktop-chromium`/`mobile-chromium`, retries0, captures off,
existing safe reporter/preserveOutput. Record aggregate counts honestly, no invented
per-project counts or absent warning totals. Run existing explicit privacy gate
`uv run --frozen --no-sync --offline --package personal-expense-intelligence-backend pytest backend/tests/test_frontend_transaction_privacy.py -k test_browser_financial_failure_artifacts -q`
separately; parent passes only when child failure/artifacts behave as designed.
Target-specific long/full/JUnit privacy is included by its test_*.py suite. New
target fixture/browser faults must fail honestly, not be hidden by sanitizer.
- [ ] **2. Audit final postflight and reviews.** Verify no actual financial/auth/DOM/SQL/env values retained, exact owned resources/process lifecycle evidence only, original checkouts/tooling/backup/archives/harness/dependencies/independent tests unchanged except approved source delta. Retain owned clusters/evidence/artifacts; no stronger all-process-absence/portclosure/accessibility/privacy certification or physical-device/live-provider claim than actually observed. Root personally reads native results; a worker summary alone is not proof. Prior PEI-027 1756 backend/559 unit/118 browser results remain prior-revision history, never PEI-028 counts. Final product fix invalidates affected evidence until its new exact-SHA checks/review; do not blanket-rerun unchanged gates without cause.
- [ ] **3. Write validation after facts exist.** State implementation/automated checks only when actual gates and source reviews close; human functional acceptance remains NOT RUN, monitor PAUSED/Mac hold. No ticket acceptance, full-V1 or future comparisons claim. One docs-only commit `docs: record PEI-028 automated validation`; fresh Sol/high scoped docs review of exact source..docs delta proves source equivalence and correct evidence attribution without claiming tests on docs SHA. Corrections remain scoped, explicit and reviewed.
- [ ] **4. Publish/verify/release.** Explicitly stage only owned docs; source/privacy/link/whitespace checks, private codex028 FF push, separate exact remote-SHA/tracked-clean verification, preserved history/worktrees/artifacts. Lead presents the result and remaining human acceptance; no automatic next-ticket, merge/PR/deploy/exposure/delete/cleanup or monitor resume.

## Planning self-review and execution status

Spec §§1–2→T4 reference-only shell/visual/navigation; §3→T1 exact schema/input/
preservation; §§4–5→T1–2 DTO/auth/locks/audit/commit; §6→T3–4 ownership/privacy/
dirty/uncertain lifecycle; §7→every task's independent tests and T5 full gates.
All five Review Focus conditions have named owners/tests above. DTO/service/
controller names are defined before consumption; existing public helper reuse and
exact inventory callers are enumerated. No implementation bodies, duplicate
checklist/task file, setup-only review gate or test-count promises. Five coherent
deliverables; source decomposition is local, not a framework or whole-app refactor.

**Written plan approval is fulfilled. Task 06 completes the remaining T3/T4
frontend source and focused validation under the current light-tier assignment.**
The target backend tests and frontend unit/lint/type checks ran locally; exact
counts and production-build evidence are in [validation](../../validation/pei-028.md).
The independent frontend review passed after corrections. The supervisor owns
mobile/desktop Playwright execution; it has not run in this sandbox.
Human functional acceptance remains NOT RUN and is batched per milestone;
the monitor remains PAUSED and spending comparisons remain deferred.
