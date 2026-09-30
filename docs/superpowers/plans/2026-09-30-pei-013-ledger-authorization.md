# PEI-013 Ledger Authorization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task, only after implementation is explicitly authorized. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Resolve verified external identity and current PostgreSQL membership into mandatory, immutable LedgerAccess for later ledger-scoped services.

**Architecture:** A shared synchronous resolver consumes PEI-011 identity and opens a fresh Session on PEI-012's existing engine. The core owns one short READ COMMITTED / READ ONLY transaction, establishes its settings before querying, and resolves subject and membership in one joined SELECT. Role dependency wrappers enforce their server-selected requirements on that request's immutable result; future business services own their transactions.

**Tech Stack:** Existing Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, psycopg 3, PostgreSQL 17, pytest, Ruff, and mypy. No dependency/configuration changes.

**Spec:** [Approved PEI-013 design](../specs/2026-09-30-pei-013-ledger-authorization-design.md), including §12's transaction-order clarification; [accepted ADR 0003](../../adr/0003-pei-013-authorization-diagnostics.md).

**Baseline:** Accepted PEI-012 at `c5afdbfdd6637f0b2a3df12bd7be5b59ae1c6400`.

**Status:** Approved for sequential implementation of Tasks 1–4. PEI-014+ remains unauthorized.

**Execution clarifications:** Successful LedgerAccess returns only after confirmed authorization transaction completion; transaction-end failure fails closed. `_get_ledger_access` is an internal shared resolver, not the public authorization API. Product handlers declare explicit `require_ledger_role(...)` dependencies and later services still enforce their minimum role.

## Global Constraints

- LedgerAccess contains only `user_id: UUID`, `ledger_id: UUID`, and `role: Literal["owner", "editor", "viewer"]`; frozen, strict, extra fields forbidden.
- Resolve only the exact verified subject from PEI-011. Email/name and client/JWT permission claims never select local identity or permission. Check the configured issuer before acquisition.
- Required role is an explicit server constant; ordering is `viewer < editor < owner`. A stored unknown role is an internal defect, never a default permission.
- Reject already-active or pending-write Sessions before beginning, checkout, flush, or SQL. Never commit/roll back a caller's existing transaction.
- Establish READ ONLY and transaction-local settings before any membership query or other ORM-generated SQL. Prove actual PostgreSQL characteristics, not configuration intent alone.
- Authorization transaction: READ COMMITTED, READ ONLY, UTC; lock timeout 5s, statement timeout 10s. Existing pool/connect timeouts remain 5s; no total-deadline claim or internal retry.
- Fresh authoritative primary-database query per authorization request; no membership cache, row lock, process Session, or shared mutable identity state. Request-local dependency reuse is allowed as specified.
- Revocation/downgrade committed before the SELECT is effective. Already-authorized in-flight requests may finish under their checked role.
- Missing/malformed/nonexistent/inaccessible/revoked/unprovisioned targets share 404; 403 requires established but insufficient membership. Retain PEI-011's 400/401/503 behavior.
- No provisioning or metadata writes during authorization. `/me` and its internal owner-constrained seeder retain their accepted behavior.
- Later service entries require LedgerAccess plus an explicitly matching ledger ID and their minimum role; every resource query uses the authorized ledger. This ticket adds no resource service/API.
- Privacy-safe fixed diagnostics only; no audit table/outbox, identity payloads, raw target IDs, request contents, SQL parameters, or exception representations in logs/errors.
- No migration, model change, product route, sharing flow, frontend work, generic repository/policy framework, new infrastructure, or PEI-014 reusable resource harness.
- Real PostgreSQL acceptance is mandatory. Reuse existing local `pei_*_test` URL/empty-schema guards and owned-row cleanup without weakening them. Each separate PostgreSQL pytest invocation needs a fresh empty database because fixture teardown leaves Alembic metadata. Skipped PostgreSQL cases are unmet acceptance.

## Review Focus

1. Session autobegin/pending state must be rejected without flushing or ending caller work; transaction setup must precede the first membership statement (Task 2).
2. READ ONLY/timeouts must end with the authorization transaction so the reused pool still supports `/me` writes (Task 2).
3. Request-local dependency reuse must not let a viewer requirement satisfy an owner requirement, or let unrelated users share context (Tasks 3–4).
4. Malformed targets must not bypass authentication, trigger reflected 422 input, or open a database connection; role denial must follow membership resolution (Task 3).
5. Shared database error classification must preserve PEI-012's distinction between acquisition failures, transient SQLSTATEs, and arbitrary statement defects (Tasks 1–3).

