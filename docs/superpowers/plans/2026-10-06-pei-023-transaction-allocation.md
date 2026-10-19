# PEI-023 Transaction Allocation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans task-by-task, only after explicit implementation authorization. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Establish canonical, exactly balanced TransactionAllocation persistence and a replacement primitive that a future transaction operation can compose in one outer transaction.

**Architecture:** An additive migration and typed model enforce positive row amounts, canonical uniqueness and same-ledger parent references. An editor-minimum primitive consumes LedgerAccess and an already-active PostgreSQL Connection, locks the Transaction followed by individually ordered Categories, validates a complete desired allocation set, and applies a scoped diff. The caller owns rollback, commit and publication; no allocation or transaction HTTP API is introduced.

**Tech Stack:** Existing Python 3.12, SQLAlchemy 2, Alembic, Pydantic v2, psycopg/PostgreSQL, uv, pytest, Ruff and strict mypy. SQLite is model/migration smoke only. No dependencies, services or frontend changes.

**Spec:** [Approved PEI-023 design](../specs/2026-10-06-pei-023-transaction-allocation-design.md), all seven §15 decisions, plus the user's mandatory deterministic Category lock-order and caller-owned rollback clarifications.

**Status:** Proposed implementation plan for approval. The design is approved by the subsequent user instruction despite its historical proposed-status wording. No implementation is authorized or performed by this document. No PEI-024+ work.

## Baseline and execution gate

Accepted PEI-022 is **10c5c1cd6b2b52d83227e2ed56fd622cb6025e33**.
The inspected main checkout is on `pei-023-transaction-allocation` at
**c68dce5f3998fcdcd07887a7f2339550fe2e1e5c**, whose sole change from that predecessor
is the PEI-023 design document. Production code is the exact accepted predecessor.
Its Alembic head is **20261006_0004**. The excluded PEI-021 `8cf1740` delta is not
an ancestor and must remain excluded. PEI-022's LOW historical membership-removal
snapshot finding remains deferred; no allocation implementation depends on fixing it.

- [ ] After implementation authorization, verify HEAD, clean/understood status,
  ancestry and the complete diff from the accepted SHA. Subsequent approved
  design/plan-only commits are acceptable; do not silently adopt other code.
- [ ] Read AGENTS, CODEX_START_HERE, relevant DESIGN/V1/SECURITY authority, PEI-023
  roadmap, approved design and this plan. Continue in the current main checkout
  and PEI-023 branch; do not create another worktree merely for this ticket.
- [ ] Record the actual execution SHA and confirm only the files below need
  modification. Reconcile unexpected predecessor changes before execution.

## Global Constraints

- Exactly ten allocation columns: id, ledger_id, transaction_id, category_id, amount, source, confidence, user_confirmed, created_at, updated_at. UUID identity and direct ledger ownership; no category_id on Transaction.
- Allocation amount is Decimal/NUMERIC(19,4), **0.0001–999999999999999.9999**. Reuse TransactionAmount unchanged. Zero Transaction requires an empty set; zero/negative allocation rows are invalid. No float coercion or nonzero excess-scale rounding in supported writes.
- Source is exactly user/model/learned_rule/item_rollup/default_unclassified. Confidence is None or finite Decimal [0,1], exactly representable at four places; no float/string coercion. Source and user_confirmed are explicit inputs, not inferred authority.
- Exact caller-supplied total; no automatic Unclassified remainder, scaling, duplicate merging, default creation or repair. A selected fallback must satisfy SYSTEM_FALLBACK-derived identity properties.
- Direct Ledger FK plus same-ledger Transaction/Category composite FKs; immediate, nondeferrable MATCH SIMPLE and NO ACTION on update/delete. One row per ledger/transaction/category.
- Editor minimum via existing PEI-013 check. Every parent/category/child read and mutation uses access.ledger_id. No new membership cache, lookup redesign, unscoped fetch followed by ownership check, or client-selected authority.
- Caller-owned active root PostgreSQL/psycopg transaction, READ COMMITTED / READ WRITE, UTC, transaction-local lock_timeout=5s and statement_timeout=10s. No active savepoint or DBAPI autocommit. The primitive never begins/commits/rolls back/closes a transaction or opens another connection.
- Lock Transaction FOR UPDATE first; lock each requested Category FOR SHARE in ascending UUID order, independent of input order; then child DML. No ledger-wide locks, unordered IN-based lock assumption, automatic retry or optimistic versioning.
- New/changed allocations require active, direction-compatible categories. An inactive row can only be retained with exactly unchanged amount/source/confidence/user_confirmed; direction and fallback checks still apply.
- The full replacement preserves retained UUIDs/created_at, leaves unchanged rows untouched, and updates changed rows' updated_at with statement_timestamp(). Output is detached, immutable, ordered by category UUID and provisional until confirmed outer commit.
- Every primitive failure must escape the outer transaction. Catching it inside and committing preceding parent changes is unsupported. No amount/direction change after validation without another replacement. No hidden rollback-only framework is claimed.
- Same allocation rules for all legal kinds/statuses. Voiding retains rows; user-facing voided-edit/restore policy belongs to PEI-024. Transfers do not become income/spending merely because they have allocations.
- Revision **20261006_0005** follows **20261006_0004**. No backfill or predecessor migration rewrite. Existing positive Transactions may remain unallocated until an explicit balanced save. Populated downgrade destroys allocations and is not a safe operational rollback.
- No HTTP routes, transaction CRUD, standalone allocation reader/committing wrapper, items, evidence, relations, reporting, UI, persistent audit table/outbox, generic repository or UnitOfWork framework.
- Financial fixtures, identifiers, auth data, SQL parameters and URLs must not appear in logs, traceback/JUnit output or committed evidence. Preserve exact full-field assertions behind structural private failure boundaries.

