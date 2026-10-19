# PEI-024 Transaction CRUD/API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans task-by-task, only after explicit implementation authorization. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expose ledger-authorized Transaction aggregate create/list/detail/edit/void with exact allocations and durable audit events committed atomically.

**Architecture:** Fresh PEI-013 LedgerAccess precedes raw HTTP validation and a separate resource transaction. Mutation services use one Session-owned Connection, lock the parent, select a PaymentMethod, call PEI-023's unchanged allocation primitive, and insert a minimal audit event before the single commit. Detail reads use a coherent repeatable-read snapshot; collection reads use one ledger-scoped statement and dated keyset pagination.

**Tech Stack:** Existing Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, psycopg/PostgreSQL, uv, pytest, Ruff and strict mypy. No package upgrades, new services or frontend changes. SQLite is model/migration smoke only.

**Spec:** [Approved PEI-024 design](../specs/2026-10-07-pei-024-transaction-crud-api-design.md), all twelve §22 decisions, including corrected durable audit, plus the two mandatory planning clarifications below. The subsequent user approval controls despite the design's historical review-status wording.

**Status:** Implementation plan for review. No implementation, migration execution, runtime test or PEI-025+ work is authorized/performed by this document.

## Baseline and execution gate

Accepted PEI-023 is **f9ab5669e89028259b87a8402bc63e0cfef4ba7f**, Alembic head
**20261006_0005**, with seven application tables. The inspected checkout is
`pei-023-transaction-allocation` at **e6f0fd950a1a5cd61a79ab00f17a7b32921db9f9**.
Its extra commit changes allocation fixture/privacy tests and validation evidence.
It remains **excluded**, even though production files match f9ab566. Accepted
allocation support/evidence must be read at f9ab566, not silently taken from HEAD.
The PEI-022 LOW membership-removal coverage finding remains deferred.

- [ ] After implementation authorization, preserve current branch references and
  approved design/plan files, inspect worktree status and the full diff from f9ab566.
  Execute on a dedicated `pei-024-transaction-api` branch rooted at **exact f9ab566**
  in the existing main working directory. Do not reset/delete the existing branch,
  drop untracked work, introduce another worktree merely for this ticket, or import
  the e6f0fd9 test correction. Approved document-only changes can accompany f9ab566.
- [ ] Verify and record the execution SHA/ancestry and clean or explicitly understood
  status before production/test edits. e6f0fd9 must not be an ancestor. No non-document
  delta may precede the PEI-024 work unless separately reviewed, accepted and explicitly
  adopted by the user. A revision collision or unexpected delta stops execution for
  reconciliation; it is not implicit predecessor acceptance.
- [ ] Read AGENTS, CODEX_START_HERE, relevant DESIGN/V1/SECURITY authority, the
  PEI-024 roadmap, approved design, this plan, ADRs 0005–0008 and the tenant isolation,
  category, payment-method and transaction author guides. No deployment change is
  planned. Keep PEI-023's primitive/contracts and earlier financial semantics intact.

## Global Constraints

- Five routes only under `/api/v1/ledgers/{ledger_id}/transactions`: collection GET/POST, item GET/PATCH, item POST `/void`. Viewer reads; editor/owner mutate; service entry points repeat minimum-role checks. No transaction DELETE, restore, independent allocation or audit API.
- Real PEI-011 verification → fresh PEI-013 membership/role → raw path/query/body validation → fresh resource Session → scoped SQL. No FastAPI automatic resource validation before authorization or membership cache.
- Every parent, child, filter and mutation predicate uses access.ledger_id. Foreign/missing parent or selected child IDs share private 404; foreign/missing filter IDs share an empty list. DTOs never supply actor/ledger/role authority.
- Public create requires a complete allocation set: nonzero parent has positive rows summing exactly; zero parent has []. No automatic remainder/repair. PEI-023 alone performs canonical total/category/fallback validation and replacement.
- PATCH merges against the locked current row. Actual amount/direction/currency changes require an explicit entire set; otherwise omission preserves and revalidates the stored set. Explicit null clears only nullable fields. Empty PATCH is invalid.
- **Audit/timestamp clarification:** `aggregate_changed = parent_changed OR allocation_result.changed`. Determine parent_changed from normalized candidate values versus the locked row, excluding timestamps. Field presence is not a change. Only actual aggregate change advances parent.updated_at and inserts transaction.updated. A semantically identical PATCH leaves parent/child timestamps and all audit rows unchanged.
- New/amount-changed manual allocations derive source=user, confidence=None, user_confirmed=true; identical category/amount retains all prior provenance, including explicit resubmission. Public allocation fields are only category_id and amount.
- New/changed PaymentMethod selection must be same-ledger and active; unchanged inactive reference may remain, null clears. No Cash initialization. Transaction FOR UPDATE → candidate PaymentMethod FOR SHARE → PEI-023's parent and individually UUID-ordered Category FOR SHARE → child DML. No ledger-wide serialization or reordered category locking.
- Mutations use a fresh, clean inactive Session, one session.begin()/session.connection(), READ COMMITTED / READ WRITE, UTC, transaction-local lock_timeout=5s and statement_timeout=10s before resource queries. No second Connection/root transaction, savepoint, autocommit, swallowed allocation/audit error or automatic retry.
- Detail uses REPEATABLE READ / READ ONLY, list READ COMMITTED / READ ONLY, same UTC/timeouts. Materialize detached DTOs/private bytes before transaction exit; construct HTTP mutation success only after acknowledged commit. No lazy ORM results escape.
- Exactly the V1 nine-column audit_events table, revision **20261007_0006**, down_revision **20261006_0005**. Each actual create/edit/first void inserts one minimal actor/ledger/target event on the same Connection/root transaction. Audit failure rolls back the complete financial operation; no-op PATCH/repeated void inserts none.
- **Correlation clarification:** audit request_id is not unique, authorization, idempotency, replay protection or cleanup ownership by itself. No uniqueness constraint, lookup-to-deduplicate, request-ID authority or receipt interpretation. Server-generated correlation and exact operation-owned creation evidence are separate concepts.
- Audit metadata is SQL NULL. No financial payload copies, outbox, event framework, other-ticket audit producers or audit backfill. App code only inserts events; privileged SQL is not claimed tamper-proof. Populated audit downgrade destroys audit history.
- Confirmed-only creation; void changes status/update time and appends its event, preserving every other financial/provenance value. Voided records reject PATCH; repeated void is a no-op. Legacy deficient allocations remain readable/voidable; valid explicit correction can repair a supported aggregate, never silently manufacture a fallback.
- Strict string money, NUMERIC(19,4)/Decimal, four-place output; no float. 65,536 actual received body bytes, at most 100 explicit allocations, 4,096 raw query bytes, 1,024 cursor characters/768 decoded bytes. Full limits/errors are fixed by the design and Tasks 2/5.
- Every Transaction application response is no-store. Preserve auth-layer 400/401 challenges and 503 behavior; no challenge on resource/role denial. Expected errors are payload-free; arbitrary database/programming failures do not become 503.
- No financial values, names, identifiers, auth payloads, SQL parameters or DB URLs in diagnostics/test reports/evidence. Retain complete eight-table snapshots with redacted representations and protected fixture/work/report frames. Audit attribution persists privately; it is not diagnostic output.
- No UI, items, evidence/proposals, relations, transfer pairing, merchant normalization, reporting, bank/recurrence features, broad repository/refactoring framework, dependency upgrades or PEI-025+ behavior.

