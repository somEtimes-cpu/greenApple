# PEI-022 Transaction Schema Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans task-by-task, only after explicit implementation authorization. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Establish the approved Transaction table, enums and monetary/relational invariants without exposing transaction operations.

**Architecture:** A typed SQLAlchemy model and additive Alembic revision enforce row integrity and same-ledger payment references. A narrow Decimal binding type rejects lossy supported writes; PostgreSQL constraints separately protect stored values. Resource-local tests prove these boundaries without changing authentication, provisioning or existing resource behavior.

**Tech Stack:** Existing Python 3.12, SQLAlchemy 2, Alembic, psycopg/PostgreSQL, uv, pytest, Ruff and strict mypy. SQLite is migration/model smoke only. No dependency upgrades or new services.

**Spec:** [Approved PEI-022 design](../specs/2026-10-06-pei-022-transaction-schema-design.md), all seven §15 decisions and both subsequent planning requirements.

**Status:** Proposed implementation plan for approval. No implementation is authorized or performed. No PEI-023+ work.

## Execution prerequisite: reconcile the predecessor

Accepted PEI-021 is **2fd1d522afdfedd1ef7e2334b11473c9e1c080f8**. The inspected
checkout is **8cf1740217cf9d66c9c925e1d50c45f89cfcffc2**, an additional,
**unaccepted** payment-input privacy/OpenAPI-metadata commit. It changes no model
or migration, but that does not authorize its inclusion.

- [ ] Before code edits or implementation commits, record `git rev-parse HEAD`,
  `git status --short` and the named predecessor delta. Read the approved design,
  this plan, repository authority and any applicable local instructions again.
- [ ] **Default:** prepare an isolated execution branch/worktree from exact
  `2fd1d522afdfedd1ef7e2334b11473c9e1c080f8`, using the worktree workflow at execution
  time. Preserve the current checkout and transfer only the approved PEI-022
  design/plan documents. Before the first PEI-022 commit, verify that HEAD is the
  exact accepted SHA and tracked code matches it. Do not reset or discard 8cf1740.
- [ ] **Alternative only with separate acceptance:** review the predecessor delta
  outside PEI-022, obtain explicit acceptance, then record the adopted full SHA in
  the design, plan and eventual validation record. Reconcile affected file/test
  assumptions before execution. Merely running its tests is not acceptance.
- [ ] Do not cherry-pick, copy or quietly retain 8cf1740 as PEI-022 work. In the
  default path, use helpers available at 2fd1d522. New transaction tests must meet
  this ticket's approved privacy requirements independently; they must not depend
  on the new rejected-payment-input test/helper changes present only at 8cf1740.

This is a required execution gate, not permission to review/accept the predecessor,
switch branches, or implement now. The migration predecessor under either path is
still **20261005_0003**; changing the accepted Git baseline must remain explicit.

## Global Constraints

- Exactly the sixteen columns in design §2. Direct ledger ownership; creator FK is provenance, not membership or permission. No category_id, merchant/proposal placeholder FK, transfer linkage or new product table besides transactions.
- Directions inflow/outflow. Kinds purchase/income/refund/reimbursement/transfer/adjustment. Statuses confirmed/voided; server default confirmed. Use constrained VARCHARs, not PostgreSQL native enum types.
- Purchase is outflow only; income/refund/reimbursement are inflow only; transfer/adjustment permit either. Both statuses obey the same CHECK. No inference or reclassification.
- Amount is finite Decimal/NUMERIC(19,4), inclusive 0.0000–999999999999999.9999. Zero is valid. Supported typed binds never coerce float/int/bool/string or round nonzero excess fractional digits. Raw SQL/NUMERIC coercion is a separate, explicitly limited boundary.
- CHAR(3) currency CHECK guarantees the stored uppercase ASCII shape only. PostgreSQL padding/coercion/casting must be characterized explicitly. Exact wire input and ISO catalog membership belong to PEI-024. No currency fallback, ledger-base-currency equality or FX conversion.
- occurred_on is a required business DATE; occurred_at is optional TIMESTAMPTZ. No invented time, UTC-date equality CHECK or historical timezone recomputation. Row timestamps default to now(); later writes explicitly advance updated_at. No update/audit trigger.
- Void retains the financial fact; a future void operation changes status/updated_at only. Transfer is one directional observation. Future totals exclude voided records and transfers as specified; no reporting, transition enforcement, restoration operation, automatic second leg or pairing is built here.
- Optional payment reference uses the immediate MATCH SIMPLE same-ledger composite FK with NO ACTION update/delete. Inactive historical references remain valid. Cash remains optional, including zero Cash rows; no initialization, repair or provisioning change.
- Only the two transaction lookup indexes and prerequisite PaymentMethod pair unique index. Add revision 20261006_0004 after 20261005_0003; no backfill, predecessor migration rewrite or user-data rewrite.
- No transaction API/service/DTO, allocations, financial posting, frontend, evidence, claims, recurring transactions, reconciliation, reports, persistent audit table/outbox, RLS or generic repository/framework.
- Guarded disposable local pei_*_test PostgreSQL databases remain mandatory. Preserve URL checks, empty-schema refusal and migration ownership. Acceptance requires zero required skips/xfails, explicit commits, bounded observations/gates and exact owned-row cleanup.
- Financial test values, IDs, SQL parameters, database URLs and auth payloads must not enter diagnostics/evidence, including traceback locals and JUnit/callspecs. Synthetic data does not remove this requirement.

