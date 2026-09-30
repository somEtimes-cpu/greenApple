# PEI-012 `/me` Provisioning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn a verified external identity into one atomically provisioned local user, Personal ledger, owner membership, and default category set through `GET /api/v1/me`.

**Architecture:** A synchronous provisioning service owns one READ COMMITTED PostgreSQL transaction. A unique-subject insertion followed by a separate user-row lock serializes the no-membership decision; an internal ledger-scoped seeder uses a ledger lock and unique category expression index. The synchronous FastAPI handler consumes PEI-011's verified identity and returns validated, pre-serialized JSON only after commit.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, psycopg 3, Alembic, stdlib zoneinfo/threading, pinned tzdata, pytest, Ruff, mypy.

**Spec:** [Approved PEI-012 design](../specs/2026-09-30-pei-012-me-provisioning-design.md), including the 2026-09-30 approval clarifications in §12.

**Baseline:** Accepted PEI-011 at `552c8f8b9daa3dfcd5a53daedee0f34c2ebf0a1b`.

**Status:** Approved for sequential implementation of Tasks 1–5. The deployment timezone value remains a live-use configuration choice, not a blocker to tests with explicit synthetic settings.

**Execution clarification:** Classify SQLAlchemy pool-checkout `TimeoutError` and recognized connection-acquisition failures without SQLSTATE narrowly as `ProvisioningUnavailable`/503. A no-SQLSTATE psycopg connection error is availability only at acquisition, not arbitrary statement/commit `OperationalError` or `DBAPIError`. Integrity and programming defects remain 500. Deterministic tests must distinguish these paths. Production transaction-local values remain lock 5s / statement 10s; real PostgreSQL timeout tests may use shorter local values while separately asserting production settings. Preserve real SQLSTATE and fresh-observer rollback assertions.

## Global Constraints

- Implement PEI-012 only. The accepted category sequencing exception permits only the category table/model/migration, fixed definitions, and internal seeding required by provisioning.
- Add no category CRUD/UI/deactivation workflows, targets, ledger authorization dependency, transaction/payment/evidence APIs, frontend sessions, or other PEI-013+ behavior.
- Add no identity-schema marker, persistent audit table, outbox, provisioning table, new production infrastructure service, or application Dockerfile.
- Identity is the exact verified subject from PEI-011, with the accepted single configured issuer. Email/name are metadata and never identity keys. Never accept client-selected subject/user/ledger IDs.
- `ON CONFLICT (auth_subject) DO NOTHING`, then a **separate** user `FOR UPDATE`, then membership lookup, all within the same READ COMMITTED transaction. No unlocked SELECT-then-INSERT, one-statement CTE shortcut, or intermediate commit.
- Lock order: user, then ledger; seed-only calls lock one ledger and never acquire a user lock afterward. Lock only the ledger row in the ownership-constrained seed query.
- New ledger: name `Personal`, database-default currency `USD`, required validated `DEFAULT_LEDGER_TIMEZONE`; membership role `owner`.
- Existing membership prevents automatic Personal-ledger creation in PEI-012/V1 only. Future invitation/sharing must revisit personal-ledger identification if necessary; no marker is introduced here.
- Preserve the 21-row manifest in design §6 exactly, including one active system Unclassified with scope `both` and unique `(ledger_id, lower(name))` across directions and flags.
- Seed services never commit, overwrite category metadata, change existing IDs, reactivate rows, or remove extras. Preserve the approved §7 recovery rules.
- Update only supplied non-null changed email/name; preserve subject/IDs/creation timestamps; set user `updated_at` with the database statement timestamp. Membership ordering is `created_at ASC`, then ledger `id ASC`.
- Timeouts: transaction-local lock 5 seconds, statement 10 seconds; pool checkout 5 seconds, driver connection 5 seconds. No internal retry loop or claimed total request deadline.
- Match design §9 HTTP mapping and privacy rules. Prepare/validate JSON before commit; distinguish confirmed rollback from unknown COMMIT outcome.
- PostgreSQL tests are mandatory acceptance evidence, not optional substitutes with SQLite. Do not weaken the local `pei_*_test` URL or empty-schema safety guards.
- Keep real tokens, credentials, private receipts, and production data out of tests, logs, documentation, and Git. `.env.example` contains names only.

## Review Focus