## Review Focus

Each risk has a named regression below; none is delegated to a future ticket to
make PEI-023 pass.

1. Opposite caller order for overlapping Category sets: Task 3 proves actual per-row acquisition order and overlap, including a detector that does not mistake compatible SHARE locks for an ordering proof.
2. A pure validation error does not itself abort PostgreSQL: Task 2 proves parent rollback through the outer owner; Task 4 detects an owner that swallows the error and commits.
3. Logical SQLAlchemy transaction state under real DBAPI autocommit: Task 2 rejects the connection and verifies actual PostgreSQL characteristics.
4. Inactive retention with only provenance/confirmation changed, or parent direction changed: Task 2 rejects those changes; the exception is exact unchanged retention, not a blanket historical-row bypass.
5. Provisional inserted IDs or a lost commit acknowledgement: Tasks 2–3 prove no premature ownership/publication and fail-closed uncertain cleanup without weakening all-field preservation assertions.

## File map

Paths below are relative to the repository root. Files listed as new do not exist
at the inspected baseline; creating them is part of later authorized execution.

| Task | Files | Responsibility |
|---|---|---|
| 1 | New `backend/app/models/transaction_allocation.py`; modify `backend/app/models/{category,transaction,__init__}.py` | Model/source enum, exports, two parent pair indexes only. |
| 1 | New `backend/alembic/versions/20261006_0005_transaction_allocations.py` | Historical self-contained DDL and exact downgrade. |
| 1 | New `backend/app/transactions/allocations_contracts.py` | Immutable strict internal inputs/results and fixed domain errors; no HTTP DTOs. |
| 1 | New `backend/tests/allocation_support.py`, `test_allocation_support.py`, `test_allocation_contracts.py`, `test_allocation_models.py`, `test_allocation_schema_postgres.py` | Private complete snapshots, exact test ownership, validation and row/schema proofs. |
| 1 | Modify `backend/tests/test_transaction_models.py`, `test_migrations.py`, `test_identity_postgres.py` | Explicit current-head table/index/revision expectations only. |
| 2 | New `backend/app/transactions/allocations.py`; new `backend/tests/test_allocation_service_postgres.py`, `test_allocation_composition_postgres.py` | One replacement primitive, caller contract and rollback/commit tests. |
| 3 | New `backend/tests/test_allocation_relationships_postgres.py`, `test_allocation_isolation_postgres.py`, `test_allocation_concurrency_postgres.py`, `test_allocation_migrations_postgres.py` | Actual FK, fresh authorization, locking and migration preservation proofs. |
| 4 | New `backend/tests/allocation_privacy_control.py`, `test_allocation_privacy.py`, `test_allocation_sensitivity.py` | Native child-process privacy and actual production mutation controls. |
| 4 | New `docs/adr/0008-pei-023-transaction-allocation.md`, `docs/validation/pei-023.md`; modify `docs/testing/transactions.md`, `DESIGN.md`, `V1_ENGINEERING_SPEC.md`, `CODEX_START_HERE.md`, `IMPLEMENTATION_PLAN.md` | Approved decisions, concise author contract, narrow authority reconciliation and actual validation evidence. |

Reuse `transaction_support.private_transaction_failures` and its marked-test
fixture-repr plugin, `tenant_support`, `payment_method_support`, existing locally
signed token/verifier helpers, and guarded `owned_database`/`inventory` support.
Do not change their predecessor behavior to simplify this ticket. Full-head metadata
comparison remains unfiltered. Historical 0003/0004 migration tests keep their
explicit revisions and expected historical inventories; they must not follow head.
No application registration, router, provisioning, category-service or money-binder
change is planned.

## Task 1: Allocation model, migration, contracts and private test setup

**Files:** Task 1 rows in the map.

**Interfaces:**

- `TransactionAllocation(Base)` exports the exact ten columns and
  `AllocationSource(StrEnum)` with the five approved lowercase values.