---

## File and interface map

| File | Responsibility |
|---|---|
| `backend/app/auth/ledger.py` | Role/LedgerAccess, typed failures, minimum-role comparison, read-only authorization transaction/query. |
| `backend/app/auth/ledger_http.py` | Dependency factory, path UUID policy, HTTP errors and diagnostics; no router/product endpoints. |
| `backend/app/db/errors.py` | Small shared availability predicate extracted from accepted provisioning behavior. |
| `backend/app/provisioning/service.py` | Import shared Role and availability predicate; preserve provisioning behavior and transaction setup. |
| `backend/app/auth/http.py`, `backend/app/main.py` | No-store for typed auth errors; registration of the new scoped authorization error handler. |
| `backend/tests/test_ledger_access.py` | Pure contract/role and Session-precondition tests. |
| `backend/tests/test_ledger_access_postgres.py` | Actual membership, transaction characteristics, lifecycle and read-only enforcement. |
| `backend/tests/test_ledger_access_http.py` | Test-local probe routes, real JWT verification, HTTP/privacy/service-boundary assertions. |
| `backend/tests/test_ledger_access_concurrency_postgres.py` | Deterministic revocation, role freshness, in-flight and separate-user tests. |

Reuse `backend/tests/conftest.py` fixtures without moving or widening their scope.
Small helpers shared by the two new HTTP-oriented test modules may live in
`test_ledger_access_http.py`, following the baseline's existing test-module reuse;
they must not become the PEI-014 resource harness.

## Task 1: Establish the access contract and shared availability policy

**Dependencies:** Accepted design/ADR and baseline identity/provisioning contracts.

**Files:**
- Create: `backend/app/auth/ledger.py`, `backend/app/db/errors.py`
- Create: `backend/tests/test_ledger_access.py`
- Modify: `backend/app/provisioning/service.py`, `backend/tests/test_provisioning_postgres.py`

**Interfaces:**
- `Role = Literal["owner", "editor", "viewer"]`; move the existing definition out of provisioning and import it there.
- `LedgerAccess(BaseModel)`: the three approved fields and strict/frozen/extra-forbid configuration.
- Plain exceptions `LedgerNotFound`, `InsufficientLedgerRole`, `LedgerAuthorizationUnavailable`; no private message/payload.
- `require_minimum_role(*, access: LedgerAccess, minimum_role: Role) -> None`.
- `database_unavailable(error: DBAPIError, *, during_acquisition: bool = False) -> bool` in `app.db.errors`; explicit acquisition context, no exception-string matching.

- [ ] **Step 1: Write contract and classification tests.**

  `test_ledger_access_is_immutable_and_strict` rejects string-coerced UUIDs,
  unknown roles, extra fields, and mutation; valid UUIDs/roles produce exactly
  the three fields. `test_minimum_role_matrix` parameterizes all nine pairs:

  ```python
  allowed = {
      ("viewer", "viewer"),
      ("editor", "viewer"), ("editor", "editor"),
      ("owner", "viewer"), ("owner", "editor"), ("owner", "owner"),
  }
  ```

  Other valid pairs raise `InsufficientLedgerRole`; an invalid required role
  raises a sanitized ValueError, including direct helper calls.
  Adapt the existing `test_sqlstate_classification_is_narrow` to import the shared
  predicate, retaining all accepted cases. Extend it for `57P02`, `53400`, and
  `25006` (read-only violation, **not** availability). Add cases proving a
  no-SQLSTATE psycopg OperationalError/InterfaceError is available only during
  acquisition or when the connection is confirmed invalidated. Arbitrary
  DBAPI/operational/integrity defects remain false. Keep existing provisioning
  acquisition tests unchanged except necessary imports.

