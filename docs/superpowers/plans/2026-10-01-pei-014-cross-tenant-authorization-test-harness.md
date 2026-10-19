# PEI-014 Cross-Tenant Authorization Test Harness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task, only after implementation is explicitly authorized. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Provide trustworthy, reusable PostgreSQL fixtures and real-auth HTTP assertions for future ledger-scoped isolation tests.

**Architecture:** Function-scoped scenarios track exact keys of rows they create and commit setup explicitly. Test-created apps use the unchanged PEI-011 verifier and PEI-013 membership boundary; small assertions inspect actual responses without calculating permissions. Existing Category rows provide a test-local SQL-scoping sensitivity witness, with no new product model or API.

**Tech Stack:** Existing Python 3.12, SQLAlchemy 2, PostgreSQL 17, FastAPI/TestClient, httpx MockTransport, PyJWT/cryptography, pytest, Ruff, and strict mypy. No new dependencies.

**Spec:** [Approved PEI-014 design](../specs/2026-10-01-pei-014-cross-tenant-authorization-test-harness-design.md), including §15's success-caching clarification.

**Baseline:** Accepted PEI-013 at `503661a8cc5e05c7013a0628d27130fb57260d96`.

**Status:** Approved and implemented on 2026-10-01. Tasks 1–4 executed sequentially; PostgreSQL verification, Ruff and strict mypy passed. Review corrections are validated and awaiting renewed acceptance. No design decisions remain open. See [validation](../../validation/pei-014.md).

**Implementation clarification:** `assert_no_foreign_ids` normalizes UUID-like whole JSON scalars before comparison. It does not scan arbitrary string substrings; resource-specific URLs and embedded identifiers remain the resource ticket's responsibility. The user selected a dedicated branch in the current workspace.

## Global Constraints

- Change tests and documentation only. No production authorization, app, model, migration, dependency, configuration, infrastructure, or product API changes. PEI-015+ remains excluded.
- Preserve verified subject → fresh PostgreSQL membership → immutable LedgerAccess → explicit minimum role. No auth overrides, injected LedgerAccess, mocked successful membership results, or membership cache in acceptance tests.
- Preserve PEI-013's READ COMMITTED / READ ONLY transaction, transaction-local settings, Session preconditions, next-request revocation, and in-flight limitation. Do not strengthen or reimplement this policy.
- Direct committed setup is the default. Only the explicitly invoked `commit_personal_via_me` helper provisions through real `/me`.
- Each scenario owns exact creation keys, never all ledgers reachable from its users. Cleanup deletes registered categories, exact membership pairs, ledgers, then users; unexpected unowned references fail and roll back cleanup.
- Keep existing URL/empty-schema guards, migration lifecycle, `owned_rows`, and accepted PEI-010–013 tests unchanged. Do not combine the old `owned_rows` cleanup with new scenario-owned rows.
- No generic resource DSL, policy engine, repository protocol, table reflection/deletion framework, RLS, audit table/outbox, or parallel-worker database allocator.
- Generic success assertions impose **no Cache-Control policy**. Probe callers explicitly assert `no-store`; `/me` retains its approved policy. Future success caching tests follow their resource/global approved specification. Error `no-store` remains mandatory.
- Preserve 400 malformed auth, 401 missing/invalid auth, identical private 404 targets, known-insufficient-member 403, and existing 503 availability mappings/challenges. Never compare timing as an isolation requirement.
- Use synthetic non-UUID subjects, generated entity UUIDs, colliding display metadata, locally signed tokens, and mocked JWKS transport. No secrets, raw subjects/tokens/IDs, SQL parameters, or request dumps in committed evidence.
- Use explicit commits, events/barriers, independent observers, bounded waits, and cleanup in `finally`. No sleep-based overlap claims.
- Every applicable future resource must supply its own §10 isolation proofs. Harness acceptance does not cover APIs that do not yet exist.
- Authoritative acceptance requires real PostgreSQL with zero skips and no required xfails, plus backend unit/lint/type checks.

## Review Focus