- `AllocationInput` is a frozen, strict Pydantic internal record with
  `category_id: UUID`, `amount: Decimal`, `source: AllocationSource`,
  `confidence: Decimal | None`, `user_confirmed: bool`. Require all five fields,
  allowing explicit None confidence. Forbid unknown fields; use exact UUID/enum/
  bool types rather than wire coercion. Revalidate instances at the service boundary.
- `AllocationRecord` contains `id: UUID`, `category_id: UUID`, `amount: Decimal`,
  `source: AllocationSource`, `confidence: Decimal | None`, `user_confirmed: bool`,
  `created_at: datetime`, `updated_at: datetime` as immutable detached UTC values.
  `AllocationSetResult(allocations: tuple[AllocationRecord, ...], changed: bool)`
  is immutable. All three have fixed redacted diagnostic representations.
- Fixed errors: `InvalidAllocationInput`, `AllocationTransactionNotFound`,
  `AllocationCategoryNotFound`, `AllocationTotalMismatch`,
  `AllocationCategoryIneligible`, `AllocationStateConflict`,
  `AllocationTransactionContractError`, `AllocationInvariantError`.
  Use payload-free messages/arguments; no actual/expected totals, IDs or raw
  validation error objects. Existing InsufficientLedgerRole remains authoritative.
- Test-only `AllocationSnapshot` retains exact ordered all-column rows with
  redacted repr. `snapshot_allocation_database(engine: Engine) -> AllocationSnapshot`
  captures all predecessor tables plus allocations consistently; do not merely
  append a child read to independently captured parent snapshots. This independent
  test observer establishes REPEATABLE READ / READ ONLY before its first SELECT
  for full-table snapshots; that does not change the production write transaction's
  READ COMMITTED contract. Use one aggregate statement for concurrent parent/set
  observations.
- Test-only `AllocationOwnership` tracks exact newly created IDs. Its
  `record_committed_creations(*, ids: tuple[UUID, ...]) -> None` is called only
  after an acknowledged outer commit. `cleanup() -> None` deletes those exact IDs
  before existing Transaction/PaymentMethod/TenantScenario cleanup. Private pending
  setup keys never become ownership on a provisional result, rollback or uncertainty.

- [ ] **Add failing metadata/contract/support tests.** `test_allocation_metadata`
  asserts the exact column set/types/nullability/defaults, all enum values, three
  FKs, four new named indexes across parent/child tables and exported registration.
  `test_strict_allocation_input` covers every field, unknown authority fields,
  invalid UUID/enum/bool types, absent required inputs and constructed-instance
  revalidation. `test_confidence_exactness` covers None/0/1, redundant trailing
  zeros, nonzero excess scale, float/string/bool/int, NaN/infinities and bounds;
  source=user never implies confidence=1 or confirmation. Case parameters contain
  safe labels only; financial values are built within the protected work frame.
- [ ] **Add PostgreSQL row-boundary tests.** `test_allocation_money_boundaries`
  proves typed ORM/Core Decimal round trips at minimum/maximum and with trailing
  zeros; float/int/bool/string, nonfinite and excess-scale binds fail before driver
  INSERT. Raw parameterized SQL independently rejects zero/negative/NULL/NaN/
  overflow, invalid source (including default_unknown/case variants), confidence
  outside [0,1]/NaN and all required-field NULLs. Characterize raw NUMERIC rounding
  for amount and confidence; it does not prove original-input precision/type.
  A tiny positive rounded to zero fails the positive CHECK. SQLite proves only
  migration/model and FK-enabled smoke, never Decimal or lock correctness.
- [ ] **Run these tests red.** Missing model/contracts/table/registration must
  fail their intended assertions/imports. Do not label a missing PostgreSQL target
  or skipped test as a successful red/green cycle.
- [ ] **Implement the exact mapped schema and migration.** Amount uses unchanged
  TransactionAmount with `ck_transaction_allocations_amount_bounds` enforcing
  `amount > 0 AND amount <= 999999999999999.9999`; confidence uses Numeric(5,4,
  asdecimal=True), nullable, with `ck_transaction_allocations_confidence_bounds`
  enforcing NULL or [0,1]. Constrained non-native enum VARCHAR(32) uses
  `ck_transaction_allocations_source`; source has no default. user_confirmed has
  server default false; both UTC timestamps default now(), without update triggers.
  Add `ux_transactions_ledger_id_id`, `ux_categories_ledger_id_id`,
  `ux_transaction_allocations_ledger_transaction_category`, and
  `ix_transaction_allocations_ledger_category` exactly as the design specifies.
  Name FKs `fk_transaction_allocations_ledger`,
  `fk_transaction_allocations_ledger_transaction` and
  `fk_transaction_allocations_ledger_category`. All are immediate/nondeferrable,
  NO ACTION for delete/update; pair references use MATCH SIMPLE. Migration upgrade
  adds pair indexes before children; downgrade drops children before just those
  pair indexes. Do not import evolving model metadata into migration definitions.