## Review Focus

1. Low ambient Decimal precision, signed zero and redundant trailing zeros must not corrupt valid magnitudes or permit rounding (Tasks 1–2).
2. CHAR coercion can accept a longer original input while leaving a valid stored currency; tests and documentation must describe that accurately (Task 2).
3. A valid payment UUID from another ledger must fail on both INSERT and UPDATE, including voided rows and inactive methods (Task 3).
4. A moving Alembic head must not invalidate historical predecessor tests or hide accidental predecessor changes (Tasks 2–3).
5. Intentional assertion/driver failures must not disclose complete financial records through the real caller's traceback or pytest parameters (Tasks 1, 4).

## File map

| File | Responsibility |
|---|---|
| Create `backend/app/db/transaction_amount.py` | Narrow Decimal-only NUMERIC(19,4) binding type. |
| Create `backend/app/models/transaction.py`; modify `backend/app/models/__init__.py` | Transaction and three value enums; metadata registration. |
| Modify `backend/app/models/payment_method.py` | Add only ux_payment_methods_ledger_id_id. |
| Create `backend/alembic/versions/20261006_0004_transactions.py` | Additive table/index/FK migration and precise downgrade. |
| Create `backend/tests/transaction_support.py`, `test_transaction_support.py` | Resource-local private failure/snapshot boundaries and exact committed transaction ownership; no base-harness expansion. |
| Create `backend/tests/test_transaction_amount.py`, `test_transaction_models.py` | Binding rules, enums, exact metadata and portable smoke. |
| Create `backend/tests/test_transaction_schema_postgres.py` | Actual PostgreSQL money, enum, currency, text/date/default constraints and parity. |
| Create `backend/tests/test_transaction_relationships_postgres.py` | Same-ledger FKs, historical references and existing payment API compatibility. |
| Create `backend/tests/test_transaction_concurrency_postgres.py` | Deterministic parent/child FK races. |
| Create `backend/tests/test_transaction_migrations_postgres.py` | Populated predecessor preservation, exact downgrade and re-upgrade. |
| Create `backend/tests/transaction_privacy_control.py`, `test_transaction_privacy.py`, `test_transaction_sensitivity.py` | Native failure-artifact controls and disposable production constraint/binding mutations. |
| Modify `backend/tests/test_migrations.py`, `test_identity_postgres.py`, `test_payment_method_schema_postgres.py` | Exact current-head/table updates and pin the historical payment re-upgrade to its named revision. |
| Create `docs/adr/0007-pei-022-transaction-schema.md`, `docs/testing/transactions.md`, `docs/validation/pei-022.md` | Approved semantics, short author guide, actual sanitized execution evidence. |
| Modify `DESIGN.md`, `V1_ENGINEERING_SPEC.md`, `CODEX_START_HERE.md`, `IMPLEMENTATION_PLAN.md` | Narrow approved ownership/staging clarification and links/status for this schema milestone. |

No changes to existing production routes, auth/provisioning services, payment DTOs,
category behavior, frontend, lockfiles or test-database guards are planned. No
existing evidence record is rewritten. Files above are future work, not created
by approving this document alone.

## Task 1: Decimal binding and private unit-test boundary

**Files:** Create transaction_amount.py, transaction_support.py,
test_transaction_amount.py and test_transaction_support.py from the file map.