## Review Focus

1. Semantically equal PATCH values, reordered allocation input and an allocation-only
   change: Task 3 pins the actual OR predicate, stable no-ops and exactly one update event.
2. Correlation reused across unrelated requests: Tasks 3/6 prove two real creates,
   distinct authority/keys, and no deduplication or cleanup adoption from request_id.
3. Pure allocation/audit exceptions leave PostgreSQL usable: Task 3 proves the real
   owner rolls back parent work; Task 7 detects exception suppression and split audit commits.
4. A GET straddles a concurrent parent/allocation save: Tasks 4/6 prove one coherent
   detail snapshot; equal totals alone must not conceal mixed versions.
5. Commit acknowledgement/HTTP response is lost, or setup/cleanup fails: Tasks 1/6/7
   prove exact commit-backed ownership and privacy without adopting matching rows or e6f0fd9.

## File map and dependency order

Paths are repository-relative. New files below do not exist at accepted f9ab566.
Each task ends with targeted green tests and an explicit-path commit after later
authorization. Do not use `git add .` or mix unrelated changes into these commits.

| Task | Files | Responsibility |
|---|---|---|
| 1 | New `backend/app/models/audit_event.py`; modify `backend/app/models/__init__.py`; new `backend/alembic/versions/20261007_0006_audit_events.py` | Exact V1 audit schema/registration/migration. |
| 1 | New `backend/tests/transaction_api_support.py`, `test_transaction_api_support.py`, `test_audit_event_models.py`, `test_audit_events_postgres.py` | Private eight-table snapshots, direct setup/ownership, schema and migration proofs. |
| 1 | Modify `backend/tests/test_migrations.py`, `test_identity_postgres.py`, `test_transaction_models.py` | Current-head table/revision inventories only; retain historical revision assertions. |
| 2 | New `backend/app/transactions/contracts.py`, `transactions/currency.py`, `transactions/cursor.py`; new `backend/app/data/iso4217_codes.json`, `backend/app/data/README.md` | Strict public inputs/detached responses, versioned offline catalog and bounded navigation cursor. |
| 2 | New `backend/tests/test_transaction_api_contracts.py`, `test_transaction_currency.py`, `test_transaction_cursor.py` | Exact parsing, catalog packaging and cursor tests. |
| 3 | New `backend/app/transactions/service.py`; extend `transactions/contracts.py` and API support; new `backend/tests/test_transaction_api_writes_postgres.py` | Aggregate owner, scoped writes, fixed errors, audit/rollback, actual no-op predicate, commit witnesses. |
| 4 | Extend `transactions/service.py`; new `backend/tests/test_transaction_api_reads_postgres.py` | Snapshot detail and scoped summary pagination. |
| 5 | New `backend/app/transactions/http.py`; modify `backend/app/main.py`; new `backend/tests/test_transaction_api_http.py` | Authorized bounded parsing, five routes, fixed errors, OpenAPI, post-commit responses. |
| 5 | Modify `backend/tests/test_transaction_models.py`, `test_tenant_harness_http.py` | Add only the five real operations to exact current route/OpenAPI inventories. |
| 6 | Extend API support; new `backend/tests/test_transaction_api_isolation_postgres.py`, `test_transaction_api_concurrency_postgres.py` | Real-JWT A/B/shared roles, actual HTTP races/snapshots, exact ownership controls. |
| 7 | New `backend/tests/transaction_api_privacy_control.py`, `transaction_api_fixture_privacy_control.py`, `transaction_api_sensitivity_control.py`, `test_transaction_api_privacy.py`, `test_transaction_api_sensitivity.py` | Native failure artifacts and disposable production-source defects. |
| 8 | New `docs/adr/0009-pei-024-transaction-api-audit.md`, `docs/testing/transaction-api.md`, `docs/validation/pei-024.md`; modify `docs/testing/transactions.md`, `CODEX_START_HERE.md`, `IMPLEMENTATION_PLAN.md`, narrowly `V1_ENGINEERING_SPEC.md` §15 | Accepted API/audit choices, staged filters, author guide and actual evidence. |

Tasks 1 and 2 establish schema/contracts; Task 3 consumes both; Task 4 extends the
same scoped service; Task 5 exposes its five operations. Tasks 6/7 prove that actual
HTTP boundary. Task 8 records validation after restoration. This is one aggregate
feature, not independent releases of unaudited or allocation-less transaction APIs.

Reuse unchanged `replace_allocations_in_transaction`, `LedgerAccess`,
`require_minimum_role`, `require_ledger_role`, `database_unavailable`, PEI-014
`TenantScenario`/`token_for`/`tenant_client`, existing real JWKS transport and guarded
`owned_database`/`inventory` helpers. Existing `transaction_support` supplies safe
assertion/repr patterns, not complete eight-table snapshots or new fixture privacy
coverage. Resource-local support must supply those explicitly. Do not copy the
unaccepted allocation fixture correction or weaken existing guarded fixtures.

## Task 1: Audit persistence and private resource-test foundation

**Files:** Task 1 rows in the map.

**Interfaces:**

- `AuditEvent(Base)` exports id, ledger_id, user_id, event_type, resource_type,
  resource_id, request_id, metadata_json, created_at only. No relationships/lazy
  loaders, updated_at, request-ID uniqueness, resource-only FK or response DTO.