- [ ] **Implement strict contracts and private setup.** Use a fresh Decimal
  context for exactness validation, not ambient rounding/traps. Keep validation
  failures payload-free at the primitive boundary; Pydantic hiding input in a
  message alone is not a traceback privacy boundary. Reuse accepted private test
  wrappers; allocation-specific snapshots retain all ten child fields and all
  predecessor fields. Test support distinguishes new IDs from retained rows;
  returned retained rows do not transfer ownership to the current setup owner.
- [ ] **Prove cleanup ownership.** `test_allocation_ownership_after_commit_only`
  covers committed registration, rollback discarding pending keys, partial setup
  failure and uncertain outcome refusing cleanup. `test_allocation_cleanup_is_exact`
  runs two independent scenarios and an unexpected unowned reference; ordinary
  cleanup preserves the other scenario and refuses to broaden deletion. Test-local
  raw constraint cases may use rollback-only savepoints; the production primitive
  will reject an active nested transaction.
- [ ] **Update current-head assertions and run green.** Include allocations and
  0005 in head smoke/alternate-schema checks; add only the new Transaction pair
  index to its current metadata inventory. Preserve all earlier financial and
  route/OpenAPI assertions. Full Alembic/model comparison must include new objects.
- [ ] **Review and commit explicit paths:** `feat: add canonical transaction allocation schema`.

