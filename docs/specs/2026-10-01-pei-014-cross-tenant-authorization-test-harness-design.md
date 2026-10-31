# PEI-014 — Cross-Tenant Authorization Test Harness

Status: Approved with the success-caching clarification recorded in §15.
Date: 2026-10-01.
Approved: 2026-10-01.
Baseline: accepted PEI-013 at `503661a8cc5e05c7013a0628d27130fb57260d96`.
Deliverable: approved design; implementation authorized and completed on 2026-10-01.
Implementation review corrections are validated; renewed acceptance is pending.

## 1. Objective and authority

Provide a small PostgreSQL-backed test harness that makes the correct isolation
test easy to write and the authenticated subject, target ledger, required role,
and committed database state easy to see. PEI-014 proves its own fixtures and
assertions work. Each later resource ticket must still prove its actual routes,
services, queries, writes, and side effects are isolated.

The authorization path remains:

```text
locally signed JWT → real PEI-011 verification → ExternalIdentity
    → fresh PostgreSQL membership lookup → LedgerAccess
    → explicit server-selected minimum role → ledger-scoped service
```

Authority: [AGENTS.md](../../../AGENTS.md),
[CODEX_START_HERE.md](../../../CODEX_START_HERE.md),
[DESIGN.md](../../../DESIGN.md) §38,
[V1_ENGINEERING_SPEC.md](../../../V1_ENGINEERING_SPEC.md) §§4, 6, 10, 32–34,
[SECURITY.md](../../../SECURITY.md) §§3–6, 15, 19–20, 25, and
[IMPLEMENTATION_PLAN.md](../../../IMPLEMENTATION_PLAN.md), PEI-014.

Accepted foundations reviewed:

- PEI-010 [design](2026-09-28-pei-010-user-ledger-membership-design.md),
  [implemented plan](../plans/2026-09-28-pei-010-user-ledger-membership.md),
  identity models, migration, and PostgreSQL tests.
- PEI-011 [design](2026-09-28-pei-011-external-jwt-verifier-design.md),
  [implemented plan](../plans/2026-09-29-pei-011-external-jwt-verifier.md),
  verifier/HTTP implementation, signing fixtures, and authentication tests.
- PEI-012 [design](2026-09-30-pei-012-me-provisioning-design.md),
  [implemented plan](../plans/2026-09-30-pei-012-me-provisioning.md),
  provisioning/category implementation, and [validation](../../validation/pei-012.md).
- PEI-013 [design](2026-09-30-pei-013-ledger-authorization-design.md),
  [implemented plan](../plans/2026-09-30-pei-013-ledger-authorization.md),
  authorization implementation, HTTP/PostgreSQL/concurrency tests, and
  [validation](../../validation/pei-013.md).
- [ADR 0002](../../adr/0002-pei-012-provisioning-scope.md) and
  [ADR 0003](../../adr/0003-pei-013-authorization-diagnostics.md).

The accepted validation records are baseline evidence, not new test runs for
PEI-014. This design does not change provisioning, authorization semantics, the
category sequencing exception, or the audit-table/outbox deferral. No new ADR is
needed for this test-only scope.

## 2. Ownership and exclusions

PEI-014 owns:

- Synthetic row factories for the existing User, Ledger, LedgerMembership, and
  Category tables, plus canonical A/B and optional shared-ledger setup.
- Explicitly committed membership changes and scenario-owned cleanup.
- Signed-token, test-app, path, and response-assertion helpers using real PEI-011
  and PEI-013 code.
- A narrow real-`/me` setup option when full provisioning is relevant.
- Harness acceptance tests, a test-only sensitivity check, and a short guide for
  future resource authors.

It adds no production authorization changes, application endpoints, production
test flags, repository abstractions, RLS, generic policy engine, or resource
models. It adds no migrations, dependencies, infrastructure, persistent audit
events, or outbox. Transaction, category CRUD, payment-method, evidence,
reimbursement, report, membership-management, invitation, and PEI-015
frontend/session work remain excluded.

Keep the eventual implementation in test support, focused harness tests, and
documentation. A small `backend/tests/tenant_support.py` with fixture wiring in
the existing `conftest.py` is sufficient; no plugin, DSL, or resource adapter
hierarchy is proposed. Existing PEI-010–013 tests need not be rewritten to adopt
the harness. Reuse the existing signing fixtures and test-local ledger probes.

## 3. Unchanged PEI-013 boundary

`LedgerAccess(user_id: UUID, ledger_id: UUID, role: Role)` stays immutable.
Identity lookup uses only the verified subject, and authorization uses that
user's membership in the requested ledger. JWT permission claims, body fields,
headers, email, display name, and client-selected user IDs confer no permission.