- Test-only `AggregateSnapshot` retains exact ordered rows of all eight tables,
  redacted repr/str. `snapshot_aggregate_database(engine: Engine) -> AggregateSnapshot`
  uses one REPEATABLE READ / READ ONLY observer transaction, not independent snapshots.
- `AggregateOwnership` records exact parent/allocation/audit UUID sets and refuses
  unknown references. Its direct-setup registration occurs only after confirmed
  commit; no arbitrary ID adoption method is a supported HTTP cleanup path.
- `transaction_api_setup` provides a redacted resource-local fixture composed from
  PEI-014 factories/client/token machinery with explicit commits. It creates A/B
  and optional shared ledgers with colliding display metadata, eligible categories
  and optional Cash/cards. Direct financial rows are for legacy/schema scenarios;
  supported aggregate creation tests will use real services/HTTP.

- [ ] **Write failing schema tests.** `test_audit_event_metadata` asserts exact
  types/nullability/defaults/export, PK, two immediate nondeferrable NO ACTION FKs
  and two indexes. `test_audit_schema_postgres` checks actual JSONB/TIMESTAMPTZ,
  nullable V1 fields, server UTC timestamp, UUID/NOT NULL/FK rejection, and duplicate
  request_id accepted for distinct rows. Event types remain strings so later V1
  producers are not excluded by a three-event database CHECK.
- [ ] **Write migration preservation tests.** In an exclusively owned disposable
  DB, upgrade explicitly to 0005; create synthetic populated predecessor state;
  compare its full seven-table snapshot/catalog before/after 0006. New audit table
  is empty. Insert owned audit rows, downgrade to 0005, verify their loss is exactly
  characterized and predecessor data/catalog unchanged; re-upgrade to empty 0006.
  No downgrade on the shared session target. SQLite tests only portability/FKs.
- [ ] **Run red with the Task 1 command below.** Missing model/table/registration
  is the expected defect, not unavailable PostgreSQL, an unrelated import or skip.
- [ ] **Implement AuditEvent and historical DDL.** UUID server-owned Python IDs;
  ledger_id/user_id nullable UUID FK to ledgers/users respectively; event_type
  VARCHAR(128) NOT NULL; resource_type VARCHAR(64), resource_id UUID, request_id
  VARCHAR(128) and metadata_json JSONB nullable; created_at aware timestamp NOT NULL
  with PostgreSQL statement_timestamp() default. Compile that audit-local default
  to CURRENT_TIMESTAMP on SQLite; use JSONB on PostgreSQL/JSON on SQLite, with the
  same dialect-specific DDL in the self-contained migration. No cross-project
  timestamp framework. Bind omitted metadata as **SQL NULL**, not JSON null. Name FKs
  `fk_audit_events_ledger` and `fk_audit_events_user`; indexes
  `ix_audit_events_ledger_id` and `ix_audit_events_user_id`. No cascade/SET NULL.
  Migration 20261007_0006/down_revision 20261006_0005 defines DDL independently of
  evolving models and drops only its table/indexes on downgrade. No backfill.
- [ ] **Implement redacted setup/snapshots/ownership.** Preserve exact all-column
  equality, including JSON/null/UUID/timestamp fields. Keep payload creation in
  protected frames; all fixture objects and transitive arguments have redacted
  representations. Build local setup/teardown boundaries without modifying accepted
  allocation helpers. A yielded fixture failing before/after yield must unwind
  payload-bearing frames before a fixed outer failure; Task 7 proves native reports.
- [ ] **Prove direct cleanup.** `test_aggregate_cleanup_uses_only_committed_keys`
  covers two independent scenarios, partial setup/rollback and unrelated audit rows.
  Delete exact owned audit IDs → allocations → Transactions → payment/category
  dependencies → graph. Preflight unowned audit resource references and all FKs;
  refuse rather than broaden deletion by ledger/resource/actor/request/metadata.
  Ordinary fixtures never truncate globally. Unknown commit grants no ownership.
- [ ] **Update only current-head expectations.** Add audit_events/eighth table and
  0006 to head inventory assertions. Full-head SQLAlchemy/Alembic comparison remains
  unfiltered. Keep historical 0003/0004/0005 tests pinned to their revisions; do not
  rewrite them to follow head or retrofit audit rows into accepted historical tests.
- [ ] **Run green and review schema scope.** Task 1 command plus Ruff/mypy for
  changed files; confirm no parent schema/index changes. Commit explicit paths as
  `feat: add durable transaction audit persistence`.

## Task 2: Strict wire contracts, offline currency and bounded cursors

**Files:** Task 2 rows in the map.

**Interfaces:**

- Frozen, strict, extra-forbid, redacted `ManualAllocationInput(category_id, amount)`,
  `TransactionCreate`, `TransactionPatch`, `TransactionSummary`, `TransactionDetail`,
  `TransactionListResponse`, plus `CreatedTransaction(body: bytes, transaction_id: UUID)`.
  Requests carry no ORM entities or public provenance. Money input fields remain
  strictly validated strings, normalized to four places; service conversion is
  direct Decimal(string). UUID/date/instant fields become validated native values.
  PATCH preserves model_fields_set, independent of defaults/null.
- `TransactionListQuery` has date_from/date_to, direction, kind, status (all),
  category_id/payment_method_id, limit (50), optional `TransactionCursor` anchor.
  `TransactionCursor` holds occurred_on/id only after context validation. Both have
  fixed private diagnostic representations.
- `validate_currency(value: str) -> str` uses packaged pinned data, no remote lookup.
  `encode_cursor(*, access: LedgerAccess, query: TransactionListQuery,
  occurred_on: date, transaction_id: UUID) -> str` and
  `decode_cursor(*, token: str, access: LedgerAccess,
  query: TransactionListQuery) -> TransactionCursor` bind normalized filters/ledger,
  excluding limit/cursor. Fixed payload-free validation exceptions; no JWT/authority.

- [ ] **Write named contract regressions.** `test_money_wire_requires_ascii_string`
  covers zero, quantum, maximum 999999999999999.9999, four-place output and hostile
  Decimal context; rejects numeric JSON/Python values, signs, exponent, leading zeros,
  non-ASCII digits, whitespace and >4 fraction digits even trailing zeros.
  `test_transaction_wire_field_sets` verifies exactly the design fields, required
  allocations/zero [], 100-entry explicit cap, no source/confidence/confirmation/
  ID/actor/status/timestamps, and unknown fields at both levels. Use safe case labels,
  never financial payload pytest parameters. Under/over-total acceptance belongs
  to the real primitive tests, not duplicated arithmetic here.