Focused verification after provisioning a fresh guarded test database:

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_allocation_contracts.py backend/tests/test_allocation_support.py backend/tests/test_allocation_models.py backend/tests/test_allocation_schema_postgres.py backend/tests/test_migrations.py backend/tests/test_identity_postgres.py backend/tests/test_transaction_models.py -q
```

## Task 2: Replacement primitive and caller-owned atomicity

**Files:** `backend/app/transactions/allocations.py`, Task 2 test files; extend only the
Task 1 allocation-local support/contracts as needed by these concrete proofs.

**Interface:**

```text
replace_allocations_in_transaction(
    *, access: LedgerAccess,
    connection: sqlalchemy.Connection,
    transaction_id: UUID,
    allocations: tuple[AllocationInput, ...]
) -> AllocationSetResult
```

Private loading/validation/diff functions stay in this module. No standalone
reader, raw-user/role entry point, allocation-row CRUD service or committing wrapper.

- [ ] **Add failing `test_exact_replacement_and_noop`.** Cover create/retain/change/
  remove/add, stable retained UUID/created_at, unchanged rows' exact timestamps,
  changed-row statement timestamp and removed/re-added new identity. Permuted input
  and Category rename/reorder return the same category-UUID order; identical full
  input returns changed=false without DML. The primitive never changes any parent
  field, including updated_at. Use known old fixture timestamps to prove changed
  values rather than sleeping for clock advancement.
- [ ] **Add `test_exact_balance_zero_and_ambient_context`.** Exact sets and explicit
  full/remainder Unclassified pass; under/over/empty-positive/duplicate-category/
  explicit-zero rows fail. Zero plus empty succeeds and can remove an existing set
  alongside an outer amount-to-zero update. Test many-row sums and sums exceeding
  a single column's maximum under altered ambient precision/rounding/traps. A
  positive predecessor without allocations can be explicitly saved with a full set;
  no read/default/backfill manufactures one.
- [ ] **Add `test_category_selection_and_retention`.** Exercise inflow/outflow/both
  against all legal kind/direction/status combinations. New inactive references,
  changed amount, source, confidence or confirmation on an inactive row fail;
  exact retained inactive rows and omission pass. Re-add fails until real Category
  reactivation. Parent direction changes must revalidate retained scope. Selected
  system/reserved-name/default_unclassified rows require the actual fallback
  properties; wrong name/system/scope/active state fails without repair. Missing
  selected fallback is ordinary private not-found. A balanced ordinary set works
  without a global fallback check. No owner-only provisioning checker is called.
- [ ] **Add `test_connection_contract_and_no_transaction_ownership`.** Verify
  actual PostgreSQL READ COMMITTED/READ WRITE, UTC and normalized 5s/10s settings;
  owner establishes them before any resource query. Closed/no-active/nested/
  READ ONLY/wrong-isolation/wrong-settings/real-DBAPI-autocommit contexts fail
  before allocation writes. A SQLAlchemy logical begin with psycopg autocommit
  enabled is specifically rejected. Observe connection events around just the
  primitive: no begin/commit/rollback/close, secondary checkout or reset of owner
  settings. Viewer denial precedes resource SQL. Never validate context by first
  triggering autobegin and then interpreting that as caller ownership.
- [ ] **Add `test_parent_and_allocations_commit_once`.** A test-local outer owner
  creates a new Transaction and its set, or locks/updates amount/direction and
  replaces its set, using the same connection. A separate observer reads parent
  and allocations in one consistent statement: only the old aggregate before
  commit, the complete new aggregate afterward. Track one outer commit and no
  primitive-owned commit. Parent and all new child IDs become cleanup-owned only
  after it is confirmed.
- [ ] **Add `test_allocation_failure_escapes_and_rolls_back_parent`.** For both
  new-parent and existing-parent paths, first execute valid parent changes under
  the parent lock, then cause each class of failure: input/duplicate/zero, total,
  missing/foreign parent or category, inactive/scope/fallback, timeout, child DML
  constraint failure and post-write invariant failure. Domain failures that leave
  PostgreSQL usable are essential cases, not just SQL errors that abort it.
  Catch/classify only after the outer transaction context has exited. Compare
  complete parent/child/predecessor snapshots from an independent observer. New
  parent/children must be absent; existing fields/IDs/timestamps must all match.
  Include strict input construction failing inside the owner, before entering
  the primitive, under the same failure-propagation rule.
- [ ] **Add `test_failure_after_provisional_return_rolls_back`.** Raise outside
  the primitive but inside the owner after a successful replacement; both parent
  and child work rolls back. Register no provisional creation keys. Also model
  failed commit before persistence and lost acknowledgement after real commit
  using a test-local owner in an exclusively owned disposable database. Publish
  neither result as success, perform no retry/compensating delete, and characterize
  confirmed rollback versus unknown outcome honestly. The latter may contain the
  entire new aggregate, never justify a claim of no writes or inferred row ownership.
- [ ] **Run red tests and implement the primitive in this order:**
  1. Enforce editor minimum, validate actual connection contract without changing
     it, revalidate immutable inputs and reject duplicate category IDs.
  2. Lock only `(Transaction.ledger_id=access.ledger_id, Transaction.id=target)`
     FOR UPDATE; use the returned current amount/direction, not detached/cached
     values. Load existing allocations with the same ledger/transaction predicates.
  3. Sort the unique requested UUIDs by `UUID.int`. In that Python order, execute
     **one parameterized, ledger-and-ID-scoped Category SELECT FOR SHARE per UUID**,
     completing each execute before the next. In SQLAlchemy use the SHARE form
     of with_for_update, not KEY SHARE. Inspect active/scope/fallback only from
     locked rows; do not filter inactive rows away. No unordered multi-row IN query
     is an acceptable substitute. This small-cardinality choice fixes acquisition
     order without depending on planner output. Do not parallelize these reads.
  4. Validate eligibility and exact sum under a fresh context with precision
     `19 + len(str(max(len(allocations), 1)))`; compare with the locked parent.
     Reject missing remainder rather than fill it.
  5. Apply scoped deletes for omissions, updates for changed retained rows and
     UUID inserts for new rows. Every UPDATE/DELETE includes ledger, transaction
     and allocation identity. Never reparent/change a retained category key.
  6. Reload the scoped stored set; compare intended complete content and exact
     PostgreSQL NUMERIC total (empty aggregate means zero), materialize ordered
     detached records and return changed. Unexpected contents raise the invariant
     error; they are not a warning or successful partial result.
- [ ] **Keep the outer contract explicit in docstrings and tests.** The primitive
  raises and performs no rollback itself. A supported test owner has the shape
  `try: with engine.begin(): parent writes; primitive; materialize` followed by
  an outer except; publication/ownership follows only the successful context exit.
  Never put a suppressing except/pytest.raises around the primitive *inside* that
  with block. A successful call followed by another parent amount/direction edit
  requires revalidation before commit. PEI-024 must reproduce these proofs in its
  real transaction service; no product owner or HTTP success is implemented here.
  Driver/SQLAlchemy errors also escape to that owner; do not relabel arbitrary
  FK/CHECK/unique/programming failures as availability or user conflicts. No new
  DB error classifier is needed. Later HTTP mapping must retain the existing
  narrow database_unavailable classification after rollback. Do not log exception
  objects, SQL parameters or financial locals.
- [ ] **Run green and commit explicit paths:** `feat: add atomic allocation replacement primitive`.

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_allocation_service_postgres.py backend/tests/test_allocation_composition_postgres.py -q
```

## Task 3: Relational isolation, deterministic concurrency and migration preservation

**Files:** Task 3 test files; narrow additions to allocation_support for exact
committed setup, redacted observations and bounded test gates only.

**Interfaces:** Use the Task 2 primitive unchanged. Resolve actual access through
`verify_token` and `require_ledger_access` in a fresh clean authorization Session,
then open the independent resource transaction. Reuse local JWT signing and mock
JWKS transport; no manufactured acceptance LedgerAccess or membership mock.
Use exact committed TenantScenario A/B/shared-ledger setup and existing Category
HTTP operations for compatibility. No new allocation test route is needed.