1. Linux/minimal runtimes may have no IANA files even when a Mac does: prove pinned package data works with platform TZPATH disabled (Task 1).
2. Existing user/no membership must serialize even without a new-user insert race; ambiguous/shared state must not trigger guessed ownership or destructive repair (Tasks 3 and 5).
3. A failed COMMIT can be unconfirmed, and a cancelled HTTP caller may leave a synchronous worker running: preserve atomicity and retry behavior without claiming guaranteed rollback (Tasks 4 and 5).
4. Error details from SQLAlchemy/psycopg/Pydantic can contain subject, metadata, or credentials: test sanitized status/logging boundaries and SQL parameter hiding (Tasks 1 and 4).
5. Migration-head changes and session fixture reuse must preserve accepted schema safety tests and make real multi-connection tests possible without cleaning unknown data (Tasks 2 and 5).

---

## File and interface map

| File | Responsibility |
|---|---|
| `backend/app/provisioning/__init__.py` | Two shared typed failures: `ProvisioningStateConflict`, `ProvisioningUnavailable`. No package registry or service framework. |
| `backend/app/provisioning/settings.py` | Validated provisioning configuration, strict timezone validation, and synchronous engine construction. |
| `backend/app/models/category.py` | Engineering-spec Category mapping and structural constraints. |
| `backend/app/categories.py` | Fixed manifest and internal seed/compatibility checks. |
| `backend/app/provisioning/service.py` | Strict `/me` response models and atomic provisioning/recovery operation. |
| `backend/app/provisioning/http.py` | One router/handler, scoped error mapping, safe diagnostics, route-specific no-store handling. |
| `backend/app/main.py` | Lifespan configuration/engine ownership and router/error-handler registration. |

Tests are grouped by runtime settings, category schema/seeding, service behavior,
HTTP boundary, and PostgreSQL concurrency. Reuse the existing auth fixtures and
move the existing PostgreSQL safety guards/fixture into `backend/tests/conftest.py`
only as needed; do not introduce a general tenant test framework.

## Task 1: Establish validated runtime settings and reliable timezone data

**Dependencies:** None; read the accepted design and approval record first.

**Files:**
- Create: `backend/app/provisioning/__init__.py`
- Create: `backend/app/provisioning/settings.py`
- Create: `backend/tests/test_provisioning_settings.py`
- Create: `docs/adr/0002-pei-012-provisioning-scope.md`
- Modify: `backend/pyproject.toml`, `uv.lock`
- Modify: `IMPLEMENTATION_PLAN.md` within PEI-012 only

**Interfaces:**
- `ProvisioningSettings`: frozen strict Pydantic model, `database_url: SecretStr`, `default_ledger_timezone: str`; `from_environment() -> Self` reads only `DATABASE_URL` and `DEFAULT_LEDGER_TIMEZONE`.
- `validate_timezone(value: str) -> str`: retain the exact key after design §8 validation; configuration errors must not echo input.
- `make_engine(settings: ProvisioningSettings) -> Engine`: synchronous PostgreSQL/psycopg engine; READ COMMITTED, UTC connection timezone, `hide_parameters=True`, echo disabled, 5-second pool and connection timeouts; no eager connection.
- `ProvisioningStateConflict` and `ProvisioningUnavailable`: plain typed exceptions with no identity-bearing message/payload.

- [ ] **Step 1: Write runtime/configuration tests.**

  In `test_provisioning_settings.py`, define:
  - `test_required_provisioning_environment`: either missing required variable fails; explicit `America/Chicago` is retained, not inferred.
  - `test_invalid_default_timezone`: parameterize empty/blank/overlength, surrounding whitespace, unknown zone, absolute/traversal, `localtime`, and `posix/`/`right/` keys; all fail sanitized validation.
  - `test_missing_timezone_sources_fail_closed`: simulate absent platform and package data without uninstalling anything; configuration fails, not UTC fallback.
  - `test_engine_policy_is_lazy_and_private`: a synthetic URL constructs/disposes an engine without network; dialect is psycopg, pool timeout is 5, logging hides parameters, and invalid driver/backend/URL errors reveal no credential sentinel.
  - `test_packaged_timezone_data_without_platform_paths`: use a **fresh subprocess** of the backend interpreter with `PYTHONTZPATH=""`; assert:

  ```python
  assert "tzdata==2026.4" in metadata.requires("personal-expense-intelligence-backend")
  assert metadata.version("tzdata") == "2026.4"
  assert zoneinfo.TZPATH == ()
  assert "America/Chicago" in zoneinfo.available_timezones()
  chicago = zoneinfo.ZoneInfo("America/Chicago")
  assert datetime(2026, 1, 15, tzinfo=chicago).utcoffset() == timedelta(hours=-6)
  assert datetime(2026, 7, 15, tzinfo=chicago).utcoffset() == timedelta(hours=-5)
  ```

  This checks installed rule data rather than reusing an already-cached ZoneInfo
  object. No stdout contains environment values or private configuration.