**Interfaces:**

- `TransactionAmount(TypeDecorator[Decimal])`, backed by
  `Numeric(19, 4, asdecimal=True)`, with `cache_ok = True`.
- `process_bind_param(self, value: object, dialect: Dialect) -> Decimal | None`:
  return None for SQL NULL handling by the column's NOT NULL constraint; otherwise
  accept Decimal only and return its exact four-place canonical value. Reject
  invalid input with fixed `ValueError("Invalid transaction amount")`.
- Test-only `PrivateTransactionFailure`, `ensure(condition: bool) -> None`, and
  `private_transaction_failures[**P](test: Callable[P, None]) -> Callable[P, None]`.
  Preserve pytest fixture discovery; private work/cleanup frames must unwind before
  a fresh fixed assertion is raised outside the handler. Unexpected private work
  failures still fail the test, without rendering their exception/parameters.

- [ ] **Write test_binding_cases and test_private_failure_unwinds_work_frame first.**
  Parametrize harmless case names, constructing
  values inside protected work frames. Test Decimal zero, negative zero, minimum
  quantum, ordinary fractional values, maximum and redundant trailing zeros.
  Reject negative values, one quantum beyond maximum, nonzero fifth-place digits,
  NaN/sNaN/infinities, float, int, bool and string. None reaches DB null validation.
- [ ] **Add test_binding_ignores_ambient_context.** Run valid/invalid cases with low precision,
  differing rounding modes and traps; preserve the caller's context. Canonical
  zero is unsigned; values retain exact equality and four-place representation.
  Out-of-range or nonzero inexact values with huge exponents must produce the same
  fixed rejection without overflowing a precision-dependent intermediate; an
  exponent attached to zero must not invalidate zero. Tests must not compute
  expected money via float.
- [ ] **Verify red.** Run the two new unit files with the command pattern below;
  missing binding/helper implementation is the expected initial failure. Do not
  expose private test parameters while establishing red.
- [ ] **Implement the minimal binding type and test boundary.** Check Python type,
  finiteness and bounds before exact-scale canonicalization. Use a local Decimal
  context sufficient for nineteen digits; compare exact value before accepting
  quantization. No general money library, result conversion through float, custom
  database type or global Decimal-context change. Test boundary messages/reprs
  contain no value, SQL, URL or exception repr.
- [ ] **Verify green and review.** Unit tests pass; compilation remains NUMERIC(19,4).
  Privacy-boundary tests preserve real failures rather than turning them into a
  pass. Run Ruff/mypy for the new code. Final native artifact proof follows in Task 4.
- [ ] **Commit this coherent deliverable** after review, using explicit file paths:
  `feat: add exact Decimal transaction amount binding`.