- [ ] **Add `test_allocation_pair_fks_and_uniqueness`.** Raw SQL independently
  rejects A child→B Transaction and A child→B Category, and the reverse, on INSERT,
  parent-ID UPDATE and ledger-ID UPDATE. Include dangling keys, active/inactive/
  system categories and confirmed/voided parents. Valid same-ledger historical
  inactive references remain structurally legal. Duplicate category rows fail
  PostgreSQL uniqueness; retained parent deletion/rekey/ledger move fails without
  cascade or retargeting. Test each FK separately so another violation cannot
  conceal a missing same-ledger constraint.
- [ ] **Add `test_allocation_service_ab_matrix_and_fresh_roles`.** A/A and B/B
  replacements return exactly their own IDs/content; foreign Transaction IDs equal
  missing-parent errors, and foreign Category IDs under an authorized parent equal
  missing-category errors. Same display metadata never merges tenants. Viewer
  fails before resource SQL; editor/owner succeed; roles elsewhere grant nothing.
  Shared-ledger minimum comes only from that membership. Same token after committed
  downgrade/revocation fails the next fresh lookup/operation with complete unchanged
  snapshots. Unknown verified subject does not provision. This is service-level
  evidence, not unimplemented PEI-024 HTTP acceptance or a predecessor test repair.
- [ ] **Add `test_category_and_void_history_preserved`.** Capture all parent and
  child fields before real Category API deactivate/reactivate, then assert exact
  equality afterward. System Unclassified protection remains covered. Explicit
  parent void/status timestamp change preserves child rows. Low-level replacement
  is status-neutral; do not invent a user-facing voided-edit policy.
- [ ] **Add `test_same_parent_replacements_serialize`.** Hold the first completed
  replacement before commit; start a second on its own connection and observe its
  actual backend PID blocked by the holder via pg_blocking_pids. Release only after
  proving the wait. The second sees current state and commits a complete winning
  set, without mixtures/duplicates; observer reads never combine separate snapshots.
- [ ] **Add `test_amount_direction_edit_and_replacement_serialize`.** Use a
  test-local amount/direction editor following Task 2's outer contract. Gate both
  acquisition orders. A waiter carrying the old amount or incompatible category
  scope must read the newly committed parent and fail, rolling back its preceding
  parent changes. The successful order commits matching parent/set together.
  Parent amount reads before the lock cannot satisfy this regression.
- [ ] **Add `test_category_locks_follow_uuid_order_for_opposite_inputs`.** Create
  two different Transactions in one ledger and overlapping Category sets whose
  inputs list common IDs in opposite orders. Generate IDs, establish their expected
  ascending UUID order independently in the test, and vary input permutations.
  Attach test-only SQLAlchemy execution listeners to each worker connection;
  capture completed single-row Category SHARE acquisitions privately, never log
  SQL/parameters. Gate each worker immediately after it acquired the smallest
  shared UUID and before its next Category query. Both must reach the bounded
  rendezvous while their distinct Transaction locks and common SHARE locks remain
  held. Then release and assert each actual acquisition trace equals its sorted
  requested IDs and both complete exact balanced sets. A missing rendezvous or
  wrong trace fails; worker start/no-deadlock/completion alone is insufficient.
  SHARE locks are mutually compatible, so this test explicitly proves order as
  well as overlap rather than expecting opposite order alone to cause a deadlock.
- [ ] **Add `test_category_deactivation_and_selection_serialize`.** Gate the real
  Category mutation after its row update but before commit; new selection must
  block, then reject its committed inactive state. Reverse the order: hold the
  selection SHARE lock, prove the real Category writer blocks until allocation
  commit, then allow deactivation and verify history. Use events plus an independent
  blocking-PID observer; no sleeps. Include different Transactions selecting the
  same unchanged Category and an unrelated ledger progressing while a holder is
  gated, excluding accidental parent/ledger/global serialization.
- [ ] **Add `test_allocation_parent_fk_races`.** For Transaction and Category
  parents, test child INSERT versus parent DELETE/rekey in both orders. Establish
  the intended FK wait with PostgreSQL observations; require the expected FK loser
  classification and exact final state. Raw SQL isolates FK behavior from service
  prechecks. Restore exact test-only rekey/deletion data before FK-safe cleanup.
  Every concurrency test has bounded event/observer/worker waits, local timeouts,
  release/join/rollback in finally and private error classifications. Timeouts or
  deadlocks are failures, not acceptable evidence of serialization.
- [ ] **Add `test_allocation_upgrade_and_exact_downgrade`.** In a separately owned
  empty disposable database, upgrade to exact 0004; populate complete predecessor
  graphs, ordinary/system/inactive categories, optional Cash/cards and Transactions
  including positive and zero facts. Capture exact all-column predecessor rows and
  full catalog inventory. At 0004, use the accepted six-table predecessor snapshot;
  do not call an allocation-table reader before that table exists. Upgrade to 0005
  preserves predecessor rows/inventory except the explicitly
  added pair keys and new child objects, and creates zero allocations. Insert valid
  allocations; downgrade to 0004 preserves every predecessor row/schema object and
  drops only PEI-023 objects. Re-upgrade restores the same head inventory with empty
  allocations. Do not filter away predecessor fields/indexes or modify shared
  session-fixture schema. Record the destructive populated downgrade limitation.