- [ ] **Step 2: Run the new settings tests and observe the intended failure.**

  Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_provisioning_settings.py -v`

  Expected: missing provisioning module/runtime dependency or missing policy,
  not a live network failure accepted as the red condition.

- [ ] **Step 3: Implement the settings/engine boundary and install the locked timezone data as runtime data.**

  Implement the listed interfaces without adding new setting knobs. Store the
  URL as SecretStr, use Pydantic's `hide_input_in_errors=True`, and never format
  input in exceptions. Require the explicit
  `postgresql+psycopg` dialect and a usable database URL. Validate zone membership
  once at startup with `available_timezones()` and `ZoneInfo`; exclude the keys
  listed above and preserve valid strings exactly.

  Promote **`tzdata==2026.4`**, already resolved in the baseline `uv.lock`, to a
  direct backend runtime dependency and refresh the lockfile with `uv lock`.
  The baseline's dependency is otherwise Windows-conditional through psycopg;
  its presence in the lockfile alone does not install it on Mac/Linux. Do not
  update unrelated versions. Install with the existing frozen workspace command.

  Stdlib zoneinfo can use pinned package data when platform data is absent;
  `PYTHONTZPATH=""` proves this documented
  [package-data path](https://docs.python.org/3.12/library/zoneinfo.html#environment-configuration).
  This is a data-source mechanism, not a fallback choice of ledger timezone.

  Add the narrowly scoped accepted ADR recording the category sequencing
  exception, audit-table deferral and diagnostic limitation, and V1-only
  membership creation rule. Link the approved design/plan from PEI-012 in
  `IMPLEMENTATION_PLAN.md`; do not mark implementation complete.

- [ ] **Step 4: Run the focused tests and frozen dependency checks.**

  Run `uv lock --check`, then the Step 2 command. Repeat that command with
  `PYTHONTZPATH=""` in a fresh process. Expected: tests pass in both configurations;
  the packaged-data subprocess runs rather than skips. Record the selected
  backend interpreter and `tzdata` version. No application container exists at
  this baseline: prove the installed runtime path now and carry the same frozen
  dependency/check into any later container image; do not claim an unbuilt image
  was verified or build PEI-090 here.

- [ ] **Step 5: Commit only this coherent settings/data deliverable after review.**

  Suggested message: `feat(provisioning): validate runtime timezone and database settings`.

## Task 2: Add category persistence and duplicate-free internal seeding

**Dependencies:** Task 1's timezone/error contracts; accepted PEI-010 mappings.

**Files:**
- Create: `backend/app/models/category.py`
- Create: `backend/app/categories.py`
- Create: `backend/alembic/versions/20260930_0002_categories.py`
- Create: `backend/tests/test_categories.py`
- Create: `backend/tests/test_categories_postgres.py`
- Modify: `backend/app/models/__init__.py`
- Modify: `backend/tests/conftest.py`, `backend/tests/test_identity_postgres.py`, `backend/tests/test_migrations.py`

**Interfaces:**
- `Category`: typed mapping of design §6; exported from `app.models`.
- `DEFAULT_CATEGORIES`: immutable tuple of `(name, direction_scope, is_system, sort_order)` entries, exactly matching all 21 entries in design §6.
- `seed_default_categories(*, session: Session, user_id: UUID, ledger_id: UUID) -> int`: returns inserted-row count; owns no transaction and performs no commit.
- `check_default_categories(*, session: Session, user_id: UUID, ledger_id: UUID) -> None`: read-only owner-scoped complete/compatible-set validation; raises `ProvisioningStateConflict` on a missing/incompatible required row.
- Alembic revision `20260930_0002`, `down_revision="20260928_0001"`.
- Existing guarded `postgres_engine() -> Iterator[Engine]` fixture becomes shared with session scope; test cases own their transactions/committed cleanup.

- [ ] **Step 1: Write category/schema/seed tests.**

  `test_categories.py` checks the independent golden manifest transcribed from
  design §6, SQLite model persistence, required fields, and migration smoke.
  Do not use the production manifest itself as the only expected-data oracle.
  `test_categories_postgres.py` exercises:
  - `test_category_constraints_and_ledger_scoping`: exact fields/defaults/index;
    same lowercased name in one ledger rejected with SQLSTATE `23505`, including
    different direction or inactive flags; same name in another ledger allowed;
    invalid scope/null/FK rejected; timestamps aware.
  - `test_seed_repeat_preserves_ids_and_metadata`: counts and manifest match,
    repeat returns 0, IDs/timestamps/extra rows/order/allowed inactive flags remain.
  - `test_seed_partial_completion_and_conflict_rollback`: fill only missing
    rows; incompatible scope/system flag or inactive Unclassified raises typed
    conflict; transaction rollback removes any new inserts.
  - `test_seed_requires_resolved_owner`: unrelated/non-owner ID cannot seed a
    ledger, and the caller's transaction remains the only commit boundary.

  Core acceptance assertions include:

  ```python
  assert first_inserted == 21
  assert second_inserted == 0
  assert len(rows) == len({row.name.lower() for row in rows}) == 21
  assert unclassified.direction_scope == "both"
  assert unclassified.is_system is True and unclassified.is_active is True
  assert before_ids_and_timestamps == after_ids_and_timestamps
  ```

  Also add `test_category_upgrade_preserves_existing_identity_rows`: on the
  guarded test fixture only, require an empty categories table, downgrade the
  new category revision to PEI-010, commit a synthetic user/ledger/membership
  snapshot, upgrade to head, and assert all old fields/timestamps/IDs are
  identical and categories are not backfilled. Restore head in `finally` and
  remove only that case's owned synthetic rows. Run migration tests sequentially,
  never concurrently with request tests or against unknown schemas.

- [ ] **Step 2: Run the focused portable and PostgreSQL tests and verify intended failures.**

  Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_categories.py backend/tests/test_categories_postgres.py backend/tests/test_migrations.py -v`

  Supply `PEI_TEST_DATABASE_URL` from a fresh disposable local `pei_*_test`
  database. Missing PostgreSQL/missing modules are distinct; a skip is not proof
  of a failing or passing database constraint.