1. A duplicate INSERT or a membership in a borrowed ledger must not transfer cleanup ownership; unowned FK children must roll back the entire cleanup (Task 1).
2. Uncommitted setup must remain invisible to independent connections; commit helpers must return only after commit, with no shared Session/identity map (Tasks 1 and 4).
3. `/me` may commit before a response failure: reconcile only a reserved fresh subject, reject ambiguous graphs, and never turn a failed request into success (Task 3).
4. A generic success assertion must accept differing or absent cache headers; explicit probe/error assertions must still reject missing required no-store (Task 2).
5. A 200 can contain another tenant's data: literal role expectations and a deliberately unscoped test-local SQL query must expose the defect without weakening production authorization (Tasks 2 and 4).

---

## File map and execution rules

| File | Responsibility |
|---|---|
| Create `backend/tests/tenant_support.py` | Small records, scenario/factories/cleanup, `/me` setup, path/header/verification helpers, and response/ID/privacy assertions. |
| Modify `backend/tests/conftest.py` | Add function-scoped scenario, signed-token, and client factory fixtures; reuse existing settings/engines/signing fixtures unchanged. |
| Create `backend/tests/test_tenant_support.py` | Pure record, path, assertion, sensitivity-of-assertion, and caching-contract tests. |
| Create `backend/tests/test_tenant_harness_postgres.py` | Direct factories, commit visibility, ownership, exact cleanup, and constraint tests. |
| Create `backend/tests/test_tenant_harness_http.py` | Real-JWT probes, isolation/roles/privacy, `/me`, freshness, and SQL sensitivity acceptance. Test-local routes stay here. |
| Create `docs/testing/tenant-isolation.md` | Short author example and mandatory per-resource checklist. |
| Create `docs/validation/pei-014.md` | Actual sanitized validation evidence after implementation. |
| Modify `CODEX_START_HERE.md`, PEI-014 in `IMPLEMENTATION_PLAN.md` | Link the author guide and completed ticket artifacts after validation. Do not alter other ticket scope. |

Avoid support-module imports of `conftest` at runtime: keep signing/client fixture
closures in `conftest`, where SigningKey already exists. The support module must
not import test-case modules. Harness HTTP tests may reuse
`test_ledger_access_http.add_ledger_probes`, following existing test-module reuse.
Do not move accepted probes or rewrite old tests just to adopt the new harness.

For **every** PostgreSQL pytest invocation below, first provision a fresh empty,
locally owned `pei_*_test` database and set `PEI_TEST_DATABASE_URL` using the
accepted disposable-database workflow in [PEI-013 validation](../../validation/pei-013.md).
Do not reuse an invocation's database after Alembic teardown, truncate unknown
state, print its URL, or weaken guards. A setup failure/skip is not the intended
red test. No database provisioning is performed during this planning turn.

Each task's red/green cycle uses its focused command. Only broaden at the final
acceptance step or when a new failure warrants it. Suggested commits below are
future execution steps, not instructions to commit this plan now.

## Task 1: Establish scenario factories and exact cleanup ownership

**Files:** Create `tenant_support.py`, `test_tenant_support.py`, and
`test_tenant_harness_postgres.py`; add `tenant_scenario` to `conftest.py`.

**Interfaces:**

- Frozen dataclasses `Tenant(subject: str, user_id: UUID, ledger_id: UUID)` and
  `TenantPair(a: Tenant, b: Tenant, shared_ledger_id: UUID | None)`; suppress
  identity-bearing automatic repr output. No role/token/context/Session fields.
- `TenantScenario(engine: Engine)` holds the existing guarded runtime engine,
  private exact-key sets, and a fresh synthetic namespace; construction inserts
  nothing. It is lifecycle bookkeeping, not an authorization context.
- `tenant_scenario()` returns a context manager yielding a new TenantScenario
  and invoking `cleanup()` in `finally`; each call creates independent state.
- `commit_pair(*, shared_roles: tuple[Role, Role] | None = None,
  email: str | None = "same@example.invalid", display_name: str | None = "Same",
  ledger_name: str = "Personal") -> TenantPair`.