- [ ] **Pin omission/date/text behavior.** `test_patch_omission_and_null` distinguishes
  omitted from explicit []/null, rejects empty PATCH, null financial fields and
  immutable fields. Test exact YYYY-MM-DD, aware RFC3339 subset with microseconds,
  UTC overflow, naive/-00:00/leap-second rejection and independent business date.
  Names trim boundary whitespace, reject Cc/Cs before trimming, length 1–255.
  Notes normalize CRLF/CR, allow LF/TAB only among Cc, reject Cs, trim, enforce
  1–4000 codepoints and 16000 UTF-8 bytes; blank requires explicit null to clear.
- [ ] **Pin public output independently of write limits.** `test_public_detail_shape`
  asserts exact design §9 fields, no creator/ledger/roles, only category_id/amount
  children, four decimal places and six-fraction UTC Z timestamps. Summary omits
  notes/allocations. Legacy stored text/codes remain representable without applying
  new write limits or silently normalizing them. Known explicit stored-value
  violations get the designed conflict; arbitrary model/programming bugs stay 500.
- [ ] **Write cursor tests.** `test_cursor_context_and_limits` covers deterministic
  unpadded base64url, integer v=1 (not bool/float/string), exact key set, duplicate
  JSON keys, raw token/decoded limits, bad alphabet/padding/UTF-8/date/UUID/digest,
  different ledger/effective filter, equivalent normalized filters and changed limit.
  Forged valid navigation positions never alter the trusted ledger/filter query.
- [ ] **Run red, then implement the contracts/cursor.** Money grammar is full-match
  `(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,4})?`; child amount >0. Use fresh Decimal
  context for four-place formatting. Decode cursor with a separate bounded parser
  (its integer version is legal; request bodies reject every numeric token).
  Hash canonical fixed-order JSON containing authorized ledger plus all effective
  filters, optional nulls/default all, excluding page limit and cursor. No secret,
  signing, DB lookup, anchor existence check or global query.
- [ ] **Vendor the approved currency set during execution.** Retrieve official SIX
  current/historical data from the sources linked in design §5; record exact URLs,
  retrieval/publication versions and source SHA-256 hashes in app/data/README.md.
  Store sorted unique codes and provenance in iso4217_codes.json, exclude XTS/XXX,
  use exact [A-Z]{3}, no date-range/FX/minor-unit policy. Derive/review the complete
  set, not a hand-selected USD/EUR list. If official data cannot be acquired or
  redistribution terms cannot support the chosen artifact, stop that dependency
  rather than silently weaken membership validation or add a runtime network call.
- [ ] **Prove offline packaging.** `test_currency_catalog_and_packaging` verifies
  current/historical/excluded/unknown behavior, source metadata, sorted uniqueness
  and offline loading from the built wheel, not just the checkout. Missing/corrupt
  packaged data fails with fixed sanitized configuration/internal error and no
  fallback. No dependency or lockfile changes. Create/update supplied currency is
  validated; omitted legacy currency is retained later by the service.
- [ ] **Run Task 2 green, focused checks and commit** explicit paths as
  `feat: define strict transaction API contracts`.

## Task 3: One aggregate mutation owner with durable audit

**Files:** Task 3 row; extend local support, not accepted allocation code.

**Interfaces:**

- `create_transaction(*, access: LedgerAccess, session: Session,
  data: TransactionCreate) -> CreatedTransaction`.
- `update_transaction(*, access: LedgerAccess, session: Session,
  transaction_id: UUID, data: TransactionPatch) -> bytes`.
- `void_transaction(*, access: LedgerAccess, session: Session,
  transaction_id: UUID) -> bytes`.
- Private `_resource_transaction(*, session: Session, mode:
  Literal["write", "list", "detail"]) -> Iterator[Connection]` context manager;
  `_insert_transaction_audit(*, connection: Connection, access: LedgerAccess,
  transaction_id: UUID, event_type: Literal["transaction.created",
  "transaction.updated", "transaction.voided"], request_id: str) -> None`;
  `_request_correlation_id() -> str` generates one server UUID string per operation.
  These are narrow local helpers, not a public event framework or test flag.
- Fixed exceptions in transactions.contracts: `InvalidTransactionRequest`,
  `TransactionNotFound`, `TransactionPaymentMethodNotFound`,
  `TransactionPaymentMethodIneligible`, `TransactionVoided`,
  `TransactionStateConflict`, `TransactionUnavailable`. Preserve approved allocation
  exceptions/error precedence; unknown defects stay internal. No payload arguments.
- Test-only `CreationWitness`/`observe_mutation(engine)` correlate marker, exact
  UUID generation/INSERT observations, Connection/root identity and acknowledged
  real DBAPI commit. `AggregateOwnership.reconcile(witness) -> None` observes exact
  committed keys after workers finish, registers proved creations and refuses
  uncertainty. It does not consume RETURNING, choose server IDs or authorize by
  HTTP body/status, request_id, matching money or row reachability.

- [ ] **Write owner/configuration and scoped-write tests.** Use a real verified
  identity and fresh membership to obtain LedgerAccess in direct-service tests.
  `test_resource_transaction_contract` checks actual PostgreSQL mode/isolation/UTC/
  timeouts before resource queries, DBAPI root identity/autocommit and pooled reset;
  reject active/failed/pending-write Sessions or active bound Connections. Service
  role failure precedes resource checkout. Test create, confirmed/zero/transfer kinds,
  foreign parent/payment/category and explicit missing IDs with complete snapshots.
- [ ] **Write actual-change regression before implementation.**
  `test_patch_audit_uses_actual_aggregate_change` observes three independent cases:
  parent_changed only, allocation_result.changed only, and neither. Each changed
  case gets one update event and parent timestamp change; neither gets none and
  exact stable parent/child timestamps. Test normalized equal money/date/UTC instant/
  trimmed text, explicit unchanged null/UUID, reordered equal allocations, repeated
  full PATCH, and model-provenance/inactive rows retained exactly. Field presence
  alone never triggers DML/audit or user-provenance rewriting.