- [ ] **Step 3: Implement the minimum mapping, migration, and seed service.**

  Use checks `ck_categories_name_nonblank` (`length(trim(name)) > 0`) and
  `ck_categories_direction_scope`, and unique expression index
  `ux_categories_ledger_lower_name` on `(ledger_id, lower(name))`. Keep all
  other schema/defaults/flags exactly as design §6; no cascade, triggers,
  hierarchy, versions, or category API. Import Category into model metadata.

  Seeder: lock only the target ledger through the resolved owner's membership;
  batch-insert with PostgreSQL expression-index conflict inference and
  `DO NOTHING`; read/check in a separate statement. Use returned inserted IDs
  for the count. Reuse one compatibility check for the seed and read-only paths.

  Move the **existing** URL/empty-schema guards and fixture into conftest rather
  than copying them. Use one session-scoped migration lifecycle so later modules
  do not fail the empty-schema guard on the already-owned Alembic version table.
  Do not change guard acceptance or automatically clean occupied databases.
  Update accepted safety tests to include `categories` when moving/checking all
  tables and to expect head revision `20260930_0002`; preserve their refusal and
  data-preservation assertions. Test-owned schema teardown stays explicit.

- [ ] **Step 4: Run category tests and accepted schema regression tests against real PostgreSQL.**

  Run the Step 2 command plus `backend/tests/test_identity_models.py` and
  `backend/tests/test_identity_postgres.py`. Expected: portable smoke passes,
  authoritative PostgreSQL cases execute without skips, and the safety guards
  retain their original refusal behavior. Leave no test data for subsequent cases.

- [ ] **Step 5: Commit the reviewed schema/seed deliverable.**

  Suggested message: `feat(categories): add ledger-scoped provisioning seeds`.

## Task 3: Implement the atomic provisioning and recovery service

**Dependencies:** Tasks 1–2. This task adds no HTTP route yet.

**Files:**
- Create: `backend/app/provisioning/service.py`
- Create: `backend/tests/test_provisioning_postgres.py`

**Interfaces:**
- Strict frozen `MeUser`, `MeLedger`, and `MeResponse` Pydantic models, containing exactly design §3's public fields and nullable profile values; no identity/provisioning/category internals.
- `ProvisioningOutcome = Literal["created", "completed", "existing"]`.
- `provision_me(*, identity: ExternalIdentity, session: Session, settings: ProvisioningSettings, trusted_issuer: str) -> tuple[bytes, ProvisioningOutcome]`.
- The byte body is validated/serialized before commit; it is returned only after the transaction context confirms commit. Service consumes no Request, token, claims dict, or separately supplied subject.