- `insert_user(connection: Connection, *, subject: str, email: str | None = None,
  display_name: str | None = None) -> UUID`.
- `insert_ledger(connection: Connection, *, name: str = "Personal",
  timezone: str = "UTC", base_currency: str = "USD") -> UUID`.
- `insert_membership(connection: Connection, *, user_id: UUID,
  ledger_id: UUID, role: Role) -> None`.
- `insert_category(connection: Connection, *, ledger_id: UUID, name: str,
  direction_scope: Literal["outflow", "inflow", "both"], is_active: bool = True,
  is_system: bool = False, sort_order: int = 0) -> UUID`.
- `commit_role_change(*, user_id: UUID, ledger_id: UUID, role: Role) -> None`;
  `commit_membership_removal(*, user_id: UUID, ledger_id: UUID) -> None`.
- `cleanup() -> None`: one committed, FK-ordered deletion of exact registered
  keys; retain the registry if cleanup fails. An explicit test-controlled retry
  after fixing its own FK reference is allowed; no automatic retry.

All methods above belong to TenantScenario except the fixture factory. Reuse
production `Role` as a type, not as a source of expected permission outcomes.

- [x] **Step 1: Write failing record/factory/ownership tests.**

  Pure test `test_tenant_records_are_immutable_and_not_permissions` checks fields,
  frozen assignment, and absence of sensitive repr contents.
  PostgreSQL cases:

  - `test_commit_pair_is_distinct_despite_matching_metadata`: distinct A/B IDs
    and non-UUID subjects, equal email/name/ledger names, owner on each initial
    ledger, no categories, and no S unless requested. A separate connection sees
    all rows when `commit_pair` returns.
  - `test_shared_memberships_are_explicit`: S has exactly the supplied A/B roles;
    initial memberships remain owner. Parameterize valid role combinations.
  - `test_insert_helpers_do_not_commit`: inside one explicit setup transaction,
    its connection sees inserted rows while an independent observer sees none;
    commit exposes them, rollback exposes none. No helper ends the transaction.
  - `test_factories_use_real_constraints`: same category name across ledgers is
    allowed; a case variant within one ledger raises IntegrityError. Check
    scope/flags/order/timestamps and valid FKs, without reproducing all PEI-012
    migration tests.
  - `test_borrowed_ledger_survives_cleanup`: keep scenario B outside scenario A's
    context, insert A's owned user's membership in B's ledger, close A, then
    inspect exact B rows and borrowed-membership absence. B's categories survive.
  - `test_failed_insert_does_not_adopt_existing_membership`: deliberately attempt
    a duplicate pair owned by another test setup; its successful owner retains
    the row. Clean the test-owned extra pair explicitly before parent teardown.
  - `test_cleanup_rolls_back_on_unowned_child`: manually create and separately
    own one category referencing a scenario ledger. `cleanup()` raises an FK
    failure and an observer confirms earlier owned deletions rolled back. Remove
    that exact extra row in `finally`, then normal scenario cleanup succeeds.
  - `test_partial_setup_and_missing_rows_cleanup`: raise after an earlier committed
    insert, roll back another insert batch, and delete an owned membership before
    teardown; only existing owned rows disappear. A second scenario is untouched.
  - `test_membership_mutations_target_one_owned_pair`: rowcount one, committed
    role/delete visibility, unaffected S/other memberships; unknown/unowned or
    already-removed pairs fail without upsert or collateral writes.