- [ ] **Write composition/legacy/payment tests.** Actual financial changes require
  explicit sets; omission revalidates current content. Cover all omission/null/zero
  transitions, parent kind/direction matrix, inactive current method retention and
  rejection when newly selected, legacy empty/unbalanced/wrong-scope/fallback state,
  >100 omitted legacy children, explicit valid correction, and no implicit remainder.
  New/changed allocation amounts derive manual provenance; same category/amount
  retains every internal field. No independent reimplementation of allocation sums.
- [ ] **Write failure and publication tests.**
  `test_allocation_failure_rolls_back_actual_parent_owner` forces usable-transaction
  domain errors after changed parent DML. `test_audit_failure_rolls_back_aggregate`
  injects non-SQL and database failures during audit insertion after child changes,
  including first void. `test_materialization_failure_rolls_back_inserted_event`
  fails after event INSERT. Every confirmed failure restores all eight tables;
  except/error translation must execute after leaving the transaction. Observer
  gates prove no pending parent/child/event is visible before the shared commit.
- [ ] **Run red and implement the owner.** Use Core through session.connection()
  inside one session.begin(); configure mode before queries. Translate only known
  availability errors after context exit using existing narrow classification.
  Do not classify arbitrary audit FK/CHECK/programming errors as 503. Validate
  trusted request DTOs through their defined contracts; no logging of conversion
  warnings/raw Pydantic errors or bypass via unvalidated dictionaries.
- [ ] **Implement create.** Generate parent UUID, ledger/creator from access,
  status confirmed. Insert initially with payment_method_id=null, lock own scoped
  row, SHARE-lock/check a requested method, assign it, call the unchanged primitive
  with manual AllocationInputs on the same Connection. Append transaction.created
  with new audit UUID, correct actor/ledger/resource_type=transaction/resource_id,
  server correlation and SQL NULL metadata; materialize detached detail. Return
  CreatedTransaction only after acknowledged commit. No replay/deduplication.
- [ ] **Implement PATCH and its OR predicate.** Lock scoped parent; resolve private
  not-found/voided status first; load scoped current allocations; merge normalized
  supplied values. Compare actual parent fields to form parent_changed, excluding
  updated_at. Lock/check candidate payment before primitive categories; write only
  changed parent fields. Build full internal desired set preserving exact unchanged
  provenance; invoke the primitive, obtaining allocation_result. If and only if
  parent_changed OR allocation_result.changed, advance updated_at with
  statement_timestamp() and insert transaction.updated.
  No amount/direction/currency changes after canonical validation. Materialize and
  return after one commit; omitted invalid stored sets map to state conflict only
  after rollback, explicit invalid sets use the approved validation/domain mapping.
- [ ] **Implement void.** Scoped FOR UPDATE; first transition changes only status/
  updated_at then inserts transaction.voided, materializes actual retained children
  and commits. Do not invoke replacement or require existing balance to void.
  Repeated void has no DML/timestamp/event. Ordinary PATCH of voided state is 409;
  status cannot be supplied to create/PATCH and restoration is absent.
- [ ] **Prove minimal audit and correlation semantics.**
  `test_audit_uses_acting_member` has B edit A's fact in a shared ledger; actor=B,
  creator stays A, target/shared ledger correct, previous events unchanged.
  `test_repeated_request_id_is_only_correlation` fixes only the private correlation
  generator to one valid value across separate operations. Both legitimate creates
  occur with different parent/event UUIDs and matching repeated correlation; no
  lookup, authorization, unique violation or replay return. No client header/claim
  controls attribution. All event metadata remains SQL NULL, even for notes/amount
  edits. Log failure after commit cannot lose the event or retry the save.
- [ ] **Implement and prove the creation witness for service operations.** Intercept
  only test-side module allocators/execution and real driver commit boundaries,
  delegating all behavior. Normal return of the actual DBAPI commit is necessary;
  SQLAlchemy's pre-commit event is insufficient. Store only redacted exact keys,
  transaction identity, fixed counters/outcomes. Observe committed parent/child/audit
  relationships independently; newly inserted rows only, retained children/events
  are not adopted. Lost acknowledgement controls use owned disposable databases.
- [ ] **Run Task 3 green, inspect exactly one commit/Connection and no weak path,
  then commit** `feat: save transaction aggregates with atomic audit events`.

## Task 4: Coherent detail and ledger-scoped history reads

**Files:** Task 4 row; Task 2 contracts/cursor and Task 3 transaction owner.

**Interfaces:**

- `get_transaction(*, access: LedgerAccess, session: Session,
  transaction_id: UUID) -> bytes`.
- `list_transactions(*, access: LedgerAccess, session: Session,
  query: TransactionListQuery) -> bytes`.
- Share only private scoped row/materialization helpers within transactions.service;
  never call the write allocation primitive to read, or use an independent Session
  for children. Explicit public response fields, no ORM/lazy attributes escape.

- [ ] **Write snapshot/shape tests.** `test_detail_is_one_repeatable_read_snapshot`
  gates a real parent read, commits a parent/child change from another connection,
  resumes the child read and compares all returned fields to the complete old
  aggregate; next GET sees the new one. Assert no reader write lock/blocked writer.
  Include zero, voided, legacy unbalanced, inactive refs and oversized stored text.
  `test_reads_do_not_write_audit` asserts unchanged full state on list/detail.
- [ ] **Write scoped pagination tests.** `test_list_keyset_and_effective_filters`
  covers exactly own IDs, equal-date UUID ordering, default/all/confirmed/voided,
  transfers, all approved filters ANDed, impossible kind/direction empty result,
  foreign/missing filter IDs empty equally, inactive historical references, empty/
  final page, limit+1 behavior, changed limit and deleted anchor. Missing/foreign
  item reads remain private 404. No total-count, notes or allocation list payload.
- [ ] **Run red and implement read modes.** Detail sets REPEATABLE READ / READ ONLY,
  loads scoped parent then scoped children in category UUID order and materializes
  one detached detail. List sets READ COMMITTED / READ ONLY and executes a single
  parent SELECT with all predicates and `occurred_on DESC, id DESC`, tuple keyset
  continuation and limit+1. Category EXISTS independently scopes ledger and joins
  transaction_id to the already-scoped parent; payment filter needs no method join.
  Produce cursor from last returned row only when an extra row exists. No parent
  lock, global child/anchor lookup, N+1 read, Python cross-tenant filtering or new index.
- [ ] **Pin actual settings and bounded query behavior.** Observe PostgreSQL modes,
  timeouts and SQL shapes, and representative EXPLAIN on owned synthetic data using
  existing indexes. Do not assert a single brittle planner selection. Test known
  representability conflict versus unrelated materialization/driver defect mapping.