- [ ] **Step 1: Write service tests using independent real commits and observer connections.**

  Define `test_first_and_repeat_provisioning` with explicit synthetic settings:

  ```python
  assert first_body == repeated_body
  assert (user_count, ledger_count, owner_count, category_count) == (1, 1, 1, 21)
  assert user.auth_subject == identity.subject
  assert ledger.name == "Personal" and ledger.base_currency == "USD"
  assert ledger.timezone == "America/Chicago"
  assert unchanged_profile_and_seed_timestamps
  ```

  Add named cases for:
  - `test_existing_user_without_memberships_is_completed`: retain local ID,
    subject and creation time; create one complete graph.
  - `test_private_owner_ledger_seed_recovery`: reuse a renamed sole-owned
    private ledger, currency/timezone and IDs; recover absent/subset seeds only.
  - `test_shared_or_ambiguous_owned_seed_recovery_is_refused`: complete layouts
    return ordered memberships; incomplete/incompatible owned layouts raise
    conflict and write nothing.
  - `test_existing_nonowner_memberships_prevent_creation_in_v1`: return actual
    editor/viewer roles without seeding, promotion or new ledger. This test pins
    V1 behavior, not a future sharing invariant.
  - `test_metadata_changes_never_remap_identity`: supplied changed metadata
    updates only those fields; missing metadata preserves values; shared email
    and case-distinct subjects do not merge; unchanged values do not update time.
  - `test_stored_timezone_currency_and_order`: preserve valid existing zones/
    currencies; configuration changes affect only new ledgers; invalid stored
    values raise conflict; tied membership timestamps sort by ledger UUID.
  - `test_orphan_is_not_adopted_and_duplicates_are_not_repaired`: no name-based
    lookup/adoption or destructive repair; valid multiple memberships survive.
  - `test_dangling_membership_read_is_not_treated_as_empty`: simulate the
    otherwise FK-forbidden missing joined ledger result and assert conflict.
  - `test_issuer_guard_performs_no_sql`: an internal identity/configuration
    issuer mismatch fails before session SQL, not an alternate trust path.

  Parameterize `test_each_provisioning_failure_rolls_back` for errors after user,
  ledger, membership, category insertion/validation, metadata update and JSON
  preparation. Patch narrow test boundaries/SQL execution, not production pause
  hooks. A fresh observer sees no new failed graph, or unchanged pre-existing
  state; a healthy retry yields exactly one complete graph. Schema fixtures and
  cases delete only their own synthetic committed rows in FK order.