- [x] **Step 2: Run the focused tests and observe the intended missing-interface failure.**

  Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_tenant_support.py backend/tests/test_tenant_harness_postgres.py -v`

- [x] **Step 3: Implement the minimal scenario and fixture.**

  Use bound SQLAlchemy inserts against existing models, new UUIDs, and normal
  `engine.begin()` contexts. `insert_*` requires an active caller transaction on
  the scenario engine and never commits. Register keys after a successful insert
  but before commit; a failed duplicate insert cannot claim an existing key.
  Track provisional registrations by transaction/savepoint and discard them
  after confirmed rollback. Savepoint release merges registrations into its
  enclosing scope; later enclosing rollback still discards them. Rolled-back
  keys are not harmless because another scenario can reuse them. Active or
  uncertain setup outcomes must block cleanup/membership changes. Detach the
  scenario's test-only event listeners even if final cleanup fails.

  Each `commit_pair` call generates new subjects such as a synthetic namespace
  plus a fresh pair identifier and A/B labels; repeated calls within one scenario
  must not collide. Both shared-role entries are explicit. A category requires
  an owned ledger; a membership requires at least one owned endpoint. Mutation
  helpers require a registered pair, match both keys, and require rowcount one.
  Confirmed membership removal then relinquishes ownership of that exact key.

  Cleanup uses categories by ID, memberships by exact tuple keys (never the
  Cartesian product of two `IN` lists), ledgers by ID, then users by ID. Empty
  sets issue no broad delete. Clear ownership only after successful cleanup
  commit. Do not infer ownership from membership reachability or row names.

  The factory depends on existing `provisioning_engine`; callers put client and
  resource contexts inside the scenario context, so those close first. Future
  resource fixtures depend on the base scenario and clean their children first.

- [x] **Step 4: Run the focused command on another fresh database; require all tests to pass with zero skips.**

  Inspect failures against actual PostgreSQL constraints; do not disable guards,
  use SQLite, or broaden cleanup to make the tests pass.

- [x] **Step 5: Commit the coherent factory/cleanup change after verification.**

  Suggested message: `test: add owned PostgreSQL tenant scenarios`.
  Stage only the four files named for this task.

## Task 2: Add real-auth clients and response assertions

**Files:** Extend `tenant_support.py`, `conftest.py`, and
`test_tenant_support.py`; create `test_tenant_harness_http.py`.

**Interfaces:**

- Fixture callable `token_for(*, subject: str, email: str | None = None,
  display_name: str | None = None) -> str`: copy existing claims/metadata per
  call, use existing SigningKey and frozen-clock fixture. Never insert rows.
- Fixture callable `tenant_client(*, attach_routes: Callable[[FastAPI], None]
  | None = None)` returns a context manager yielding TestClient. Use production
  `create_app`, existing settings, and MockTransport returning the signing JWKS.
  Each call owns a distinct app/lifespan/engine/cache; the default adds no probes.
- `auth_headers(token: str) -> dict[str, str]`;
  `ledger_path(ledger_id: UUID | str, suffix: str, *,
  prefix: str = "/api/v1/ledgers") -> str`.
- `verify_token(client: TestClient, *, token: str) -> ExternalIdentity`: use
  `client.portal.call` on that app's real verifier, only for direct service tests.
- `assert_valid_access(response: httpx.Response, *, expected_status: int) -> None`.
  Require an exact 2xx expectation/result and no Bearer challenge. **No cache
  parameter, inferred policy, or Cache-Control check.**
- `assert_api_error(response: httpx.Response, *, status: int, code: str,
  message: str, challenge: str | None = None, retry_after: str | None = None)
  -> None`: exact fixed envelope with empty details, JSON Content-Type,
  mandatory no-store, and expected header presence/value.
- `assert_private_not_found(response)`, `assert_insufficient_role(response)`,
  `assert_same_private_not_found(foreign, missing) -> None`: response arguments
  are httpx.Response; use approved fixed contracts from design §8.
- `assert_exact_ids(actual: Iterable[UUID | str], *,
  expected: Collection[UUID | str]) -> None`: compare normalized UUIDs and
  cardinality, reject duplicates; do not infer expected IDs from the response.
- `assert_no_foreign_ids(payload: object, *, forbidden: Collection[UUID]) -> None`;
  `assert_no_private_values(response: httpx.Response, *,
  forbidden: Collection[str]) -> None`: recursively inspect JSON keys/values
  and relevant response headers as appropriate; use sanitized failures.

Use ordinary TestClient request methods; do not add another request wrapper,
actor-bound client, token cache, resource protocol, or expected-policy function.

- [x] **Step 1: Write failing pure assertion and real-JWT HTTP tests.**

  In `test_tenant_support.py`:

  - `test_success_assertion_has_no_cache_policy`: otherwise-valid 200 responses
    with no cache header, `no-store`, and a different cache directive all pass.
    Wrong status/non-2xx expectation or Bearer challenge fails. This defines
    helper neutrality, not permission for future resources to select that policy.
  - `test_error_assertions_are_exact`: approved 400/401/403/404/503 examples pass;
    wrong code/message/status, extra details/roles, missing no-store, wrong
    content type/challenge/Retry-After each fail. Private equivalence ignores
    Date/JSON formatting but catches differing public error contracts.
  - `test_id_assertions_reject_extra_duplicate_and_nested_foreign_ids`: exercise
    UUID/string inputs and foreign identifiers in nested payloads. Expected IDs
    are caller-provided fixture IDs, never calculated through production logic.
  - `test_privacy_failure_does_not_echo_forbidden_values`: a forbidden sentinel in
    JSON or a response header fails without echoing it; decoded escaped JSON is
    checked. Role/SQL details are rejected by the fixed denial envelope too.
  - `test_path_helper_preserves_target_selection`: A and B UUIDs and malformed
    strings remain the chosen single segment after URL encoding; no validation,
    actor fallback, subject/local-user injection, or path normalization into a
    valid UUID. Prefix/suffix are trusted test route syntax.

  In `test_tenant_harness_http.py`:

  - `test_signed_ab_matrix_and_colliding_metadata`: real probe AA/BB return exact
    user/ledger/owner values; AB/BA match missing-ledger 404. Matching metadata
    does not merge tenants. Explicitly assert probe-success no-store.
  - `test_literal_role_matrix_and_shared_scope`: use the literal 3×3 expected
    status table below, then S with A viewer/B editor while both retain owner
    elsewhere. No-membership targets are 404 for every minimum. Never import
    `_ROLE_RANK` or call a policy function to derive expectations.

    | Stored role | viewer probe | editor probe | owner probe |
    |---|---|---|---|
    | viewer | 200 | 403 | 403 |
    | editor | 200 | 200 | 403 |
    | owner | 200 | 200 | 200 |

  - `test_unknown_verified_subject_is_not_provisioned`: a signed subject sharing
    A's metadata but with no local user gets the same private 404. Verify absence
    by exact subject and no request DML; do not use global table counts.
  - `test_auth_and_malformed_target_precede_checkout`: count application-engine
    checkouts after setup. Missing/bad JWT → 401, duplicate/malformed auth → 400;
    valid JWT plus malformed routed UUID → fixed 404, all with zero checkouts.
    Include SQL-like single-segment text and valid uppercase UUID acceptance.
  - `test_client_identity_hints_do_not_select_membership`: A's token with B's
    claimed/request user IDs, role hints, or profile metadata still resolves A
    and the path ledger. Signed malicious metadata must still pass real JWT
    verification before authorization rejects/ignores it.
  - `test_probe_routes_are_instance_local`: normal apps before and after probe
    creation have no probe route/OpenAPI paths. Assert no dependency overrides;
    helper construction leaves production dependency functions unchanged.
  - `test_requests_do_not_write_provisioning_or_leak_diagnostics`: compare exact
    owned rows/timestamps around allow and denial; inspect responses and caplog
    for forbidden sentinels and private role/SQL details. Verify actual token
    validation (including a locally signed wrong-key rejection) and membership
    SQL execution; observe counts without storing SQL parameters.
  - `test_verify_token_returns_real_identity_without_db_write`: direct helper
    resolves the signed subject/issuer and rejects a bad token; it creates no
    local user and is not used to override HTTP identity dependencies.

- [x] **Step 2: Run and observe missing-helper failures.**

  Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_tenant_support.py backend/tests/test_tenant_harness_http.py -v`