- [ ] **Run Task 4 green and commit** `feat: read coherent scoped transaction history`.

## Task 5: Authorized HTTP boundary and exact OpenAPI

**Files:** Task 5 rows; no shared auth/category/payment parser refactor.

**Interfaces:**

- `transactions.http.router`, `TransactionHTTPError`,
  `transaction_error_response(request, exc) -> JSONResponse` registered by create_app.
- Raw async readers/parsers private to this resource; validated DTOs/query passed
  to service operations in one threadpool worker opening/closing a fresh Session
  from app.state.provisioning_engine. No raw user/role/ledger authority parameter.

- [ ] **Write HTTP boundary tests first.** `test_transaction_auth_before_validation`
  uses real signed tokens/JWKS and instruments checkouts/SQL: bad ledger causes no
  checkout; bad resource input after authorization causes no resource checkout;
  auth/role denial wins over malformed path/query/body. Unknown verified subject
  does not provision. Exercise all five routes and service guard reuse.
- [ ] **Write adversarial transport tests.**
  `test_transaction_streaming_body_bound` covers absent/chunked/understated
  Content-Length, exactly 65536/one-over, oversized individual chunks, early stop
  without draining, and escaped/whitespace-heavy input. Duplicate/ambiguous media
  or encoding, unsupported charset/compression →415; malformed/duplicate length
  reaching the app →422. JSON UTF-8/object/depth/duplicate keys/numeric tokens/
  unknown nested fields →422. Void rejects first nonempty chunk without buffering;
  GET bodies never become selectors. Preserve disconnect/cancellation propagation.
- [ ] **Write raw query/path tests.** Path UUID exactly 36 hyphenated hex characters;
  malformed item404. Query/body malformed UUID422. Validate queries after auth using
  multi_items; unknown/repeated keys fail even when equal, raw bytes cap4096,
  allowed keys only date_from/date_to/direction/kind/status/category_id/
  payment_method_id/limit/cursor. Strict 1–100 ASCII limit default50, date_from<=to;
  no queries on create/detail/PATCH/void. Cursor parser applies both size limits
  before decode/allocation; GET body is ignored.
- [ ] **Run red and implement raw post-auth parsing.** Require application/json
  with optional charset=utf-8, identity encoding only, count actual bytes before
  appending. Do not call Request.body()/json() or prebuffer in a dependency. Parse
  JSON with duplicate-key rejection at every depth and rejecting parse_int/
  parse_float/parse_constant callbacks; no request field needs a numeric token.
  Do not reuse that numeric prohibition for cursor v=1. Validate DTOs only after
  required LedgerAccess. Preserve fixed exception boundaries, no input echo.
- [ ] **Map exact design §13 errors.** Use private404/not_found; role403;
  validation422; allocation_total_mismatch422, allocation_category_ineligible422,
  allocation_state_conflict409; payment_method_ineligible422;
  transaction_voided409; transaction_state_conflict409; resource unavailable503
  with Retry-After:1; internal500. Keep exact fixed messages/empty details from
  the design, 413/415, and existing authentication/provider errors/challenges.
  Failed audit uses the same narrow500/503 map after rollback, no public audit code.
- [ ] **Register only the five approved routes.** Collection create201 with detail
  and relative Location; other successes200; all no-store. Async handlers capture
  Request plus required-role dependency, not automatic UUID/enum/body parameters.
  Worker returns private detached bytes/created ID after commit; only then construct
  Response/headers. OpenAPI manually describes actual request/response/query schemas
  without enabling early parsing. Inline/reference schemas correctly; omit public
  actor/status/provenance and advertise decimal strings, null/omission rules.
- [ ] **Prove publication and production route scope.** Instrument Response creation
  and ASGI success separately under actual commit gates; errors never expose the
  prebuilt body/Location. Test 500/503 during commit, response loss after confirmed
  commit, no replay or compensating deletion. create_app/OpenAPI gain exactly the
  five operations, no /_test, allocation, audit, DELETE or restore routes. Update
  only current route inventories in predecessor tests. Failed routes retain no-store
  and challenges only from authentication400/401, never403/404.
- [ ] **Run Task 5 green and commit** `feat: expose authorized transaction aggregate API`.

## Task 6: Actual HTTP isolation, concurrency and exact creation ownership

**Files:** Task 6 row; extend local support, preserving PEI-014 guards.

**Interfaces:** Real `tenant_client`/`token_for` and `TenantScenario.commit_pair`,
`commit_role_change`, `commit_membership_removal`; real Category/Payment APIs for
deactivation races. Reuse Task 3 CreationWitness through TestClient/threadpool
without injecting identity, LedgerAccess or membership success. Public tests keep
the authenticated subject, ledger target, role and committed mutation visible.

- [ ] **Add full A/B/shared matrix.** `test_transaction_http_tenant_matrix` proves
  A/A and B/B list/create/detail/edit/void, A→B and B→A ledger paths, and separately
  own ledger + foreign Transaction ID matching missing for confirmed/voided,
  allocated/legacy-unallocated and active/inactive method references. Full-state
  snapshots include audit. Exact list IDs/payloads across pages contain only own data.
- [ ] **Add independent child tests.** `test_transaction_foreign_child_is_private`
  substitutes B method/category under A's otherwise valid mutation, both directions.
  Cover Cash/card active/inactive, Category ordinary active/inactive/system fallback,
  no existence/type/scope leaks, same missing404 and no financial/audit changes.
  No global FK rejection substitutes for private not-found. Malicious body/query/
  header/JWT authority cannot change creator, scope, actor or role requirements.
- [ ] **Prove fresh roles on real routes.** Literal viewer/editor/owner matrix;
  owner elsewhere grants nothing; shared ledger uses its own role. Same token/client
  after committed upgrade/downgrade/revocation changes the next request without
  /me/token refresh/delay. Snapshot after the membership mutation, before denial,
  to prove denied writes add no financial/audit effects. This resource-local proof
  does not rewrite PEI-022's deferred historical coverage gap.
- [ ] **Prove real lock races with bounded gates.** Use events/barriers and
  PostgreSQL pg_blocking_pids/backend PIDs, finally release/join/rollback; no sleeps
  as overlap proof. Cover PATCH/PATCH same-field/disjoint/full-set, PATCH/void both
  orders, two voids (one transition/event), payment selection/deactivation both orders,
  category selection/deactivation, and different parents/ledgers progressing.
  Hold the candidate method SHARE gate before assigning its FK, so FK KEY SHARE
  cannot falsely prove the eligibility lock. Preserve PEI-023 opposite-category-order
  regression unchanged. Audit FK checks add no explicit ledger/member FOR UPDATE.