Future focused command:

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_transaction_amount.py backend/tests/test_transaction_support.py -q
```

## Task 2: Transaction model, additive migration and stored-value invariants

**Files:** Create transaction.py, 20261006_0004_transactions.py,
test_transaction_models.py and test_transaction_schema_postgres.py. Modify model
registration, PaymentMethod's indexes and the three named predecessor test files.
Extend transaction_support.py only for exact row snapshots/setup needed here.

**Interfaces:**

- Export `Transaction`, `TransactionDirection`, `TransactionKind`, `TransactionStatus`
  from `app.models`. Enums use Python StrEnum with uppercase member names and the
  approved lowercase values. SQLAlchemy non-native Enum mappings use
  `values_callable` to persist values, `validate_strings=True`, the exact VARCHAR
  lengths and named CHECK creation. Raw SQL tests independently exercise DB CHECKs.
- Preserve all sixteen columns, nullability/defaults and text semantics in design
  §2. Map amount with Task 1's TransactionAmount; migration uses plain Numeric(19,4).
- `TransactionSnapshot` has redacted repr and complete ordered rows; equality
  includes every selected column. `snapshot_transactions(engine: Engine) ->
  TransactionSnapshot` must not dump raw rows when a comparison fails.
- Migration `revision = "20261006_0004"`, `down_revision = "20261005_0003"`;
  `upgrade() -> None` and `downgrade() -> None` use fixed historical definitions,
  never import evolving application model metadata.

- [ ] **Write test_exact_metadata_and_route_inventory and PostgreSQL parity tests.**
  Assert the exact sixteen
  columns, enum values, declared types/defaults, nullable text, PK/FKs/indexes and
  exported registration. Migration-created metadata must match the full registered
  model with no ignored transaction/payment differences. Assert unchanged normal
  application route/OpenAPI path-method inventory and no deferred tables/probes.
- [ ] **Write test_direction_kind_status_matrix and test_text_and_required_fields.**
  Use raw parameterized SQL for CHECK/FK tests
  so Python enum/binding validation cannot falsely supply DB evidence. Cover all
  24 direction × kind × status combinations: 16 accepted, 8 rejected; unknown,
  case-mismatched and NULL enums; confirmed default and rejection of literal void.
  Test every required column, text NULL/nonblank/255-character limits, nullable
  nonblank notes and no invented counterparty exclusivity rule.
- [ ] **Write test_typed_money_round_trip and test_raw_numeric_storage_boundary.**
  Both ORM and typed Core return
  exact Decimal at zero, minimum quantum and maximum, including changed ambient
  context. Invalid supported binds fail before an INSERT reaches the driver;
  record only an INSERT counter, never SQL/parameters. Direct SQL independently
  rejects negative/NULL/NaN/overflow/nonfinite stored values. Characterize raw
  NUMERIC rounding, including a tiny negative rounded to zero, in rollback-only
  cases; do not label those accepted coerced values a binding guarantee.
- [ ] **Write test_currency_char_coercion.** The required PostgreSQL cases are:

  | Original SQL input | Expected observation |
  |---|---|
  | `USD` | Accepted stored three-letter value. |
  | `US` | CHAR pads, but its stored semantic length is short; CHECK rejects. Separately observe char_length/octet_length of the cast. |
  | Lowercase, digits, blank or Unicode lookalikes | Stored-value CHECK rejects. |
  | `USD `, including excess trailing spaces | PostgreSQL can discard excess spaces and store USD; acceptance is expected, not a missing CHECK. |
  | Uncast `USDX` assigned to the column | Non-space overlength assignment fails, normally SQLSTATE 22001. |
  | Explicit `CAST('USDX' AS CHAR(3))` assigned to the column | Cast truncates to USD before CHECK; accepted stored value is expected. |
  | A shape-valid value distinct from ledger.base_currency | Accepted without conversion; this proves neither exact original input nor ISO catalog membership. |

  Observe coercion using actual PostgreSQL and parameterized statements. Do not
  weaken or replace CHAR(3) to make the tests promise original-input rejection.
  PEI-024 will reject invalid wire input before casting and enforce catalog membership.
- [ ] **Write test_occurrence_and_void_storage.** Set the observation transaction's
  timezone explicitly to UTC. Date-only rows preserve NULL occurred_at;
  aware non-UTC near-midnight inputs round-trip as the same UTC instant while
  occurred_on remains the independent business date. Row creation is separate from
  occurrence. An explicit status/updated_at SQL update preserves all other fields;
  this is schema support, not a void operation or proof of immutable history.
  Use rollback-only transaction/savepoint scopes for Task 2's row cases; the
  committed transaction factory is introduced only in Task 3. Assert fixed
  SQLSTATE/constraint classifications after protected driver-error handling, not
  raw exception messages. Constraint, NOT NULL, FK and typmod failures are distinct.
- [ ] **Verify red**, then implement the exact model/migration. Name the enum
  CHECKs ck_transactions_direction, ck_transactions_kind and ck_transactions_status;
  add ck_transactions_direction_kind and ck_transactions_amount_bounds. Currency
  uses ck_transactions_currency_shape with length plus three substr character
  membership checks against the explicit 26 uppercase ASCII letters; no
  locale-dependent uppercase-only test or PostgreSQL-only regex.
  Add named nullable text checks matching design §2 in both metadata and migration.
- [ ] **Install relational objects exactly.** Add nonpartial unique
  ux_payment_methods_ledger_id_id on (ledger_id, id). Direct ledger/creator FKs and
  fk_transactions_ledger_payment_method use NO ACTION; the latter references
  payment_methods(ledger_id, id), is immediate/nondeferrable and has MATCH SIMPLE
  semantics. No duplicate global payment-method FK. Add only
  ix_transactions_ledger_occurred_on_id (ledger_id, occurred_on DESC, id DESC) and
  ix_transactions_ledger_payment_method (ledger_id, payment_method_id).
- [ ] **Preserve migration discipline.** Create the parent index before transactions.
  Downgrade drops the new table/owned objects then only the new parent index, never
  CASCADE or payment_methods. Ordinary transactional DDL; no concurrent-index rollout,
  seed, backfill or default method. Enable SQLite foreign_keys for FK smoke.
- [ ] **Update exact historical expectations.** Current-head checks become 0004
  and SQLite table smoke includes transactions. In the existing payment migration
  test, replace its final moving-head re-upgrade with exact 20261005_0003 so its
  historical inventory remains valid. Do not filter new objects out of full-head
  parity or rewrite any predecessor migration.
- [ ] **Verify green and review**, then commit with explicit paths:
  `feat: add ledger-owned transaction schema and constraints`.

Focused unit/smoke command:

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_transaction_models.py backend/tests/test_migrations.py -q
```