- [x] **Step 3: Implement helpers and function-scoped fixture closures.**

  Use context-managed TestClient lifespans and attach local routes before startup
  and OpenAPI generation. Use a fresh claims/metadata dict for every signing
  call. Keep current provider type claims distinct from ledger roles. The path
  helper escapes only the selected ledger segment; raw malformed-transport tests
  continue to use TestClient directly.

  Error wrappers use `not_found` / `Not found.` and
  `insufficient_ledger_role` / `Insufficient ledger permission.` respectively.
  Both require empty details, no-store, and no challenge/Retry-After. The generic
  error checker supports existing auth challenges and availability Retry-After;
  it never predicts which error should occur. Private comparison checks body and
  Content-Type/Cache-Control/WWW-Authenticate/Retry-After, not timing or Date.

  Add explicit `response.headers["cache-control"] == "no-store"` assertions
  in probe cases. A pure negative check must show that this explicit assertion
  fails without the header while the generic success assertion still passes.
  Assertions report mismatch types/counts without dumping payloads/tokens/IDs.

- [x] **Step 4: Run the focused command on a fresh database and require zero skips.**

  Retain existing PEI-013 outage/classification tests for detailed 503 behavior;
  do not mock membership success to manufacture HTTP acceptance results.

- [x] **Step 5: Commit the coherent client/assertion change.**

  Suggested message: `test: add real-auth tenant request and assertion helpers`.
  Stage only this task's support, fixture, and test files.