- [ ] **Run the new proofs, add minimal test-local support where red, then run
  green.** Correct constraints may already satisfy new relationship tests; do not
  fabricate a red claim. Task 4 establishes deliberate defect sensitivity.
- [ ] **Review and commit explicit paths:** `test: prove allocation isolation and serialization`.

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_allocation_relationships_postgres.py backend/tests/test_allocation_isolation_postgres.py backend/tests/test_allocation_concurrency_postgres.py backend/tests/test_allocation_migrations_postgres.py -q
```

## Task 4: Private failure evidence, sensitivity and author documentation

**Files:** Task 4 rows in the map; fix only allocation-local tests/support as
needed. No predecessor privacy correction or unrelated LOW finding is absorbed.

**Interfaces:** Native control
`run_control(setup: AllocationSetup, case: str, trace: str) -> str` belongs only to
`allocation_privacy_control.py`; `AllocationSetup` is a redacted test fixture record
in allocation_support holding its actual scenario and parent/ownership setup.
It returns fixed outcomes, not reports, financial values or exception objects.
Child processes use owned disposable databases, owner-only temporary artifacts,
bounded execution, exact source/schema restoration and finally cleanup.

- [ ] **Add `test_actual_allocation_callers_keep_reports_private`.** Force failures
  in actual input validation, typed bind/raw SQL rejection, primitive assertion,
  caller rollback snapshot, Category API history and populated migration comparison.
  Native pytest captures stdout/stderr/logs, long and full traceback, --showlocals
  with untruncated argument/locals verbosity, complete JUnit and passing case names/
  callspecs. Scan monetary representations, confidence/scalars, all relevant UUID
  canonical/hex forms, category/merchant/source/notes/payment metadata, URLs and
  JWT/auth payloads. Never emit scanner needles or raw artifacts on mismatch.
- [ ] **Keep exact comparisons and structural privacy together.** Reuse redacted
  fixture arguments and work/cleanup frames that unwind before fixed outer failure.
  Construct private payloads inside those frames, not parametrization (safe ids
  alone do not protect callspec values). Inspect both logging buffers; clear them
  when necessary. Snapshot equality keeps every field. SQLAlchemy exceptions and
  Pydantic input details must not cross the visible failure boundary. Scanner and
  capture frames also unwind before parent assertions. Distinguish scalar values
  from incidental numeric substrings; cancellation/skip/exit are not swallowed.
- [ ] **Add `test_allocation_mutants_fail_and_restore` against actual production
  code/constraints.** Each selected original regression must first pass, fail for
  the intended defect, then pass after exact restoration. Require these controls:

  | Disposable defect | Intended detector |
  |---|---|
  | Replace Transaction pair FK with a global transaction-ID FK | Independent cross-ledger INSERT/UPDATE regression. |
  | Replace Category pair FK with a global category-ID FK | Independent cross-ledger Category INSERT/UPDATE regression. |
  | Drop canonical unique index | Duplicate-category raw SQL regression. |
  | Weaken positive/finite CHECK; bypass actual mapped amount binder | Zero/NaN rejection; pre-driver float/excess-scale rejection respectively. |
  | Permit float/excess-scale confidence in real input validation | Strict confidence contract regression. |
  | Bypass all relevant exact-sum guards | Under/over-balanced supported replacement regression; another guard rejecting the mutation is not sensitivity proof. |
  | Validate from a pre-lock parent read | Gated amount/direction waiter regression detects stale validation. |
  | Iterate requested categories in caller order | Opposite-order test fails its actual acquisition trace, not an incidental timeout. |
  | Remove/downgrade Category SHARE protection | Gated deactivation/selection regression detects the missing real wait. |
  | Allow changed inactive/wrong-direction category | Exact eligibility and inactive-retention regressions. |
  | Accept incompatible fallback or ordinary category with default_unclassified | Fallback/provenance regression without repair. |
  | Automatically fill a short set | Exact caller-set regression. |
  | Remove actual parent/category ledger predicates | Missing-versus-foreign errors and state preservation; a later FK failure is not the required private not-found result. |
  | Commit inside the primitive | Failure-after-provisional-return/outer rollback regression. |
  | Weaken real private caller boundary or use raw payload callspecs | Native artifact scanner detects actual disclosure. |

- [ ] **Add an explicit caller-contract sensitivity control.** In the disposable
  test-local owner only, catch AllocationTotalMismatch *inside* the outer transaction
  and let it commit earlier valid Transaction changes. Run the same complete-state
  rollback regression; it must fail because parent-only work persisted. Restore
  that owner exactly and require green. This intentionally unsupported mutation
  shows why exception propagation is mandatory: the primitive cannot force arbitrary
  callers to roll back a still-usable DB transaction. No bad example remains as a
  supported helper, production flag or future PEI-024 template.
- [ ] **Verify sensitivity evidence.** Record selected regression identity and
  fixed detected/restored outcome. Import/setup failures, missing DB, skips,
  unrelated timeout/deadlock and wrong assertions do not count. Source restoration
  is byte-for-byte; schema restoration equals original catalog inventory. No
  mutated source or alternate production path enters a commit.
- [ ] **Write ADR-0008 and narrow authority updates.** Record the approved >0
  tightening/zero empty-set rule, concrete default_unclassified spelling, confidence
  contract, same-ledger pair keys, exact-set policy, inactive retention, per-UUID
  SHARE acquisition and exception-outside-owner rule. Update only allocation amount
  CHECK in V1 §6.15 and the corresponding direct ledger/timestamp/source clarification
  in DESIGN §13.2; link the ADR for service versus DB guarantees and no-backfill
  limitations. Preserve predecessor topology, category/method/Transaction semantics.
- [ ] **Extend the short transaction author guide.** Document the one Connection
  entry point, transaction setup before resource SQL, parent-before-category lock
  order, no exception suppression, no post-validation parent edits, provisional
  results/keys, exact inactive retention and explicit Unclassified. Show one correct
  caller boundary with its except outside the transaction, not a second production
  wrapper. Record PEI-024's obligations: real HTTP raw-input/auth/scoped queries,
  aggregate read consistency, parent+allocation rollback and post-commit publication,
  stale authorization, API-specific A/B proofs, voided-edit decision and sensitivity.
  Do not implement or mark those future obligations complete. Add concise links in
  CODEX_START_HERE and PEI-023 roadmap status/evidence only.
- [ ] **Run final acceptance after restoration.** Run full backend tests against
  actual PostgreSQL, with zero required skips/xfails, plus Ruff/format/mypy/lock and
  diff checks. Retain PEI-011–022 backend regressions and full-head model parity.
  Confirm production routes/OpenAPI exactly match the predecessor, only the approved
  schema objects and internal modules are new, and frontend/dependencies are unchanged.
- [ ] **Review scope and commit explicit implementation/test/documentation paths:**
  `test: verify allocation privacy and acceptance`. The committed implementation
  tree must be the validated tree; rerun affected checks after substantive fixes.
- [ ] **Record actual evidence separately** in docs/validation/pei-023.md: accepted
  predecessor and validated implementation SHAs, migrations, safe commands, counts,
  actual database characteristics, ordering/rollback/concurrency and sensitivity
  outcomes, exact restoration and limitations. No raw snapshots/reports/IDs/amounts/
  URLs/tokens. Use a documentation-only commit:
  `docs: record PEI-023 allocation validation`. Do not claim acceptance or tests
  before execution, or browser/live-provider/PEI-024 HTTP proof from these tests.

## Validation commands and database ownership

All commands above and below are for future authorized execution, not evidence of
runs during planning. Supply PEI_TEST_DATABASE_URL privately through the accepted
workflow to a fresh guarded local `pei_*_test` database for each independent pytest
invocation. Keep URL validation, empty-schema refusal and migration ownership
unchanged. Missing PostgreSQL/CREATEDB blocks acceptance; SQLite cannot substitute.
The session fixture owns its empty disposable database; ordinary scenarios delete
only exact committed keys. Independent migration/privacy/mutation runs own their
separate databases and never downgrade the shared session fixture.

```sh
uv lock --check
make lint-backend
make typecheck-backend
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests -q
git diff --check
```

Focused Task 4 command, also with its own fresh guarded target:

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_allocation_privacy.py backend/tests/test_allocation_sensitivity.py -q
```

No financial fixture values belong in shell arguments or retained validation
output. No browser flow changes here; a backend-only run does not establish fresh
frontend/Supabase acceptance. Repeat testing beyond these gates only for new
changes, failures or unresolved concerns.

## Completion and handoff boundary

The later implementation is complete only when the additive schema, same-ledger
references, Decimal/strict inputs, exactly balanced replacement, ordered Category
locks, outer rollback/commit composition, migration preservation, private diagnostics
and sensitivity controls pass authoritative PostgreSQL acceptance. These guarantees
apply to supported writes: raw privileged SQL, arbitrary callers swallowing errors,
or later amount edits bypassing validation can still violate aggregate semantics.
There is no trigger or rollback-only framework claiming otherwise.

All seven design decisions and the two planning requirements are settled. This
plan requires approval before execution. PEI-024 must retain the explicit outer
failure-propagation rule and prove its concrete HTTP owner; PEI-025 and all later
product work remain unauthorized.