- [ ] **Step 2: Run the service tests against the guarded migrated PostgreSQL database.**

  Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_provisioning_postgres.py -v`

  Expected red: missing service/required behavior. Record missing PostgreSQL as
  an unmet prerequisite, never replace this suite with SQLite.

- [ ] **Step 3: Implement the service exactly along design §§4–9.**

  Own `session.begin()` on a fresh session, with transaction-local timeouts.
  Use the design §5 SQL order, resolving only the exact verified subject. Read
  memberships only after acquiring the user lock. Detect dangling joins rather
  than hiding them with a no-membership branch. Follow the state table; use
  `check_default_categories` for ambiguous/shared owned ledgers and the seeder
  only for new or safely recoverable private workspaces.

  Metadata updates are conditional and use `statement_timestamp()`. Order the
  response as approved, validate the public models, and encode JSON bytes before
  leaving the transaction. Return `created` for newly established local user,
  `completed` for an existing user whose missing graph/seeds were completed,
  otherwise `existing`. These outcomes are logging-only and not response fields.

  Raise typed conflicts; translate only known database availability exceptions
  to `ProvisioningUnavailable`. Known SQLSTATEs include `55P03`, `57014`,
  `40P01`, `40001`, connection class `08`, and server/connection capacity
  failures. Do not turn arbitrary integrity/SQL defects into successful
  idempotency or availability. The HTTP task sanitizes unexpected failures.

- [ ] **Step 4: Run the service and category regression tests.**

  Run the Step 2 command with `backend/tests/test_categories_postgres.py` and
  `backend/tests/test_provisioning_settings.py`. Expected: actual PostgreSQL
  service cases pass, snapshots prove rollback/preservation, and session
  isolation/timezone/timeouts queried from PostgreSQL match the fixed policy.
  Service test sessions must use `make_engine` with the guarded test URL; the
  migration fixture's plain engine is not proof of production connection policy.

- [ ] **Step 5: Commit the reviewed atomic service.**

  Suggested message: `feat(provisioning): provision local identity graph atomically`.

## Task 4: Wire authenticated `/me`, private errors, and runtime startup

**Dependencies:** Task 3; PEI-011's existing auth dependency and handler.

**Files:**
- Create: `backend/app/provisioning/http.py`
- Create: `backend/tests/test_me_http.py`
- Modify: `backend/app/main.py`, `backend/tests/conftest.py`, `backend/tests/test_health.py`, `backend/tests/test_auth_http.py`
- Modify: `.env.example`, `README.md`, `.github/workflows/ci.yml`

**Interfaces:**
- `router: APIRouter`: only `GET /api/v1/me`, documented with `response_model=MeResponse` and the accepted Bearer scheme.
- `me(request: Request, identity: Annotated[ExternalIdentity, Depends(get_external_identity)]) -> Response`: synchronous handler; creates a fresh Session only after auth, passes trusted startup issuer/settings, returns the prepared JSON bytes with no-store.
- `ProvisioningHTTPError(HTTPException)` and async `provisioning_error_response(request: Request, exc: Exception) -> JSONResponse`: scoped provisioning envelope/status/no-store handling.
- Async `me_auth_error_response(request: Request, exc: Exception) -> JSONResponse`: delegate to the accepted auth handler and add no-store only on `/api/v1/me`.
- Extend `create_app` with optional `provisioning_settings: ProvisioningSettings | None = None`; preserve its existing arguments. Store the validated settings, engine and configured trusted issuer on application state; never obtain configuration by inspecting a vendor-specific verifier.

- [ ] **Step 1: Write authenticated HTTP/startup/privacy tests.**

  Use existing synthetic signing keys, frozen JWT clock and MockTransport;
  signature verification remains real. Define:
  - `test_me_first_repeat_contract`: 200 for both calls; exact public response
    keys/IDs/roles/metadata/order, no hidden identity fields, `Cache-Control:
    no-store`, and no response before commit.
  - `test_me_bad_auth_never_opens_database`: missing/wrong-scheme, malformed/
    duplicate, invalid signature/issuer/audience/expiry, and query/cookie-only
    credentials preserve PEI-011's status/envelope/challenge with zero checkout/
    provisioning SQL. Provider unavailable remains 503, not reauthentication.
  - `test_me_client_identifiers_and_profile_claims_are_ignored`: valid A token
    with B subject/user/ledger IDs in query, headers, GET JSON body and signed
    user_metadata still returns/provisions A only; tampering actual sub fails.
  - `test_me_member_list_is_scoped`: legitimate stored roles/memberships return,
    unrelated ledgers never appear; no role elevation or resource APIs added.
  - `test_me_conflict_and_availability_errors`: 409 conflict, 503 unavailable
    with Retry-After 1, unexpected constraint/response/issuer defect 500; empty
    details, no Bearer challenge on provisioning errors, no-store on all.
  - `test_me_commit_outcome_unknown_is_retryable`: inject a failure before
    actual commit, and separately commit then raise a synthetic connection
    failure. Both return 503; observer sees zero or one **complete** graph as
    appropriate; retry returns one complete graph, never compensating deletion.
  - `test_me_errors_and_success_logs_are_private`: capture subject/email/name/
    token/credential/SQL-parameter/validation sentinels; none appear in logs or
    error bodies. Success creation event only after confirmed commit, not twice
    on repeats, and never after a known rollback or unconfirmed commit.
  - `test_startup_is_lazy_and_closes_engine`: valid synthetic settings permit
    liveness with database/provider unreachable; invalid config fails sanitized
    initialization; owned engine/cache/client close at lifespan exit.

  Provide explicit synthetic provisioning settings for existing auth/liveness
  tests so they remain connection-free. A test-only autouse environment fixture
  may supply the two valid required names; missing-setting tests explicitly clear
  them. Do not introduce a production bypass/default or mask auth-startup tests.

- [ ] **Step 2: Run the focused HTTP tests and observe missing route/wiring failures.**

  Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_me_http.py backend/tests/test_auth_http.py backend/tests/test_health.py -v`

  Valid provisioning cases use the real PostgreSQL fixture; auth rejection and
  liveness checks must still execute without a database connection.