On a fresh guarded PostgreSQL target, run test_transaction_schema_postgres.py
and the affected identity/payment migration tests using the same pytest prefix.
No PostgreSQL acceptance case may skip because the URL or database privilege is absent.

## Task 3: Same-ledger relationships, history and migration preservation

**Files:** Create the relationships, concurrency and migration PostgreSQL test
files from the file map. Extend transaction_support.py and its focused tests.
Production changes are limited to correcting Task 2 defects within approved scope.

**Interfaces:**

- Reuse accepted PEI-014 `TenantScenario`, commit_pair, commit_role_change,
  commit_membership_removal, token_for and tenant_client; reuse accepted
  payment_method_support.methods for owned direct method creation.
- Test-only `transactions(scenario: TenantScenario) -> Iterator[Transactions]`
  is a context manager. `Transactions.commit_transaction(*, ledger_id: UUID,
  created_by_user_id: UUID, direction: TransactionDirection,
  transaction_kind: TransactionKind, amount: Decimal, currency: str,
  occurred_on: date, payment_method_id: UUID | None = None,
  status: TransactionStatus = TransactionStatus.CONFIRMED,
  occurred_at: datetime | None = None, merchant_display_name: str | None = None,
  source_name: str | None = None, notes: str | None = None) -> UUID` generates
  an ID, inserts in its own explicit transaction and registers that exact key
  only after confirmed commit. Require owned setup ledger/creator keys.
- `Transactions.cleanup() -> None` deletes only registered transaction keys.
  Nest transaction ownership inside method/scenario ownership so cleanup order is
  transactions → payment methods → categories/memberships → ledgers → users.
- Reuse the accepted `owned_database` context manager from
  test_payment_method_schema_postgres.py for isolated migration databases, retaining
  its creation guard and drop-only-if-created behavior. Do not migrate the shared
  session fixture backward or generalize the database harness.

- [ ] **Write exact-ownership tests first.** Two independent scenarios retain their
  own rows. Rollback-only cases claim no committed keys. Complete predecessor/row
  snapshots stay private. Cleanup preserves unrelated rows and fails on unexpected
  unowned references rather than widening deletion. No lookup-by-metadata ownership,
  global truncation or transaction HTTP creation receipt is needed.
- [ ] **Write test_same_ledger_method_references against PostgreSQL.** A/A and B/B references pass;
  A/B and B/A fail for active cards, inactive cards and optional Cash. Exercise
  INSERT, payment_method_id UPDATE and ledger_id UPDATE, including voided rows.
  Compare exact before/after state for each rejected write. Missing ledger/creator
  fails; NULL payment is valid only with a valid direct ledger. A globally existing
  method UUID must not rescue a wrong-ledger reference.
- [ ] **Write historical-reference proofs.** Referenced parent deletion, rekey and
  ledger move fail without cascade or nulling history. Removing creator membership
  leaves the row valid; creator deletion remains FK-restricted. Direct insertion
  referencing an inactive same-ledger method is valid and changes no method state.
  Empty ledgers may have no Cash and gain none from the schema or migration.
- [ ] **Write test_referenced_method_deactivation_preserves_transaction.** With a
  real signed token/JWKS path and
  fresh membership lookup, deactivate a referenced active card and Cash using the
  existing API. Its 204 succeeds; repeated deactivation and reactivation preserve
  method identity and the complete transaction row. No get_external_identity or
  LedgerAccess override and no transaction endpoint/probe.