- [ ] **Step 2: Run the focused tests and observe missing-contract failures.**

  Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_ledger_access.py backend/tests/test_provisioning_postgres.py::test_sqlstate_classification_is_narrow backend/tests/test_provisioning_postgres.py::test_acquisition_without_sqlstate_is_classified_narrowly -v`

  Expected red: missing new module/contract or missing intended behavior. These
  cases need no live database or provider; no network failure counts as red.

- [ ] **Step 3: Implement the contract and extract only the existing classification policy.**

  Use one fixed rank mapping and validate requirements rather than supplying
  defaults. Extract PEI-012's SQLSTATE/invalidated-connection predicate plus its
  acquisition-only no-SQLSTATE rule into the listed helper. Keep pool TimeoutError
  handling at acquisition call sites. Update provisioning imports/calls without
  changing its errors, SQL sequence, metadata, or concurrency policy. Do not
  introduce an exception hierarchy, capability registry, or compatibility shim
  for the old private predicate. No core-query stub is needed yet.

- [ ] **Step 4: Re-run the Step 2 command and verify the matrix/classifier.**

  Expected: all selected cases pass; no skipped database proof is claimed.
  Full provisioning regressions run with PostgreSQL in the later gates.

- [ ] **Step 5: Review and commit the coherent contracts change.**

  Suggested message: `feat(authz): define ledger access and minimum-role policy`.

## Task 2: Implement the authoritative read-only membership transaction

**Dependencies:** Task 1's types, failures, comparison and availability predicate.

**Files:**
- Modify: `backend/app/auth/ledger.py`, `backend/tests/test_ledger_access.py`
- Create: `backend/tests/test_ledger_access_postgres.py`

**Interface:** `require_ledger_access(*, identity: ExternalIdentity, ledger_id: UUID, minimum_role: Role, session: Session, trusted_issuer: str) -> LedgerAccess`.
Caller creates/closes Session; core rejects unsuitable state and owns only its
new authorization transaction. It returns no ORM entities or Session.

- [ ] **Step 1: Write precondition, query and PostgreSQL policy tests.**

  Pure tests: `test_issuer_and_role_guards_precede_acquisition` and
  `test_active_or_pending_session_is_rejected`. Cover explicit begin without
  SQL and pending insert; an active Session with no writes is still rejected.
  In the PostgreSQL module, extend the guard checks to dirty persistent objects,
  pending deletion and a failed transaction. Capture work since invocation:
  zero new checkout/SQL/flush/commit/rollback, original transaction/pending objects
  intact; cleanup belongs to the test caller. Do not mock away Session state.

  Against the existing runtime `provisioning_engine`, add:
  - `test_subject_membership_and_role_resolution`: exact local user/ledger/role,
    all nine role pairs, no membership/unknown subject/nonexistent ledger ->
    `LedgerNotFound`; shared email/name and case-distinct subjects stay separate.
  - `test_authorization_has_no_persistence_effects`: before/after snapshots of
    test-owned users/ledgers/memberships/categories and timestamps match for
    allow, not-found, and insufficient-role cases; metadata never refreshes.
  - `test_transaction_policy_precedes_membership_sql`: observe the actual
    connection at the first membership SELECT, using a test-local SQLAlchemy
    cursor event and a direct driver cursor for inspection without recursive
    ORM execution. Assert:

  ```text
  transaction_isolation = read committed
  transaction_read_only = on
  timezone = UTC
  lock_timeout = 5s
  statement_timeout = 10s
  ```

  Also observe application statement order: transaction mode, both timeout SETs,
  then the membership query; fail if ORM execution/flush precedes completion of
  setup. Engine connection/dialect initialization is distinct from ORM/application
  queries. Check actual PostgreSQL values even if captured SQL strings look right.
  - `test_read_only_is_enforced_by_postgres`: test-only injection attempts a
    synthetic permanent-table INSERT after setup, before the membership query;
    assert SQLSTATE `25006`, no returned context, and no inserted row from an
    independent observer. Never disable a database constraint to simulate this.
  - `test_transaction_settings_end_before_pool_reuse`: after allow, denial and
    exception, reuse the same physical connection (assert backend PID) and
    compare transaction mode/timeouts to their prior defaults. Then run accepted
    `/me` provisioning on that engine to prove writes remain possible.
  - `test_authorization_errors_fail_closed`: pool/acquisition failures, known
    transient statement/transaction-end failure -> typed unavailable; arbitrary
    statement defects/invalid stored role -> internal failure, never 404/403.
    Simulate impossible row corruption in a narrow test seam, not by changing
    schema constraints. Each owned transaction ends without returning context.

- [ ] **Step 2: Run the focused unit and PostgreSQL tests.**

  Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_ledger_access.py backend/tests/test_ledger_access_postgres.py -v`

  Supply `PEI_TEST_DATABASE_URL` for a fresh disposable local `pei_*_test`
  database. Missing core behavior is intended red; missing PostgreSQL is an unmet
  prerequisite, and skipped integration cases do not count as red/green evidence.