- [ ] **Exercise read gates through actual HTTP.** Repeat detail old-parent/new-child
  race against real PATCH, asserting every field, not just equal totals; list's
  single statement/EXISTS remains coherent while a save is gated. Confirm read does
  not write audit or block writer via an unnecessary parent write lock. Subsequent
  detail sees full new aggregate; cross-page history is not claimed snapshot-stable.
- [ ] **Prove witness propagation and cleanup under response defects.** Simultaneous
  financially identical POSTs use distinct test-local operation markers and exact
  parent/allocation/audit INSERT keys. Correlation request_id may deliberately match;
  it must not merge their witnesses or rights. Wrong/foreign/another-success ID in
  response cannot redirect cleanup. Confirmed commit with malformed/lost response
  allows only exact witnessed ownership; the response assertion still fails. Partial
  INSERT rollback, 4xx, pre-commit500/503 and lost commit acknowledgement grant no
  creation rights. Presence of a later audit row is not acknowledgement evidence.
- [ ] **Test uncertain outcomes in owned databases only.** Physical commit followed
  by driver acknowledgement loss returns safe failure; observer can confirm all-or-
  none parent/child/audit but ordinary cleanup refuses adoption. Only the exclusively
  owned disposable database owner may drop that database. Register exact audit and
  new child keys after confirmed commits, not retained rows; one registry per parent
  prevents concurrent tests from adopting each other's existing children. Fail on
  unowned references without broadening cleanup, including audit polymorphic refs.
- [ ] **Run Task 6 green with zero required skips, inspect concurrency evidence,
  then commit** `test: prove transaction API isolation and serialization`.

## Task 7: Production sensitivity and native financial privacy

**Files:** Task 7 row; narrowly extend Task 1 local private support if a control fails.

**Interfaces:** Child controls return fixed classifications/counts and restored-source
evidence. Financial data, UUIDs, URLs and capture/scan needles never enter visible
assertion arguments, parametrized callspecs or committed reports. Reuse accepted
subprocess/mutation patterns; no new generic policy/testing framework.

- [ ] **Build native failure controls.** Exercise request/Pydantic parsing, auth,
  parent/child denial, total/state mismatch, list/detail assertions, primitive/audit
  failure, commit uncertainty, witness reconciliation, cursor error, setup before
  yield and teardown after yield. Use intentionally sensitive synthetic sentinels
  inside protected work frames. Retain all eight-table fields/equality; redacted
  repr must not drop values. Test transitive fixture dictionaries and pytest log
  buffers, not just exception strings. Preserve cancellation/skip/exit behavior.
- [ ] **Scan real artifacts privately.** Run native child pytest with full/long
  traceback, --showlocals, untruncated arguments and JUnit. Inspect stdout/stderr,
  logs, assertion reports, passing names and callspecs for UUID canonical/hex,
  Decimal/scalar strings, merchant/notes/category/payment data, tokens, subjects,
  cursor/query and DB URLs. Audit actor/resource/request/event identifiers are
  private evidence too. Scanner/capture frames unwind before fixed outer assertions;
  scanner failure must not print its own sentinels. Temporary artifacts are owned,
  access-restricted and removed in finally. No e6f0fd9 fixture correction import.
- [ ] **Run production-source mutants.** Each selected original regression first
  passes, then fails for the intended defect, then passes after byte-for-byte
  source/catalog restoration. Add these controls against the actual path:

  | Defect | Required detector |
  |---|---|
  | Remove list/item Transaction ledger predicate | Exact A/B list/page or foreign-versus-missing item result/state preservation. |
  | Remove payment/category scope in actual selected-child path | Private child result; another guard/FK500 is not success. |
  | Weaken route/service role or trust client actor | Real matrix/identity tests; distinguish which guard is exercised. |
  | Use READ COMMITTED for two detail reads | Gated all-field mixed-snapshot regression. |
  | Drop payment SHARE/active checks | Explicit lock observation before FK and inactive selection. |
  | Bypass primitive, or suppress allocation exception inside owner | Real-owner exact aggregate/rollback test. |
  | Set parent_changed from PATCH presence, or ignore result.changed | Equal normalized/no-op tests and allocation-only event/timestamp test. |
  | Skip audit or move it after commit/onto another Connection | Exact event and Connection/root identity, visibility and audit-failure rollback. |
  | Suppress a usable-transaction audit error | Full-state rollback/no-success detector after financial DML. |
  | Attribute edit to creator or copy payload to metadata | Shared B-edit/A-creator event equality and mandatory SQL NULL metadata. |
  | Emit event for repeated void; permit edit/restore | Exact no-op event set and void immutability tests. |
  | Deduplicate/authorize/reconcile by request_id | Reused-correlation creates/foreign-authority/independent-witness controls. |
  | Construct Response before confirmed commit | Response and ASGI observers, including commit failure. |
  | Weaken streaming size or money parser | Chunked/understated cap and numeric/excess-scale regression. |
  | Trust response IDs/pre-commit event as ownership | Corrupt response, rollback and lost-ack cleanup refusal. |
  | Weaken private fixture/work/scanner boundary | Native report scanner detects disclosure, not merely a missing report. |

- [ ] **Inspect sensitivity reasons and restoration.** A missing DB/import, unrelated
  assertion, timeout/deadlock, skipped regression or surviving redundant guard is
  not the claimed detector. Do not retain weak alternate paths, test flags or source
  edits. Controls that intentionally commit bad state run in separately owned DBs.
- [ ] **Run Task 7 green after restoration and commit**
  `test: verify transaction API sensitivity and failure privacy`.

## Task 8: Authority record, author guidance and final acceptance

**Files:** Task 8 row. No scope expansion in DESIGN/SECURITY or prior evidence.

- [ ] **Write ADR-0009 from approved decisions.** Record complete aggregate saves,
  explicit-set/no remainder, manual provenance, inactive retention/locks, snapshot
  reads, keyset/filter staging, legacy handling, void/no-op semantics and exact
  public errors. Record durable nine-column audit in the same commit, actual-change
  OR predicate, correlation-only nonunique request_id, SQL NULL metadata, 0006 and
  destructive populated downgrade. This implements SECURITY §20/V1 §6.26; it is
  not an audit deferral/amendment. Earlier deferred producers remain unchanged.