- [ ] **Write test_parent_child_fk_serialization.** Use two independent connections and a third
  observer. After child INSERT acquires its FK protection but before commit, start
  parent DELETE/rekey; observe pg_blocking_pids for the actual waiting backend before
  releasing child commit, then require parent rejection. Reverse the ordering:
  hold a parent DELETE/key move before commit, observe child INSERT waiting, commit
  the parent and require child rejection. Parameterize delete versus key change.
  Confirm final state with a new connection; neither ordering can commit a dangling
  or cross-ledger link. Set bounded lock/statement deadlines, release gates/join
  workers/dispose connections in finally; no sleeps as overlap evidence.
  Restore any committed test-only parent rekey/ledger move by its exact known keys
  before normal ownership cleanup; never discover cleanup keys by scanning rows.
- [ ] **Write test_populated_predecessor_upgrade_exact_downgrade.** In an independently owned database,
  apply exact 20261005_0003 and commit synthetic users, ledgers, memberships,
  categories and methods, including inactive Cash and identical cards. Capture
  complete private row snapshots and schema inventory. Upgrade to 0004: predecessor
  rows unchanged, transactions empty, only approved table/index/FK additions.
  Insert transactions, downgrade to 0003: all predecessor rows and column/default/
  relation/index/constraint inventories match exactly. Re-upgrade recreates the
  same schema with no transaction backfill. Characterize downgrade's transaction
  data loss without presenting it as safe operational rollback.
- [ ] **Verify red where a control/fixture is missing**, implement only the small
  ownership/observation support, then verify all proofs green. Existing correct
  production constraints may already pass individual relationship tests; Task 4
  supplies deliberate defect detection instead of fabricating a failure claim.
- [ ] **Review and commit** with explicit paths:
  `test: prove transaction tenant integrity and migration preservation`.