- [ ] **Step 3: Implement the guarded transaction and joined SELECT.**

  Before beginning, check issuer, required role, `session.in_transaction()` and
  `session.new`/`dirty`/`deleted`; use sanitized ValueError for caller defects.
  Enter `session.begin()`, acquire its Connection with narrowly classified
  acquisition errors, and use `Connection.exec_driver_sql` in this exact order:

  ```sql
  SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ ONLY;
  SET LOCAL lock_timeout = '5s';
  SET LOCAL statement_timeout = '10s';
  ```

  Only then execute the design §4 parameterized joined scalar-column SELECT
  through that Connection. This avoids ORM autoflush/entity state and returns
  only `(user_id, ledger_id, role)`. No preliminary user/ledger query or row lock.
  Validate the row, enforce the minimum role, and return LedgerAccess only after
  the context confirms transaction completion. No result raises `LedgerNotFound`.
  The caller retains Session closure; failed preconditions leave caller work alone.

  `SET TRANSACTION` affects only the current transaction and must precede data
  queries; use it instead of connection-wide defaults that could affect `/me`.
  See [PostgreSQL transaction characteristics](https://www.postgresql.org/docs/17/sql-set-transaction.html)
  and [SQLAlchemy driver SQL](https://docs.sqlalchemy.org/en/20/core/connections.html#sqlalchemy.engine.Connection.exec_driver_sql).

- [ ] **Step 4: Verify PostgreSQL behavior and accepted provisioning regressions.**

  Run the Step 2 command plus `backend/tests/test_provisioning_postgres.py` with
  the guarded database enabled. All PostgreSQL cases must execute. Confirm
  measured transaction characteristics, pool cleanup and unchanged provisioning
  outcomes; Session configuration or source-text checks alone are insufficient.

- [ ] **Step 5: Review and commit the database boundary.**

  Suggested message: `feat(authz): resolve ledger membership in read-only transactions`.

## Task 3: Wire the dependency, non-revealing errors and private diagnostics

**Dependencies:** Task 2 core and unchanged PEI-011 verified identity dependency.

**Files:**
- Create: `backend/app/auth/ledger_http.py`, `backend/tests/test_ledger_access_http.py`
- Modify: `backend/app/auth/http.py`, `backend/app/main.py`
- Modify: `backend/tests/test_auth_http.py` only for no-store assertions

**Interfaces:**
- `_get_ledger_access(request: Request, ledger_id: Annotated[str, Path()], identity: Annotated[ExternalIdentity, Depends(get_external_identity)]) -> LedgerAccess`: shared synchronous resolver, using core minimum `viewer` and owning Session closure.
- `require_ledger_role(minimum_role: Role) -> Callable[..., LedgerAccess]`: eagerly validates the requirement and creates a synchronous wrapper depending on the same `_get_ledger_access` callable, then calls `require_minimum_role`. FastAPI reuses the resolver only within a request, so multiple wrappers still cause one membership transaction.
- `LedgerAuthorizationHTTPError(HTTPException)` and async `ledger_authorization_error_response(request: Request, exc: Exception) -> JSONResponse` follow the existing scoped-error pattern.
- Test-local `add_ledger_probes(app: FastAPI) -> None` registers fixed viewer/editor/owner probes and a mixed-requirement probe. No production import or environment switch references it.

- [ ] **Step 1: Write HTTP, input and service-boundary tests.**

  Use real signing keys/verifier, fixed clock and MockTransport. Database-backed
  cases use committed test-owned rows and the real runtime engine.
  - `test_authentication_precedes_ledger_parsing_and_database`: missing/invalid/
    expired token -> 401; duplicate/malformed bearer -> 400; JWKS outage -> 503.
    Include bad ledger IDs. Assert exact existing challenges/body and zero
    checkout/service calls; these rejection cases run without PostgreSQL.
  - `test_uuid_policy_and_nonrevealing_not_found`: standard uppercase/lowercase
    UUID accepted; bad hex, whitespace, braces, URN, compact form, SQL-like text,
    oversized input -> 404 before checkout. Nil/unknown/foreign/revoked/
    unprovisioned targets share the exact `not_found` envelope. Unmatched path
    segments use ordinary router behavior, not a new global error policy.
  - `test_http_role_matrix_and_dependency_reuse`: all nine pairs; known member
    with insufficient role -> 403, non-member -> 404. A route requiring both
    viewer and owner still denies an editor. Count exactly one membership query
    and transaction for a request with multiple wrappers; the next request must
    execute a new query/transaction. No process cache is permitted.
  - `test_client_identity_and_role_fields_have_no_authority`: A token with B
    identifiers/role hints in query, body, headers and signed metadata still
    resolves A. B path remains 404. Tampered subject fails verification; valid
    provider `role=authenticated` never becomes a local role.
  - `test_unprovisioned_identity_requires_explicit_me`: the probe returns 404
    with no rows created; explicit `/me` then succeeds, and an owner probe for
    its returned ledger succeeds with the same token. Authorization never
    performs the provisioning or profile refresh itself.
  - `test_service_context_is_required_and_scoped`: a minimal test-local service
    requires access plus ledger ID, rejects missing/mismatched context before
    any query, and calls `require_minimum_role` before work. Viewer cannot enter
    its editor operation. Do not add an actual resource service or CRUD probe.
  - `test_authorization_error_mapping_and_privacy`: exact approved envelope,
    empty details, no-store on all failures; no challenge for 403/404/database
    503; `Retry-After: 1` only on authorization availability. Known availability
    -> 503, unexpected defects/issuer mismatch -> 500. Capture sentinels for
    token/subject/metadata/raw IDs/SQL parameters/URL/exception content and prove
    none appear in logs/errors. Denied checks emit one fixed diagnostic; allows
    emit none. Logging failure cannot cause an allow.
  - `test_probes_are_absent_from_production_routes_and_openapi`: a plain
    `create_app()` still exposes only baseline product/liveness routes plus
    framework documentation routes. Test probes retain Bearer OpenAPI metadata.

- [ ] **Step 2: Run focused HTTP tests and observe missing dependency/wiring failures.**

  Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_ledger_access_http.py backend/tests/test_auth_http.py -v`

  Valid authorization cases require real PostgreSQL; authentication/pre-parse
  rejection remains connection-free. Do not override the verifier to get green.

- [ ] **Step 3: Implement the adapter and scoped handlers.**

  Use raw path text to avoid reflected framework UUID errors. After PEI-011
  supplies identity, guard issuer and enforce the approved 36-character UUID
  policy; convert parse failures to `LedgerNotFound`. In `_get_ledger_access`,
  create/close one Session on `request.app.state.provisioning_engine`; call the
  core with startup `trusted_issuer` and minimum `viewer`. Each factory wrapper
  applies its captured role to that shared result before returning it. Keep
  Session closure inside the resolver. Do not add a Session
  dependency that can acquire before authentication or catch cancellation as 500.

  Map typed failures to the design §7 exact codes/messages. Emit fixed JSON
  diagnostics per §9/ADR 0003 with generated request ID and duration; never
  serialize context/exceptions. Resolver errors and wrapper role errors both
  use the same private mapping/diagnostic helper, without logging a denial twice.
  Register only the new typed error handler in `create_app`; create no router.
  Add no-store to the base typed auth error
  response; the existing `/me` wrapper may remain, with its behavior unchanged.
  Do not refactor the verifier, lifespan, engine names or unrelated handlers.

- [ ] **Step 4: Verify the HTTP boundary and accepted auth/provisioning behavior.**

  Run the Step 2 command plus `backend/tests/test_me_http.py` and
  `backend/tests/test_health.py` with PostgreSQL enabled. Expected: all cases
  execute, exact error/privacy assertions pass, `/me` contract remains stable,
  and liveness needs no database connection.

- [ ] **Step 5: Review and commit the reusable dependency.**

  Suggested message: `feat(authz): add ledger dependency and private denial responses`.

## Task 4: Prove revocation/concurrency and record acceptance

**Dependencies:** Tasks 1–3; actual PostgreSQL and two live application instances.

**Files:**
- Create: `backend/tests/test_ledger_access_concurrency_postgres.py`
- Create at implementation acceptance: `docs/validation/pei-013.md`
- Modify: `README.md`, PEI-013 section of `IMPLEMENTATION_PLAN.md`
- Modify earlier PEI-013 code/tests only if these checks expose an actual defect

**Interfaces:** Consume the core/factory and test-local probes above; reuse
baseline signing, guarded database and owned-row fixtures. Use stdlib threading
events/futures and separate connections; no production synchronization hooks.

- [ ] **Step 1: Write deterministic freshness and isolation tests.**

  | Test | Required order and result |
  |---|---|
  | `test_revocation_applies_next_request_in_both_apps` | Same signed token succeeds in both app instances. Independent membership DELETE commits. Next request in each app is 404 with zero handler calls; existing user/ledger/other memberships survive. Repeat without TTL wait, restart, token replacement or `/me`. |
  | `test_committed_role_changes_and_regrant_are_fresh` | Commit owner→viewer: read succeeds, editor/owner probes return 403. Commit editor, then owner, and verify the matrix. Delete/reinsert viewer and confirm no cached denial or stale owner role. |
  | `test_uncommitted_membership_change_is_not_revocation` | Hold DELETE or downgrade uncommitted while another connection authorizes using the committed role. Roll back and verify no change; repeat with COMMIT and verify the next query changes. |
  | `test_revocation_does_not_retroactively_cancel_authorized_request` | Test wrapper gates the first request after core transaction completion. Commit revocation and require a second request's 404 while the first remains held; release it and observe its permitted completion. No lock survives the authorization transaction. |
  | `test_different_users_do_not_share_authorization_state` | Gate A and require B to complete with B's context while A remains held. Interleave allowed/denied requests across both apps; compare exact local IDs, ledger IDs and roles. |
  | `test_actual_statement_timeout_fails_closed_and_recovers` | At the already-configured query boundary, assert production settings, shorten statement timeout locally for this test, then execute `SELECT pg_sleep(60)`. Observe real `57014`, 503/Retry-After 1, released transaction, unchanged rows, and successful retry. Sleep triggers cancellation, never proves overlap. |

  Prewarm each verifier in its app event loop without provisioning. Commit setup
  through separate connections. Use events/commit completion to establish order;
  never sleep and assume a request reached its gate. Use bounded waits and always
  release/join workers and close apps in `finally`, even after assertion failure.
  No pytest-xdist or concurrent migration/cleanup against the shared guarded
  schema. Observe fresh committed state through independent connections.

- [ ] **Step 2: Run these cases against real PostgreSQL.**

  Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_ledger_access_concurrency_postgres.py -v`

  Every case must execute. Correct earlier code may already pass; do not break
  it to manufacture red or weaken a deterministic gate to conceal a failure.

- [ ] **Step 3: Fix exposed defects and document the implemented boundary.**

  Keep approved transaction/role/error semantics. README documents usage,
  mandatory service context and ledger scoping, no provisioning inside the
  dependency, next-request revocation/in-flight limitation, and private errors.
  Link the approved design/plan/ADR from the PEI-013 ticket. Mark implementation
  complete only after the next step passes. Do not build future resource APIs,
  membership administration, or PEI-014 fixtures to demonstrate these rules.

- [ ] **Step 4: Run final acceptance gates and record measured evidence.**

  With `PEI_TEST_DATABASE_URL` set to a fresh guarded disposable database:

  ```sh
  uv lock --check
  make test-backend
  make lint-backend
  make typecheck-backend
  git diff --check
  ```

  Existing fixture teardown leaves Alembic metadata: each separate full pytest
  invocation needs a fresh empty test database, not automatic deletion of an
  occupied schema. Reuse the guarded fixture lifecycle within a single run.
  Record commands, interpreter/PostgreSQL versions, exact counts/skips, actual
  read-only/isolation/timeout observations, revocation results, migration head
  `20260930_0002`, and scope in `docs/validation/pei-013.md`. No tokens/private IDs
  or credentials belong in evidence. Default CI database skips are not acceptance.
  No dependency or migration changes are expected; no CI infrastructure change
  is needed. Repeat broad checks only for a new change/failure/unresolved concern.

- [ ] **Step 5: Review the baseline diff and commit verified evidence.**

  Compare to `c5afdbfdd6637f0b2a3df12bd7be5b59ae1c6400`. Confirm only the approved
  dependency/contracts, narrow shared predicate/imports, scoped error wiring,
  tests and supporting documentation changed. No test routes in production,
  product endpoint, schema change, audit table/outbox, or PEI-014+ work.
  Suggested message: `test(authz): prove revocation and tenant isolation`.

## Review and execution boundary

This plan is ready for user review. The design and ADR are approved; no design
decision requires reauthorization. No task checkbox is complete and no runtime,
migration or PostgreSQL test was executed while writing this document.

The current instruction explicitly withholds implementation authorization.
Execution method can be selected at that later handoff; sequential native
execution fits these four dependent tasks. The skill header does not authorize
agent delegation or coding now. Preserve the approved artifacts when isolating
the later implementation branch and stop after PEI-013 acceptance.