- [ ] **Document short future-author guidance.** transaction-api.md explains the
  one-Connection owner/except-outside pattern, Response-after-commit, strict money,
  manual provenance/no automatic fallback, cursor limitations, no generic mutation
  retry and commit uncertainty. Show the actual-change audit predicate explicitly.
  Link the PEI-014 real-resource obligations, all-field private failure/cleanup
  rules and PEI-023 primitive contract. Explain request_id cannot grant any replay,
  authorization or ownership guarantee. Keep the existing schema/primitive guide
  intact and add the new API link there and in CODEX_START_HERE.
- [ ] **Reconcile only the approved V1 §15 filter staging.** Annotate the current
  implemented subset and defer merchant/text/amount search to PEI-083, absent
  evidence/reimbursement filters to their domains. Preserve eventual requirements,
  authoritative audit schema and earlier product semantics. Update PEI-024 roadmap
  status/evidence only after work/validation; do not mark PEI-025 started.
- [ ] **Run final validation on the restored implementation tree.** Use full backend
  pytest with a fresh real PostgreSQL target, zero required skips/xfails, full-head
  model/migration parity, Ruff/format, strict mypy, lock/diff checks and catalog-wheel
  packaging proof. Preserve PEI-011–023 regression behavior. Production gains only
  five routes and audit table/two indexes; no transaction schema changes, UI,
  dependency upgrade, outbox, /me change or public audit endpoint.
- [ ] **Review scope and commit explicit final test/doc paths** as
  `docs: record transaction API and durable audit contracts`. The validated code
  must equal the committed implementation tree; substantive fixes rerun affected
  checks and the necessary final gate.
- [ ] **Record actual evidence separately** in docs/validation/pei-024.md: accepted
  predecessor, reconciled execution/validated implementation SHAs, migration path,
  safe commands/counts, real isolation/locking/rollback/audit/no-op/correlation/
  snapshot/cleanup proofs, privacy/mutation restoration and honest limitations.
  No raw snapshots, identifiers, money, tokens, query/SQL data or URLs. Commit only
  evidence as `docs: record PEI-024 acceptance validation`. Do not claim live
  Supabase/browser or future UI coverage from backend tests.

## Validation commands and disposable database ownership

These commands are **future execution gates**, not evidence that tests ran while
planning. Run at repository root with the accepted private configuration workflow.
Each independent pytest invocation needs a fresh guarded local `pei_*_test` database
via PEI_TEST_DATABASE_URL; do not print its URL or weaken local/name/empty-schema
checks. The session fixture owns its whole empty migrated database. Scenario tests
own only exact synthetic keys; migration/uncertain-commit/privacy/mutation controls
use independently owned databases and do not downgrade the shared session fixture.
Missing PostgreSQL/CREATEDB or skipped acceptance is a blocker, not SQLite coverage.

For each task, run its command red before implementation and green afterward.
Established current-head/earlier API assertions are run alongside changed behavior:

| Task | Focused command |
|---|---|
| 1 | `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_audit_event_models.py backend/tests/test_audit_events_postgres.py backend/tests/test_transaction_api_support.py backend/tests/test_migrations.py backend/tests/test_identity_postgres.py backend/tests/test_transaction_models.py -q` |
| 2 | `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_transaction_api_contracts.py backend/tests/test_transaction_currency.py backend/tests/test_transaction_cursor.py -q` |
| 3 | `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_transaction_api_writes_postgres.py backend/tests/test_transaction_api_support.py -q` |
| 4 | `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_transaction_api_reads_postgres.py backend/tests/test_transaction_cursor.py -q` |
| 5 | `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_transaction_api_http.py backend/tests/test_transaction_models.py backend/tests/test_tenant_harness_http.py -q` |
| 6 | `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_transaction_api_isolation_postgres.py backend/tests/test_transaction_api_concurrency_postgres.py backend/tests/test_transaction_api_support.py -q` |
| 7 | `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_transaction_api_privacy.py backend/tests/test_transaction_api_sensitivity.py -q` |

Final restored-tree gate:

```sh
uv lock --check
make lint-backend
make typecheck-backend
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests -q
git diff --check
```

Catalog packaging: the Task 2 test invokes `uv build --package
personal-expense-intelligence-backend --wheel --out-dir <owned-temporary-directory>`
as an argument list, using the pinned build backend and its private temporary path.
Test offline import/resource loading from that wheel in an isolated environment
without the checkout on the import path or dependency downloads for the catalog
check. Do not commit build output or new dependencies.
Financial fixture values never belong in shell arguments. Evidence includes safe
counts and classifications only. Broaden/repeat testing beyond these gates when
new changes, failures or unresolved concerns justify it, not as unbounded repetition.

## Coverage and handoff

| Approved design area | Owning task/proof |
|---|---|
| §§1–4 baseline, scope, roles and validation order | Gate; Tasks 2/5/6 |
| §§5–6 exact wire values, complete sets, PATCH/provenance | Tasks 2/3/5 |
| §§7–8 locks, caller-owned primitive, commit/error boundary | Tasks 3/6/7 |
| §§9–10 snapshots/list/filter/cursor | Tasks 2/4/6/7 |
| §§11–13 void, legacy states, fixed private errors | Tasks 3/5/6 |
| §14 existing index fit/no predecessor redesign | Tasks 1/4/8 |
| §§15–16 exact ownership/structural privacy | Tasks 1/3/6/7 |
| §17 durable V1 audit/0006/attribution | Tasks 1/3/6/7/8 |
| §§18–20 PostgreSQL, concurrency, sensitivity/native reports | Tasks 3–7 |
| §§21–22 docs and approved boundaries | Task 8; all global constraints |
| User clarification: actual aggregate-change OR predicate | Task 3 named tests; Task 7 mutant |
| User clarification: request_id correlation only | Tasks 1/3/6 repeated-ID/witness tests; Task 7 mutant |

No design decision remains open. This plan still requires approval before execution.
The baseline gate remains mandatory regardless of planning approval. Supported
saves must prove parent + full allocations + required audit event in one commit;
privileged SQL and callers outside supported owners are not protected by a new
aggregate trigger or generalized event framework. Stop after PEI-024 acceptance;
do not begin PEI-025 or implement frontend/manual-entry work.