- [ ] **Step 3: Implement the route/lifespan/error wiring and minimal operations documentation.**

  Reuse `get_external_identity` unchanged. Synchronous handlers run blocking
  database work in FastAPI's documented
  [worker thread pool](https://fastapi.tiangolo.com/async/#path-operation-functions).
  Do not create a database dependency that can run before identity verification.
  Return a prebuilt Response so post-commit response-model validation cannot
  become a second persistence boundary; service validation and OpenAPI retain
  the typed response contract. Ignore unsupported client inputs, never parse
  credentials or identifiers outside the accepted auth dependency.

  Initialize settings/engine once per lifespan without connecting, and close the
  engine on every shutdown/error path. Keep liveness public and process-local.
  Preserve existing auth/cache cleanup and error behavior; the wrapper's only
  auth change is no-store for `/me`. Emit fixed JSON diagnostics, never exception
  repr/stack/local variables. Post-commit diagnostics are not durable auditing.

  Add `DEFAULT_LEDGER_TIMEZONE=` to `.env.example` with no value. README documents
  required database/default-zone config, the pinned package-data check, migration
  prerequisite, no-membership V1 limitation, `/me` contract, private failure/
  retry behavior, and authoritative PostgreSQL validation. Remove the stale
  claim that no product endpoint is protected; do not expand into login/sharing.

  Update only CI boot configuration to supply an explicit synthetic psycopg URL
  and test timezone, and add the Task 1 settings test run with `PYTHONTZPATH=""`.
  No database access is required for boot liveness. This is not a new deployment
  pipeline or production service; the full PostgreSQL acceptance run remains
  explicitly required in Task 5 even where default CI skips database tests.

- [ ] **Step 4: Run focused HTTP plus all accepted verifier/liveness regression tests.**

  Run the Step 2 command and the remaining `backend/tests/test_auth_*.py`
  modules via `make test-backend` with the guarded PostgreSQL URL exported.
  Expected: the trusted route and all original auth behavior pass; database
  outages do not alter bad-token outcomes or liveness; success/failed-commit
  diagnostics remain private.

- [ ] **Step 5: Commit the reviewed authenticated boundary.**

  Suggested message: `feat(api): expose authenticated me provisioning boundary`.

## Task 5: Prove PostgreSQL concurrency and complete acceptance verification

**Dependencies:** Tasks 1–4; an empty disposable real PostgreSQL 17 database.

**Files:**
- Create: `backend/tests/test_provisioning_concurrency_postgres.py`
- Create: `docs/validation/pei-012.md`
- Modify earlier PEI-012 files only if these tests expose a concrete defect

**Interfaces:** Consume `provision_me`, `seed_default_categories`, `create_app`,
the real PEI-011 verifier, and the guarded shared PostgreSQL fixture. Coordination
is test-only stdlib events/barriers plus PostgreSQL activity observations; no
production hooks or shared application mutex.

- [ ] **Step 1: Write deterministic contention, isolation, and failure tests.**

  Define these cases and their exact gates/assertions:

  | Test | Gate and proof |
  |---|---|
  | `test_twenty_first_login_requests_converge_across_apps` | Two live app/engine instances, 20 independent request connections and an observer. Prewarm each real verifier in its application event loop without calling `/me`. Suspend the leader during seed work after its user lock and uncommitted ledger/membership writes. Require all 19 followers to reach actual PostgreSQL lock waits before releasing it. |
  | `test_twenty_existing_user_requests_converge` | Commit only the user first; repeat the same 20-request gate. This proves FOR UPDATE handles an existing user, not merely unique-insert contention. |
  | `test_failed_leader_rolls_back_and_waiter_completes` | Leader writes some seed rows then fails while followers wait. A follower completes; observer sees one complete graph, no leader residue, and expected HTTP error for the leader. |
  | `test_partial_graph_is_invisible_before_commit` | Observer sees no leader-owned new rows while gated, then all four resource types after commit. |
  | `test_different_subject_commits_while_first_is_blocked` | Hold A's transaction, require B's 200/committed graph while A remains held, then release A. Distinct IDs/FKs, shared email/names allowed, A failure does not affect B. |
  | `test_twenty_seed_calls_are_duplicate_free` | Same owner/ledger, 20 separate seed transactions. Gate one after its ledger lock; observe competing PostgreSQL waits; release and verify same 21 IDs/keys. Repeat with a rollback leader. |
  | `test_case_insensitive_category_index_arbitrates_concurrent_insert` | Two real competing raw inserts differing only in case; unique index permits one committed key in that ledger. Same names in a second ledger remain allowed. |
  | `test_concurrent_metadata_follows_user_lock_order` | Gate the first writer, supply different non-null profile values from a second verified request, release in controlled order; last lock-holder supplies final metadata, identity/graph IDs unchanged. |
  | `test_real_statement_timeout_rolls_back` | After known uncommitted provisioning writes, inject test-only `SELECT pg_sleep(60)` through the request's Session. The actual 10-second statement timeout must produce SQLSTATE `57014`, HTTP 503, and confirmed rollback visible to a fresh observer. This sleep forces a cancellable statement; it does not establish request overlap. No competing lock or Python exception stub substitutes for this case. |
  | `test_real_lock_timeout_is_retryable_and_atomic` | Hold the competing user/ledger lock and use actual production timeout policy; request receives 503/no partial writes, then succeeds after release. No timing-based assumption establishes contention. |
  | `test_http_cancellation_cannot_leave_partial_graph` | Gate a synchronous worker, cancel/abandon its caller, release/join the worker, and retry. Do not expect caller cancellation to interrupt that worker; assert one complete graph or confirmed rollback, never a partial graph. |

  Match request backend PIDs/test labels with `pg_stat_activity` and
  `pg_blocking_pids`; accept blocker chains, not only direct leader blockers.
  Condition-based bounded observation determines overlap. No sleep-and-assume
  race tests. Give gated tests enough test-only pool capacity and bounded lock/
  statement timeouts to observe all waiters before releasing the leader. Patch
  the transaction-local timeout statements in the test harness if needed; add
  no production setting or pause hook. Test the unchanged production timeout
  values separately in the two timeout cases above. Release gates and join/clean up all
  workers/apps before fixture teardown, including failed assertions. Do not run
  pytest-xdist against this one guarded schema.

  Fresh-observer acceptance for the two 20-success cases:

  ```python
  assert len(responses) == 20
  assert all(response.status_code == 200 for response in responses)
  assert len({response.content for response in responses}) == 1
  assert (users_for_subject, new_ledgers, owner_memberships, categories) == (1, 1, 1, 21)
  assert distinct_lower_category_names == 21
  assert shared_unclassified_count == 1
  ```

- [ ] **Step 2: Run concurrency tests against real PostgreSQL and inspect observations.**

  Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_provisioning_concurrency_postgres.py -v`

  All database cases must execute. A missing test, false contention assertion,
  timeout, differing result/count, or lack of PostgreSQL is unmet acceptance.
  Tests may already pass correct earlier code; do not intentionally break it
  just to manufacture a red result.

- [ ] **Step 3: Fix only actual defects exposed by those tests.**

  Keep the approved locking/state/response policies. Never replace a failing
  deterministic gate with arbitrary sleeps, fake signature verification,
  SQLite concurrency, or weakened counts. A required design change must be
  recorded/reviewed rather than silently relaxing the approved contract.

- [ ] **Step 4: Run the full acceptance gates once fixes are complete.**

  With `PEI_TEST_DATABASE_URL` set to the guarded disposable database, run:

  ```sh
  uv lock --check
  make test-backend
  make lint-backend
  make typecheck-backend
  PYTHONTZPATH="" uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_provisioning_settings.py -v
  ```

  The full backend run covers portable migrations, real PostgreSQL migrations/
  constraints/service/concurrency, and all accepted auth regressions. Do not
  broaden/repeat runs without a new failure, change, or unresolved concern.
  Record exact commands, interpreter/database/tzdata versions, counts/skips,
  migration head, and the scope diff in `docs/validation/pei-012.md`; no secrets
  or synthetic-token contents. Any skipped PostgreSQL case leaves acceptance
  incomplete even if CI's default unit checks are green.

- [ ] **Step 5: Review the final ticket diff and commit verified evidence.**

  Compare against the accepted PEI-011 commit; inspect for identity-schema
  changes, unapproved endpoints/resources, secrets, broad dependency upgrades,
  or production data mutations. Expected additions are only the approved
  provisioning boundary, minimum categories, configuration/runtime data,
  tests and narrowly supporting documentation/CI boot settings.
  Suggested message: `test(provisioning): prove postgres convergence and rollback`.
  Stop after reporting PEI-012's verified implementation; do not begin PEI-013.

## Review and execution boundary

The user authorized sequential implementation of Tasks 1–5 after approving
this plan. No PEI-013+ implementation is authorized.

The tasks depend on the same service/seed/HTTP contracts; sequential native
execution is a reasonable default when implementation is authorized. The header
does not authorize spawning agents now. Confirm execution method at that later
handoff, preserve the approved design and plan when isolating a PEI-012 branch,
and record any actual ADR-worthy deviation. The category sequencing exception
and audit-table deferral remain approved; no PEI-013+ work is included.