## Task 3: Add the explicit real-`/me` setup path

**Files:** Extend `tenant_support.py` and `test_tenant_harness_http.py`.

**Interfaces:**

- `TenantScenario.commit_personal_via_me(client: TestClient, *,
  token_for: Callable[..., str]) -> Tenant`. The callback is Task 2's callable
  and is called with the keyword `subject` only; no new protocol is needed.
- A private reconciliation method resolves only a previously reserved synthetic
  subject and captures exact newly created keys. It does not expose a general
  adopt-user/adopt-ledger API.

- [x] **Step 1: Write failing explicit-provisioning ownership tests.**

  - `test_me_setup_uses_real_provisioning_and_exact_cleanup`: keep an independent
    direct scenario alive. Invoke this helper with a fresh subject, inspect real
    200/no-store and the validated MeResponse, then independently assert one user,
    one Personal ledger, one owner membership, USD, configured timezone, and the
    21 rows from `app.categories.defaults.DEFAULT_CATEGORIES`. Close the provisioned
    scenario and prove only its captured rows disappear.
  - `test_me_setup_captures_rows_after_response_loss`: locally wrap only this
    client's request call so it executes the real `/me` request to completion,
    then raises a synthetic response-loss exception. The helper still raises;
    reconciliation records the committed graph, which cleanup removes. The
    independent scenario remains unchanged. No production function is patched.
  - `test_me_setup_does_not_guess_on_ambiguous_state`: within a scoped test-client
    wrapper, complete real provisioning, then add an explicitly test-owned extra
    membership before the helper can capture ownership. Reconciliation fails
    closed and does not adopt/delete either ledger. The fault-injection test
    removes its exact added pair, then explicitly cleans its known created graph
    in `finally`; it must not use broad cleanup as a recovery shortcut.
  - `test_me_setup_rejects_wrong_database_and_reserved_subject_collision`: reject
    mismatched client/scenario engines' database URLs before sending `/me`;
    force a reserved subject collision through a test-local generation seam and
    prove no HTTP request/adoption. No real foreign database needs to be opened.