Every authorization request uses the accepted fresh READ COMMITTED / READ ONLY
transaction, with transaction-local settings established before membership SQL.
No membership cache or row lock is introduced. Already-active or pending-write
Sessions remain invalid inputs. The authorization transaction finishes before
the context reaches the handler; later services own their own transactions.

A revocation or role change committed before the next membership query is
visible to that query. An already-authorized in-flight request may finish using
its checked role. The harness must not assert a stronger revocation guarantee.
These visibility assumptions agree with PostgreSQL's documented
[READ COMMITTED behavior](https://www.postgresql.org/docs/17/transaction-iso.html#XACT-READ-COMMITTED).

Acceptance-level HTTP tests must use `require_ledger_role(...)` and the actual
membership query. They may instrument observations or gates, but may not replace
membership results, override `get_external_identity`, inject LedgerAccess, or
bind the application to the fixture's setup transaction.

## 4. Canonical scenario and records

The canonical pair is:

```text
User A ── owner ── Ledger A
User B ── owner ── Ledger B

Optional Ledger S:
    User A ── explicitly selected role ── S
    User B ── explicitly selected role ── S
```

Use small immutable test records:

| Record | Fields |
|---|---|
| `Tenant` | `subject: str`, `user_id: UUID`, `ledger_id: UUID` |
| `TenantPair` | `a: Tenant`, `b: Tenant`, `shared_ledger_id: UUID | None` |

`Tenant.ledger_id` identifies that fixture's initial ledger, not the set of
ledgers the user may access. Neither record stores a current role, Session,
token, or LedgerAccess. Tests read the actual authorization result; fixture
records cannot become a stale authorization source. Sensitive fields are
excluded from automatic record representations.

Each scenario generates a fresh namespace; all entity IDs are generated UUIDs.
Subjects include a synthetic prefix, that namespace, and an actor label, so they
deliberately do not have UUID format. Names and email are synthetic metadata.
Default A/B setup deliberately uses the same email, display name, and ledger
name. Explicit category witnesses use the same category name in both ledgers.
No lookup, cleanup, or expected permission uses those names.

`shared_roles=("viewer", "editor")`, for example, selects A's and B's roles in S
in that order. It does not change either initial owner membership. No shared
ledger is created unless requested. S is direct, constraint-valid test setup;
it does not simulate invitations or introduce a product rule for shared-ledger
creation. Both shared roles may be non-owner when testing the role matrix.

## 5. Factories and explicit commit semantics

Proposed interfaces are ordinary typed Python helpers, not executable code in
this design:

| Interface | Effect and transaction ownership |
|---|---|
| `tenant_scenario()` fixture factory | Context manager returning a fresh `TenantScenario`; initially creates no rows. Multiple calls in one test are independent. |
| `scenario.commit_pair(*, shared_roles=None) -> TenantPair` | Inserts the canonical pair and optional S in one new transaction; returns only after commit. Allows explicit metadata overrides. |
| `scenario.insert_user(connection, *, subject, email=None, display_name=None) -> UUID` | Inserts one user in the caller's transaction; never commits. |
| `scenario.insert_ledger(connection, *, name="Personal", timezone="UTC", base_currency="USD") -> UUID` | Inserts one ledger in the caller's transaction; never commits. |
| `scenario.insert_membership(connection, *, user_id, ledger_id, role) -> None` | Inserts exactly the supplied pair and role; never commits or upserts. |
| `scenario.insert_category(connection, *, ledger_id, name, direction_scope, is_active=True, is_system=False, sort_order=0) -> UUID` | Inserts a category into a scenario-owned ledger; never commits or seeds implicitly. |
| `scenario.commit_role_change(*, user_id, ledger_id, role) -> None` | Updates exactly that membership in a new transaction, requires one affected row, commits before return. |
| `scenario.commit_membership_removal(*, user_id, ledger_id) -> None` | Deletes exactly that membership in a new transaction, requires one affected row, commits before return. |

Lower-level insert helpers require a connection in an explicit transaction on
the guarded test database. They return IDs rather than ORM instances attached to
a live Session. They neither swallow constraint failures nor end caller work.
Generated root IDs cannot be replaced with caller-selected existing IDs.

Factories use the actual models, constraints, timestamp defaults, and accepted
column types. Categories retain ledger scoping, direction scope, case-insensitive
name uniqueness within a ledger, active/system flags, and timestamps. They do
not invent per-direction Unclassified rows or a second seed manifest. Minimal
direct setup normally has no categories; tests request the rows they need.

Membership insertion requires at least one endpoint owned by the scenario;
borrowing the other endpoint is explicit. Membership mutation helpers operate
only on pairs created by that scenario.
They never fall back to a different membership, auto-create a missing row, or
modify an initial owner role merely because a shared role changed. A test that
needs an uncommitted mutation uses an explicit connection transaction and bound
SQL, keeping the eventual commit or rollback visible at the call site.

The observable sequence is always:

```text
construct scenario → insert setup → commit → authorization request
    → mutate membership → commit → subsequent authorization request
```

There are no hidden commits in `insert_*`, token/path helpers, assertions, or
ordinary HTTP helpers. `commit_*` names advertise a completed commit. No
outer-transaction/savepoint rollback fixture is used for HTTP acceptance: the
application must see committed rows through independent Sessions/connections.

### Direct setup versus real `/me`

**Default to direct committed setup** for ledger isolation, role permutations,
revocation, duplicate display metadata, and future resource matrices. Those
tests need controlled membership state, not a rerun of provisioning.

**Use real `/api/v1/me` explicitly** when the test concerns first-login
integration, default categories, ledger timezone/currency initialization, or a
resource's interaction with the actual provisioned defaults. Preserve the
configured, strictly validated timezone and the accepted 21-category manifest;
do not copy provisioning logic into a test factory.

A narrow `scenario.commit_personal_via_me(client, *, token_for) -> Tenant`
helper provides that optional complete setup. Its name makes the write explicit. It
generates and reserves a new synthetic subject, checks that it is absent, mints
its token through the normal signing helper, and calls the real `/me` route.
No ordinary request helper calls `/me` on its caller's behalf.
It accepts a harness client connected to the same guarded database and requires
the accepted 200 response contract. A failed request remains a test failure even
if subsequent ownership reconciliation finds committed rows. Malformed response
validation becomes a fixed sanitized failure after reconciliation; do not expose
Pydantic inputs or payload-bearing exception causes/contexts, including when
reconciliation itself fails.

Because `/me` generates IDs server-side, this helper has one bounded ownership
discovery phase. Before permitting any sharing or other mutations, an independent
connection resolves the reserved subject and records its newly created user,
sole initial owner membership, private ledger, and category IDs. Verify that no
other user belongs to that ledger. Perform this reconciliation in `finally` as
well if the HTTP response fails after a possible commit. Zero rows after rollback
is safe; ambiguous graphs fail closed and must not be adopted or broadly deleted.
Only the exclusively reserved fresh subject permits this discovery; an existing
user or arbitrary membership traversal does not. After capture, cleanup uses
exact registered keys as below. Concurrent first-login/fault-injection coverage
remains in PEI-012; this convenience helper does not run concurrent requests for
its reserved subject or recover from an unavailable database by guessing.

## 6. Database lifecycle and cleanup

Reuse the accepted `postgres_engine`, `provisioning_settings`, and runtime-engine
patterns in `backend/tests/conftest.py`. Preserve all existing safeguards:

- `PEI_TEST_DATABASE_URL` must select PostgreSQL on the allowed local hosts, a
  `pei_*_test` database, and no URL query parameters.
- The empty-schema check must pass before migrations. Never clear an occupied
  schema to make it pass.
- The session fixture owns migration upgrade/downgrade for its disposable
  database. Scenario fixtures own rows, not migrations.
- Each separate pytest invocation needs a fresh empty database under the accepted
  lifecycle; teardown leaves Alembic metadata. No new bypass or automatic schema
  reset is proposed.

Migration lifetime and existing signing-key generation can remain session-scoped.
Scenarios, ownership registries, mutable claims, app/client instances, and their
JWKS caches are function-scoped. Scenario factories allow multiple independent
instances within that function. Shared Sessions or session-scoped tenant rows
would make membership mutations and cleanup order affect unrelated tests.

Do not reuse the existing `owned_rows` cleanup for the new multi-scenario harness.
It discovers ledgers through a user's memberships, which is too broad when that
user is deliberately given access to another scenario's ledger. Leave that
accepted fixture and its current tests unchanged.

Instead, each scenario records **creation ownership**, using four small key sets:
user IDs, ledger IDs, category IDs, and exact `(ledger_id, user_id)` pairs. Record
each successful insert immediately before the caller can commit. A failed insert
must not register an existing row as owned. Registrations are provisional and
tracked by their caller transaction/savepoint. Confirmed rollback discards only
that scope's registrations (including released descendants); savepoint release
merges them into the enclosing scope. Rolled-back keys are not harmless: another
scenario can subsequently create the same composite key or UUID. Cleanup and
membership changes require completed, known setup outcomes and never use
stale/uncertain registrations. `/me` uses the narrowly reserved-subject capture
described in §5. Each row has one lifecycle owner.

A membership may deliberately connect an owned user to a borrowed ledger in
another scenario; only the newly inserted membership pair belongs to its creator.
The borrowed ledger and its categories never become owned. Tests must make such
cross-scenario borrowing explicit and order teardown accordingly.

Cleanup runs after requests/workers finish and test clients close. In a new
transaction, delete only registered keys, in FK-safe order:

1. Future resource fixtures remove their own dependent rows/files/jobs before
   yielding teardown to the base scenario.
2. Scenario-owned categories by category primary key.
3. Scenario-owned memberships by the exact composite keys, not separate user-ID
   and ledger-ID `IN` clauses that could match unintended combinations.
4. Scenario-owned ledgers by ledger primary key.
5. Scenario-owned users by user primary key.

Confirmed membership removal relinquishes ownership of that pair: another
scenario may create it later. Missing owned rows are harmless. Unexpected
unowned child rows must cause cleanup failure and rollback, not an expanded
delete. Do not cascade, inspect arbitrary tables for deletion, delete all rows
with a matching name/subject prefix, or truncate tables. A test that deliberately
creates an extra FK reference must own and remove that reference explicitly.
Cleanup failures are test failures; no best-effort success claim or silent retry.
The existing FKs do not cascade these deletes. A later ticket that adds cascading
FKs must preserve this ownership guarantee and extend cleanup tests accordingly.

Register finalization before setup can leave committed data. Use normal
context-manager/pytest `finally` behavior so partial construction still reaches
cleanup. Fixture dependency order makes resource teardown precede scenario
teardown; this follows pytest's documented
[safe teardown guidance](https://docs.pytest.org/en/stable/how-to/fixtures.html#safe-teardowns).
No global counts or whole-table snapshots are used to establish a scenario's
expected state. Observations select its explicit IDs.

Separate pytest workers/processes must not concurrently own the same migrated
database under this fixture. This ticket supports multiple scenarios in one
process; it does not add a parallel-worker database allocator.

## 7. Test apps, identities, and requests

`tenant_client(*, attach_routes=None)` is a function-scoped context-manager
factory. Each call creates a new app through production `create_app(...)`, using
the accepted auth settings, guarded provisioning settings, and `httpx.MockTransport`
that returns the local signing public key as JWKS. It uses `TestClient` as a
context manager so real startup/shutdown runs, as required by the
[FastAPI lifespan testing pattern](https://fastapi.tiangolo.com/advanced/testing-events/).

When provided, `attach_routes(app)` runs only on that new test instance before
startup and OpenAPI generation. Reuse PEI-013's `add_ledger_probes` for minimum-role
probes; a future test may attach an `APIRouter` through a small local function.
The default factory attaches nothing. Actual resource acceptance tests use their
actual production handlers once those handlers exist, not equivalent probe code.

No environment flag, production import of test support, global app mutation,
dependency override, or production `create_app()` change is allowed. Harness
self-tests construct normal apps before and after a probe app and assert that
both their route tables and OpenAPI paths lack every probe path/prefix. Checking
only `include_in_schema=False` would not prove absence from routing.

Narrow request helpers:

| Helper | Contract |
|---|---|
| `token_for(*, subject, email=None, display_name=None) -> str` | Copy the existing function-scoped claims, set synthetic metadata, and sign with the existing local SigningKey. Keep valid PEI-011 issuer/audience/type/time claims. No DB access or provisioning. |
| `auth_headers(token) -> dict[str, str]` | Return only the Bearer header. The token is explicit and can be reused unchanged across membership changes. |
| `ledger_path(ledger_id: UUID | str, suffix: str, *, prefix="/api/v1/ledgers") -> str` | Format and URL-escape a single ledger path segment without validating/coercing it into a UUID or substituting the actor's ledger. Probe tests select their test prefix explicitly. |
| `verify_token(client, *, token) -> ExternalIdentity` | For direct service tests only, call the app's real verifier in its event loop and return its actual verified identity. Never inject this into the primary HTTP path. |

Use the real `client.get/patch/delete/request` methods with `auth_headers(token)`;
another HTTP wrapper or `client_for(actor)` object would hide more than it saves.
For malformed transport, duplicate headers, or unusual raw paths, use TestClient
directly. Strings representing malformed UUIDs pass through the path helper;
it must not reject them before the application can be tested.

Malformed-target cases include noncanonical UUID forms and single-segment text
with SQL-like punctuation, whitespace, or non-UUID characters. For inputs that
reach the ledger dependency, require the fixed 404 and no checkout. A valid
foreign UUID is the central malicious-ID case. Paths whose separators prevent
route matching are separate routing cases, not evidence about the dependency.
The helper's prefix/suffix are test-authored route syntax, never an authorization
input or an implicit choice of the caller's ledger.

Token helpers can sign an unknown subject without inserting a user. They never
inject local user IDs, ledger IDs, roles, or LedgerAccess. Negative JWT tests can
continue using the existing lower-level SigningKey directly. Real signature,
issuer, audience, expiry, and token-type checks remain active. Mock only JWKS
transport, not successful verification or authorization results.

Illustrative use of the proposed interfaces:

```python
with tenant_scenario() as scenario:
    tenants = scenario.commit_pair(shared_roles=("viewer", "editor"))
    a, b = tenants.a, tenants.b
    a_headers = auth_headers(token_for(subject=a.subject))
    with tenant_client(attach_routes=add_ledger_probes) as client:
        allowed = client.get(
            ledger_path(a.ledger_id, "viewer", prefix="/_test/ledgers"),
            headers=a_headers,
        )
        assert_valid_access(allowed, expected_status=200)
        assert allowed.headers["cache-control"] == "no-store"  # Probe contract.
        # The caller also verifies the returned user/ledger/role fields.
        foreign = client.get(
            ledger_path(b.ledger_id, "viewer", prefix="/_test/ledgers"),
            headers=a_headers,
        )
        assert_private_not_found(foreign)
```

## 8. Assertions and non-revealing errors

Assertions consume actual responses; they never decide whether a user should
have access by consulting memberships, reproducing the role ordering, or calling
the production policy to calculate the expected result.

Proposed common assertions:

| Helper | Required proof |
|---|---|
| `assert_private_not_found(response)` | Exact PEI-013 404 status, `not_found` code, fixed message, empty details, envelope shape, no-store, and absence of Bearer/Retry-After headers. |
| `assert_insufficient_role(response)` | Exact 403/`insufficient_ledger_role` contract, fixed public message, empty details, no-store, and no Bearer/Retry-After. |
| `assert_same_private_not_found(foreign, missing)` | Both satisfy the private-not-found contract and have equal decoded bodies and relevant headers. |
| `assert_valid_access(response, *, expected_status)` | Exact expected success status and no Bearer challenge. The caller separately asserts meaningful payload/state and any approved success caching contract. |
| `assert_exact_ids(actual, *, expected)` | Caller extracts ID fields; compare the exact IDs and cardinality, rejecting duplicates. Do not encode resource JSON paths or ordering here. |
| `assert_no_foreign_ids(payload, *, forbidden)` | Recursively check decoded JSON for supplied foreign ledger/resource UUIDs, including nested fields. No inference from display names. |
| `assert_no_private_values(response, *, forbidden)` | Check decoded body and relevant response headers for explicit subject/email/token/DB-detail sentinels, without printing those values on failure. |

A small shared error-envelope assertion may support the fixed auth/error cases
below. It takes explicitly expected status/code/message/headers; it does not
predict them from actor or target. Special wrappers are limited to common 404
and 403 assertions. No response snapshot framework is needed.

The generic success assertion makes no Cache-Control assumption. PEI-013-style
test probes explicitly require `no-store` at their call sites; `/me` retains its
approved no-store contract. Future resource success caching assertions must cite
and follow that resource's or the global approved specification. This does not
relax mandatory no-store checks on errors.

| Condition | Expected public result |
|---|---|
| Missing credentials or invalid token | 401, existing PEI-011 code/message, appropriate Bearer challenge |
| Malformed authentication transport | Existing 400 `invalid_request`, Bearer `invalid_request` challenge |
| Inaccessible, missing, revoked, unprovisioned, or malformed ledger target | Identical 404 `not_found`, `Not found.`, empty details |
| Established member below required role | 403 `insufficient_ledger_role`, `Insufficient ledger permission.`, empty details |
| Authorization database unavailable | 503 `authorization_unavailable`, `Authorization unavailable.`, `Retry-After: 1` |
| Identity provider unavailable | Existing 503 `identity_provider_unavailable` and its Retry-After contract |

All these auth-boundary errors require `Cache-Control: no-store`. Bearer
challenges belong to authentication errors, including the accepted 400 case,
never to 403/404 authorization denials or 503 availability errors. Do not change
PEI-013's classification of unexpected internal defects to 503.

For non-revealing comparisons, check status, JSON envelope keys, code, message,
details, Content-Type, Cache-Control, and presence/value of WWW-Authenticate and
Retry-After. Do not require timing equality, transport-generated Date or request
IDs, byte-for-byte JSON formatting, or arbitrary whole-success-body snapshots.
Fixed small auth-error envelopes can be checked exactly. A future resource with
an approved different not-found message must explicitly assert that contract
and equality between foreign and missing IDs; it cannot silently accept any 404.

Denials must not disclose actual/required membership roles, user/ledger/resource
IDs, subjects, email, tokens, SQL, database URLs, or exception text. The fixed
403 code/message is the existing public contract; it does not disclose either
role. Exact error-shape assertions reject extra diagnostic fields. Explicit
sentinels check other response surfaces and captured logs. Avoid broad keyword
heuristics that mistake an approved error code for leaked role information.

Privacy assertions are applied where the public contract forbids those values.
They must not incorrectly forbid `/me`'s approved user metadata or a successful
resource response's own IDs. List tests supply unrelated IDs as forbidden and
assert the allowed IDs separately.

## 9. Role matrix and ledger independence

Expected results are literal test data, independent of production `_ROLE_RANK`:

| Stored membership role | Require viewer | Require editor | Require owner |
|---|---|---|---|
| viewer | allow | 403 | 403 |
| editor | allow | allow | 403 |
| owner | allow | allow | allow |
| No membership | 404 | 404 | 404 |

Apply the nine member cases to real PostgreSQL rows and real minimum-role probes.
Inspect successful LedgerAccess fields, not just status. Every requirement is a
server-selected constant on the route/service, never a request parameter.

Use shared S to prove that A's owner role in A grants no extra rights in S. With
A viewer and B editor in S, both can read S, only B can satisfy editor, and neither
can satisfy owner. A and B still cannot access each other's initial ledger.
Changing A's membership in S must not change A's role in A or B's role anywhere.

Tests must also send misleading client user/ledger/role fields through the
ordinary request interfaces where applicable and confirm the actual authenticated
subject and target membership remain authoritative. A different signed subject
with the same email/name is a different identity, including when it has no local
user row at all.

## 10. Required pattern for every future resource ticket

PEI-014 does not define a generic resource class, repository, factory protocol,
callback matrix runner, or production resource table. The reusable contract is
a short arrange/assert pattern using ordinary pytest fixtures and the helpers
above. Each resource ticket owns its real resource factory, routes, response
extraction, domain constraints, and cleanup of children/side effects.

Arrange committed Resource A under Ledger A and Resource B under Ledger B using
the actual model. Retain their explicit IDs. Use deliberate matching display data
where useful; never distinguish tenants by a label. Services must require the
PEI-013 context, enforce their minimum role, reject a mismatched explicit ledger
argument, and constrain all resource operations to `access.ledger_id`.

The resource ticket must prove:

| Surface | Mandatory assertions when that surface exists |
|---|---|
| Own access | A/A and B/B succeed with the intended role and actual expected data/state. |
| Foreign ledger path | A/B and B/A fail privately; compare against an absent ledger. |
| Lists/search/reports | Only that ledger's expected resource IDs, nested data, counts, and aggregates appear. Exercise pagination/filter paths relevant to the implementation. |
| Detail by ID | Under A's **authorized Ledger A path**, B's resource ID has the same public not-found result as a missing resource ID; repeat B→A. |
| Update/delete/void | The same foreign-ID-under-own-ledger checks apply. Fresh observers prove the attempted operation changed neither foreign nor local resource state and created no forbidden side effects. |
| Create/relationships | Client-supplied ledger/user IDs cannot redirect ownership; foreign parent/category/payment-method IDs cannot bind across ledgers. Validate both resulting ownership and denied-state stability. |
| Roles/shared access | Intended read/write/admin minimums are enforced, including owner elsewhere but lower/no membership here. An insufficient member gets 403, independently of a hidden resource's existence. |
| Downloads/background effects | Where applicable, no foreign storage URL, bytes, job, event, or other side effect is disclosed or produced. |
| Freshness | The minimal committed revocation/role-change regression in §11 runs through the actual new endpoint/service path. |

Wrong-ledger-path denial alone is insufficient: it can pass while a resource
query under an authorized ledger lacks its `ledger_id` predicate. Every child-ID
surface must exercise that second attack with an actor satisfying the operation's
minimum role. Authorization and required-role checks
must precede resource lookup where otherwise an insufficient member could use
different resource outcomes to probe existence.

The generic harness supplies setup, tokens, membership changes, exact ID checks,
privacy/error assertions, and cleanup of its base rows. Resource-specific tests
own successful payload semantics, permitted status codes, domain invariants,
all mutation/side-effect observations, pagination coverage, and missing/foreign
resource comparisons. Unsupported surfaces are named as absent, not counted as
covered. PEI-014 acceptance never substitutes for this evidence.

## 11. Revocation, concurrency, and determinism

The minimum reusable regression is sequential and needs no race:

1. Commit the membership and resource, then establish successful access.
2. Keep the same token and the same running app/client.
3. Commit deletion of exactly that membership.
4. Repeat the request and require the private 404; verify unrelated access still
   works. This catches accidental per-token/per-process membership caching.

For a path with elevated permissions, also commit a downgrade and require 403
with the same token while a permitted read still succeeds. Commit an upgrade and
verify the elevated path succeeds again without replacing the token. Use a
separate membership/scenario from the deletion test, or explicitly reinsert the
deleted pair; the helper must not secretly regrant access.

Each future resource's new authorization integration needs this small freshness
check. It need not repeat PEI-013's full transaction-characteristic, two-app,
in-flight, and concurrency suite on every endpoint variation. That accepted
suite remains in full regression runs.

Use `threading.Event`, barriers, `concurrent.futures`, normal connection context
managers, and `finally`; do not add a scheduler abstraction. When a ticket truly
needs a race, identify the observed gate and expected ordering before releasing
workers. A wrapper may signal after calling the real authorization function, as
in PEI-013, but cannot fabricate its result. Bounded waits and future joins must
fail if the gate was not reached; a timeout or probable overlap is not success.
Always release gates and join workers before closing apps or cleaning rows.

For committed-state observations, open a separate connection/Session from the
existing guarded engine. Never reuse a setup identity map or an authorization
Session. PostgreSQL lock/activity observations are justified only when the test
actually depends on lock or transaction overlap. No arbitrary sleeps.

Two calls to `tenant_client` already produce two apps with independent engines
and verifier caches. Use this when a later feature creates a concrete risk of
process-local state or routing differences. Two app instances are evidence of
instance independence, not a claim that two OS processes were exercised. A real
multi-process fixture is deferred until a ticket requires it. Do not require
two apps for every ordinary A/B request.

## 12. Harness acceptance and sensitivity tests

PEI-014's own acceptance uses the migrated PostgreSQL database and real JWT
verification. The acceptance run must have **zero PostgreSQL skips**. Missing
configuration, SQLite substitutions, mocked membership results, or xfailed
required cases do not satisfy acceptance. Run the full backend unit/integration
suite and configured lint/type checks when implementation is later authorized.

Required focused evidence:

| Test group | Required observation |
|---|---|
| Canonical isolation | A/A and B/B allow with exact context IDs/roles; A/B and B/A return the same private 404 as missing targets. |
| Metadata collisions | Same email/name, same ledger name, and same category name across ledgers preserve distinct user/ledger/category IDs and isolation. Non-UUID subjects work. |
| Role independence | All nine literal role/requirement cases pass; owner elsewhere grants nothing; S uses each user's own S membership. |
| Freshness | Removal denies next request; downgrade/upgrade changes results with unchanged token and app; unrelated memberships remain unchanged. |
| Unknown identity | A valid signed unknown subject gets private 404 and creates no User, Ledger, membership, or category. |
| Authentication precedence | Missing/bad tokens and malformed transport retain 401/400 without database checkout, even with a malformed target. |
| Malformed target | Valid-token malformed UUID returns the same 404 with zero application-engine checkouts; uppercase valid UUID behavior remains accepted. |
| Error assertions | Accepted 400/401/403/404/503 envelopes and headers pass; wrong status/code, extra private details, missing no-store, and inappropriate Bearer challenges fail. Existing PEI-013 availability tests remain authoritative. |
| Real boundary | Actual signature verification and PostgreSQL membership queries run; no auth dependency overrides; successful/denied requests do not change owned identity/provisioning rows or timestamps. |
| Production separation | Normal app route tables/OpenAPI before and after probe-app creation contain no probes. Production dependency functions/state are not patched or replaced by helper construction. |
| Scenario independence | Two independent pairs with matching metadata coexist; operations and role changes in one do not alter the other. |
| Cleanup precision | Closing one scenario removes only its registered rows, including its membership in a borrowed ledger; the other scenario's ledger/categories/memberships survive and remain usable. |
| Failure cleanup | Partly constructed setup, a rolled-back insert batch, and already-deleted owned rows clean safely; an unowned FK child causes cleanup rollback rather than collateral deletion. |
| Explicit `/me` option | Real verification/provisioning creates the accepted one-user/one-ledger/one-owner/21-category graph; capture/cleanup is exact. A failed response after a successful commit still permits reserved-subject reconciliation without touching a second scenario. |
| Sensitivity | A deliberate test-local scoping defect is caught by the actual payload assertions, as described below. |

Checkout observations are attached to the application engine after fixture setup;
fixture/observer connections do not count as request checkouts. Instrumentation
must not record SQL parameters, paths, raw IDs, or tokens. For no-write checks,
snapshot only the scenario's known rows before and after the request, using an
independent connection; do not use global table counts.

### Mutation/sensitivity strategy

Use existing Category rows solely as persisted witnesses, one in A and one in B
with the same name. Attach a read-only **test-local** scope probe to a test app.
It uses real `require_ledger_role("viewer")`, then performs a query constrained by
`access.ledger_id`; the test-local query function takes the actual LedgerAccess
and returns only witness IDs/ledger IDs. This is not a category
CRUD API, new model, or evidence that future category APIs are implemented.

First, the normal A request must return exactly A's witness and no B identifiers.
Within a scoped test monkeypatch, replace only that test-local query function
with a version missing the ledger predicate. Execute another real authenticated
request against PostgreSQL. It still returns 200, but includes both witnesses.
Require the same exact-ID and foreign-ID assertions to raise `AssertionError`
for the intended mismatch. Restore the function in `finally`/patch context and
prove the original request passes again.

The sensitivity test passes only if the injected defect produces the observed
foreign row and the isolation assertions catch it; an unrelated exception or
failed setup is not detection. The mutation exists only inside this self-test,
is never installed by a reusable fixture, and never touches production query or
authorization functions. No weakened implementation remains active afterward.

This demonstrates that the harness can detect a real SQL-scoping leak even when
status codes look correct. It does not replace applying those assertions to
each future resource's actual production query.

## 13. Privacy and failure reporting

Use generated synthetic identities, locally generated keys, and `.invalid`
addresses only. No real data, external provider credentials, committed private
keys, or real tokens enter fixtures. Keep token/profile objects out of fixture
reprs, parameter IDs, assertion messages, and debug logging.

Preserve existing suppression of HTTP wire/access logs. Test support does not
log raw targets, subjects, emails, auth headers, decoded claims, SQL parameters,
database URLs, or response bodies. Privacy assertions also examine captured
application diagnostics for supplied sensitive sentinels. No persistent audit
table or outbox is introduced, even for harness diagnostics.

Assertion failures should name the surface and mismatch type, such as unexpected
ID count or forbidden response field, without echoing secrets/private values.
Committed validation evidence contains commands with secret values omitted,
test counts, versions, and summarized observations; it must exclude synthetic
subjects, generated tokens/keys, raw entity IDs, and copied request/log dumps.
Do not commit verbose failure artifacts or pytest local-variable dumps.

## 14. Short author guide and validation record

On implementation, add a short `docs/testing/tenant-isolation.md`, linked from
the repository's agent starting instructions or testing section. Keep it to a
small working example and a checklist rather than copying this design.

It should show:

1. Create a scenario, explicitly commit A/B, optionally select S roles, mint one
   token per actor, and target a visibly selected ledger.
2. Use direct rows for controlled isolation; explicitly call real `/me` only when
   defaults/provisioning integration matter.
3. Add real resource rows in a dependent fixture and clean their children before
   the base scenario. Extract response IDs explicitly for common assertions.
4. Test both wrong-ledger paths and foreign child IDs under an authorized ledger;
   compare foreign and missing responses. Distinguish member-insufficient 403
   from nonmember 404 and preserve auth-before-DB 400/401 behavior.
5. Cover actual list/detail/write/delete surfaces, unchanged denied-write state,
   relationship IDs, and relevant side effects. Supply affirmative own-access
   checks as well as denials.
6. Reuse one token/app across a committed revocation or role change. Use explicit
   bounded gates only when overlap is the subject of the test.
7. Never override PEI-011/013 for acceptance, construct request LedgerAccess,
   select identity from metadata, or count harness acceptance as resource proof.
8. Run on a fresh guarded PostgreSQL database with zero acceptance skips and
   record only sanitized evidence.

The eventual PEI-014 validation record must distinguish existing PEI-013
regressions from new harness checks and the mutation experiment. It must record
actual results after implementation, not predicted counts from this design.

## 15. Approval and implementation clarification

The user approved all five decisions on 2026-10-01:

1. **Canonical fixture model:** approve immutable A/B records with independently
   owned initial ledgers, deliberately matching display metadata, optional S with
   explicit per-user roles, and no cached role/context in fixture records.
2. **Setup policy:** approve direct committed rows as the default and the narrow,
   explicitly named real-`/me` option for provisioning-dependent tests, including
   reserved-fresh-subject ownership capture. Ordinary auth/request helpers never
   provision users.
3. **Lifecycle and cleanup:** approve function-scoped scenarios with exact
   creation-key ownership and FK-ordered cleanup; retain session-scoped migration
   ownership and existing guards. Unexpected unowned references fail cleanup
   rather than widen deletion. Leave the older `owned_rows` fixture unchanged.
4. **Generic helper scope:** approve the small factory/membership, signed-token,
   test-client/path, fixed error/privacy, and explicit-ID assertion interfaces;
   standard-library concurrency tools and a test-local SQL sensitivity check.
   Defer a resource DSL, generic repository/factory protocol, and process runner.
5. **Future-ticket obligations:** approve §10's per-resource A/B, foreign-ID,
   role, denied-write/side-effect, and minimal freshness proofs as mandatory for
   every applicable new resource surface. PEI-014 supplies reusable tools and
   cannot be treated as pre-approval or completed isolation coverage for those
   future APIs.

Implementation clarification: the generic successful-response assertion must
not invent a universal success caching contract. Test-local PEI-013-style probes
retain required no-store behavior; future resource success caching follows its
explicitly approved specification. Error no-store behavior remains mandatory.
Section 8 and its example incorporate this clarification.

The implementation plan was subsequently approved and implementation authorized.
The additional implementation clarification requires normalization of UUID-like
whole JSON scalars in `assert_no_foreign_ids`, not arbitrary substring matching.
Resource-specific URLs and embedded identifiers remain the resource ticket's
responsibility. No design decisions remain open and no PEI-013 behavior is reopened.
See the [completed plan](../plans/2026-10-01-pei-014-cross-tenant-authorization-test-harness.md)
and [actual validation](../../validation/pei-014.md).