Future focused PostgreSQL command, with a fresh guarded target configured:

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_transaction_relationships_postgres.py backend/tests/test_transaction_concurrency_postgres.py backend/tests/test_transaction_migrations_postgres.py -q
```

## Task 4: Failure privacy, sensitivity, documentation and acceptance

**Files:** Create the transaction privacy/control/sensitivity files, ADR, guide and
validation record. Make only the narrow authority/link updates listed in the map.
Correct earlier tests/support as necessary; no predecessor privacy correction is
silently adopted and no production test switch is introduced.

**Interfaces:**

- transaction_privacy_control.py runs disposable native-pytest child cases that
  exercise the actual amount/model/SQL/migration test callers. Child reports and
  sentinel records are owner-only temporary files, removed in finally.
- Outer report/scanner helpers return only a fixed outcome/failure classification.
  Private outputs, SQLAlchemy exceptions, captures and scan needles must leave
  scope before a parent assertion. Reuse accepted structural patterns without
  importing helpers available only in the unaccepted predecessor delta.
- Sensitivity uses isolated databases/processes and exact source restoration;
  mutate actual mapped/migrated constraints or the real binding type, not a copied
  weaker fake. No retained flag or alternate production path.

- [ ] **Add test_actual_transaction_callers_keep_reports_private.** Force a real round-trip assertion failure,
  rejected SQL/binding failure and populated migration/history mismatch. Inspect
  stdout, stderr, long/full tracebacks, --showlocals output with untruncated
  argument/locals verbosity, logging captures and complete JUnit. Also inspect
  passing test names. Cover amount forms, merchant/source/notes, payment metadata,
  transaction/user/ledger UUID canonical and hex forms, URLs and relevant auth
  payloads from the existing API compatibility test. Never store these in committed
  validation evidence. Short numeric metadata needs scalar-aware matching, not
  substring matches against arbitrary addresses/timings.
- [ ] **Prove the private boundary protects actual callers.** Expected failures are
  classified inside protected frames, not returned as exception objects. Deliberate
  mismatches still compare all fields; do not redact rows by omitting sensitive
  columns. Clear both pytest logging buffers on detected disclosure. No raw payload
  in parametrization/callspecs, even with safe ids; construct it after entering the
  protected frame. Scanner/output frames themselves must not disclose on failure.
- [ ] **Add test_transaction_mutants_fail_and_restore.** Require these controls to
  fail for the intended reason:

  | Disposable defect | Required detector |
  |---|---|
  | Remove direction/kind CHECK | An invalid-pair raw SQL regression fails. |
  | Remove amount upper bound | Raw PostgreSQL NaN rejection regression fails. |
  | Bypass actual TransactionAmount guard | Float/excess-scale supported-bind regressions fail at their claimed boundary; a later DB rejection is not a substitute. |
  | Replace composite FK with global method-ID FK | Actual cross-ledger INSERT/UPDATE regressions fail despite valid parent UUIDs. |
  | Alter an observed retained row before real preservation assertion | Exact history/migration equality fails with private output. |
  | Remove real outer failure boundary or restore payload-valued test parameters | Artifact/callspec/JUnit privacy control detects disclosure. |

  Record expected regression identity plus fixed outcome. Import errors, skipped
  PostgreSQL, connection failures and unrelated assertion failures do not count.
  Restore files byte-for-byte and disposable schema in finally; rerun original
  targeted checks successfully. No mutation enters an implementation commit.
- [ ] **Write the approved ADR and short guide.** Record ledger ownership versus
  creator provenance, zero policy, matrix, column staging, Decimal versus stored
  NUMERIC guarantees, CHAR coercion, business dates, void/transfer meaning, parent
  pair-index extension, inactive-method history and destructive downgrade limits.
  Guide future authors to PEI-024 input/catalog/active-selection/authorization tests
  and PEI-023 allocations; this schema is not isolation proof for future APIs.
- [ ] **Make narrow authority updates.** Correct DESIGN §11.2's proposed user_id
  ownership to ledger_id and creator provenance, acknowledge business date/optional
  instant and link the ADR for the approved clarification of non-negative money.
  Annotate V1 §6.13's eventual merchant/proposal references as staged, retaining
  their future requirement; document composite payment integrity via the ADR.
  Add guide links in CODEX_START_HERE and PEI-022 status/evidence in the roadmap.
  Do not rewrite future product requirements or mark future tickets complete.
- [ ] **Run final acceptance after mutations are restored.** Full backend pytest on
  actual PostgreSQL, focused migration/model checks, Ruff, formatting, strict mypy,
  lock consistency and diff hygiene must pass. Confirm zero required PostgreSQL
  skips/xfails and retain all auth/provisioning/category/payment regressions. Missing
  PostgreSQL/CREATEDB is a validation blocker, never a successful SQLite substitute.
- [ ] **Review scope and commit the validated implementation/proofs.** Confirm
  changes fit this file map,
  predecessor code was not imported implicitly, and normal routes/OpenAPI and
  frontend remain unchanged. Commit reviewed code/tests/ADR/guide and authority
  links with explicit paths: `test: verify transaction schema privacy and acceptance`.
  The committed tree must match the tree just validated; any substantive change
  requires the affected checks again.
- [ ] **Record actual evidence in a documentation commit.** Record the reconciled
  accepted predecessor SHA, now-known validated implementation SHA, migration
  revisions, safe commands, counts/outcomes, sensitivity restorations and real
  limitations in docs/validation/pei-022.md, linking it from the roadmap. No raw DB
  snapshot, URL, token, identifier or financial fixture. No full browser flow is
  newly implemented by this schema-only ticket; do not claim live-provider/browser
  acceptance from DB tests.
  Commit only the evidence/status documentation with explicit paths:
  `docs: record PEI-022 schema validation`.

## Validation commands and database ownership

These commands are instructions for later authorized execution, not evidence of
runs during planning. Supply PEI_TEST_DATABASE_URL privately through the existing
workflow; never print it or commit credentials. Each independent pytest invocation
uses a fresh guarded disposable database. Migration/child privacy controls create
only their own databases with the accepted ownership helper. Do not run acceptance
against application/production data or weaken a refusal to reuse occupied schemas.

```sh
uv lock --check
make lint-backend
make typecheck-backend
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests -q
git diff --check
```

The full backend invocation covers all newly collected schema tests and existing
PEI-011–021 backend regressions. Focused task commands give earlier diagnostics;
repeat beyond final acceptance only for actual changes/failures/unresolved concerns.
Use explicit independent commands if a preexisting nonstandard browser integration
file is run; do not combine a directory and its contained explicit file and mistake
pytest selection behavior for full-suite coverage.

## Completion boundary

PEI-022 is complete only when the approved persistence model and additive migration
pass authoritative PostgreSQL money, enum, stored-currency, relationship, history,
migration, privacy and sensitivity checks with the exact predecessor accounted for.
No TransactionAllocation, transaction service/API, entry UI or PEI-023+ work is
authorized. All seven design decisions are settled; approval of this implementation
plan and the predecessor execution gate remain prerequisites to writing code.