- [x] **Step 2: Run the focused tests and observe the missing method failure.**

  Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_tenant_harness_http.py -k me_setup -v`

- [x] **Step 3: Implement reservation, real request, and bounded ownership capture.**

  Compare the test client's actual configured engine URL to the scenario engine
  URL without printing either. Generate/reserve a new subject and independently
  establish absence before the call. No concurrent request or sharing operation
  may use that reservation until reconciliation completes.

  Execute `/api/v1/me` with Task 2's real token/header helpers. Require 200,
  explicit no-store, and the existing MeResponse contract; use its JSON validation
  entry point so UUID strings remain compatible with strict response models.
  Always reconcile afterward using a new observer connection, including when
  the request or response validation raises. Do not rerun `/me` as recovery.
  Response validation failures must become a fixed sanitized failure without
  payload-bearing exception chaining, including if reconciliation also fails.

  On no user row, capture nothing. Otherwise require one initial owner membership
  and one private ledger, no other member of that ledger, and its exact category
  IDs. The approved fresh-subject PEI-012 contract establishes creation ownership;
  never perform this discovery for an existing user. Validate the graph before
  adding its keys, and compare a successful response's IDs to the observed graph.
  Ambiguity or unavailable observation fails, preserving unrelated rows. Do not
  suppress the original request failure or treat found rows as request success.

  Normal cleanup now uses only captured exact keys; it never rediscovers ownership
  through later memberships. Keep this helper synchronous and serial. PEI-012's
  concurrent-first-login and uncertain-commit suite remains unchanged.

- [x] **Step 4: Run the focused command on a fresh database and require zero skips.**

  A synthetic failure after a completed real response is only a cleanup
  sensitivity test, not proof of every network/COMMIT failure mode.

- [x] **Step 5: Commit the explicit provisioning fixture option.**

  Suggested message: `test: add explicit me-backed tenant setup`.
  Stage only this task's support and test files.

## Task 4: Prove freshness and scoping sensitivity; document resource obligations

**Files:** Extend `test_tenant_harness_http.py`; create the author guide and
validation record; update the two repository documentation entry points in the
file map after successful validation.

**Interfaces:** Consume Tasks 1–3 without widening them. Test-local
`_witness_rows(*, engine: Engine, access: LedgerAccess) -> list[dict[str, str]]`
returns existing category witness IDs/ledger IDs. Its test-local route declares
`require_ledger_role("viewer")`, passes the actual context, and explicitly sets
no-store. No witness route is imported by test support or production.

- [x] **Step 1: Add freshness and sensitivity acceptance tests.**

  - `test_revocation_and_role_changes_use_same_token`: establish allow, commit
    deletion, repeat on the same app/token and get 404. In a separate membership
    case, commit owner→viewer→editor/owner changes; elevated access changes to
    403 and back to allow while permitted reads continue. Assert unrelated A/B/S
    rows/access remain intact. No hidden regrant or replacement token.
  - `test_two_client_instances_have_independent_state`: open two factory-created
    apps in ExitStack, assert distinct engines/verifiers, establish signed access
    in both, then observe a committed role change in both with the same token.
    This proves instance independence, not two OS processes.
  - `test_uncommitted_change_is_not_committed_visibility`: a worker executes an
    UPDATE in an explicit transaction, signals a staging Event, and waits on a
    release Event. Before release, real HTTP/observer reads still see the old
    committed role. Release, wait for successful worker commit, then require the
    new authorization result. Use bounded 15s event/future waits and release/join
    in `finally`; the test cannot pass without observing the staging gate.
  - `test_scope_assertions_detect_missing_ledger_predicate`: create same-name
    Category witnesses under A/B through Task 1 factories and explicitly commit.
    Correct A/B HTTP queries return only their expected IDs/ledger IDs. Locally
    replace `_witness_rows` with a test function omitting its ledger predicate.
    Real authenticated A HTTP still returns 200 but contains B's witness. Each
    of `assert_exact_ids` and `assert_no_foreign_ids` must independently raise
    for the intended leak. Restore the function and prove correct behavior again.
    An unrelated exception, failed setup, or only status mismatch is not success.

- [x] **Step 2: Run the tests against the new harness.**

  Run: `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_tenant_harness_http.py -v`

  New tests that already pass against the unchanged boundary need no artificial
  red state. The sensitivity test supplies a controlled failing assertion against
  an actual leaked PostgreSQL row, catches that intended failure, then restores
  the safe test-local query.

- [x] **Step 3: Add only the test-local witness query and bounded orchestration needed by these cases.**

  Use a fresh Session for the witness query, enforce its viewer requirement on
  the actual LedgerAccess, and constrain `Category.ledger_id == access.ledger_id`.
  Materialize scalar IDs and close the Session before responding. The deliberate
  unscoped variant exists only inside the scoped sensitivity test. No production
  dependency/query patch, generic resource model, or new fixture scheduler.

  Use standard Event/ThreadPoolExecutor/ExitStack and independent connections;
  do not add general gate/observer classes. Worker failure propagates, and cleanup
  waits for workers and client shutdown. Reuse PEI-013's full suite for the
  already-approved READ ONLY settings, no-lock, and in-flight semantics.

- [x] **Step 4: Write the concise author guide and connect it to future tickets.**

  Keep `docs/testing/tenant-isolation.md` to roughly 100–150 lines: one actual
  fixture example with explicit commit/actor/target/required role, direct versus
  `/me` guidance, resource-dependent cleanup, and a checklist. State explicitly:

  - AA/BB affirmative data checks and AB/BA private denials are required.
  - Foreign child IDs **under one's own authorized ledger** must equal missing
    IDs externally; wrong-ledger path checks alone are insufficient.
  - Lists include only expected IDs/nested data/counts; resource tests own ordering,
    pagination/filter and financial/domain assertions.
  - Detail/update/delete/void, related IDs, storage/jobs, and denied-write state
    require their actual resource-specific proofs when those surfaces exist.
  - A known insufficient member gets 403; a nonmember gets private 404. Shared
    roles derive solely from that ledger. Include a small same-token committed
    revocation/downgrade regression on each new authorization integration.
  - Never bypass PEI-011/013 or treat PEI-014 as future API coverage.
  - Generic success checks have no caching policy; probe successes explicitly
    require no-store, resource successes follow approved specs, errors require it.
  - Fresh guarded PostgreSQL with zero acceptance skips and sanitized evidence
    is mandatory. No whole-database cleanup or real credentials/receipts.

  Add a short guide link to `CODEX_START_HERE.md`. Update only PEI-014 in
  `IMPLEMENTATION_PLAN.md` with design/plan/guide links and §10 obligations;
  mark implementation/validation complete only after Step 5 succeeds.

- [x] **Step 5: Run complete backend acceptance and record actual evidence.**

  Use one new guarded database for the final full test invocation:

  ```sh
  uv lock --check
  make test-backend
  make lint-backend
  make typecheck-backend
  git diff --check
  ```

  Require the entire backend suite to pass with zero skipped PostgreSQL tests
  and no required xfails. Preserve existing PEI-010–013 tests, including actual
  PostgreSQL transaction characteristics and concurrency regressions. Do not
  substitute predicted counts or the baseline's 385-pass evidence.

  In `docs/validation/pei-014.md`, record the actual baseline, runtime versions,
  sanitized commands, final counts, lint/type results, ownership/role/freshness
  observations, and exactly how the SQL mutation was detected and restored.
  State that no product resource isolation is proven beyond these existing
  test-local witnesses. Exclude subjects, tokens, IDs, URLs/secrets, and raw logs.

  Inspect the complete diff: `backend/app`, models, migrations, dependency/config
  files, existing safety guards, old tests, and production route registration
  must be unchanged. New probes must be absent from normal app routes/OpenAPI.
  Test support should contain no response-derived expected permissions or
  universal success no-store assertion. If validation fails, fix the scoped cause
  and rerun only the necessary checks plus final acceptance after material changes.

- [x] **Step 6: Commit verified acceptance tests and documentation.**

  Suggested message: `test: verify tenant harness isolation and author contract`.
  Stage only this task's tests and documentation. Stop at PEI-014; do not begin
  membership APIs, real category/transaction endpoints, or PEI-015 work.

## Completion boundary

After explicit implementation authorization, completion means all four tasks and
actual PostgreSQL/lint/type validation are finished, the mutation check detects
the deliberate leak, and future resource authors have the short guide. The
accepted success-caching clarification is exercised by a regression test.

This document retains the approved execution instructions. Implementation was
subsequently authorized; completed steps and actual acceptance evidence are
recorded above and in the linked validation record. No production code or
PEI-015+ work is included.
