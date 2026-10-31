# PEI-013 — Ledger Authorization Dependency

Status: Approved with the implementation clarification recorded in §12.
Date: 2026-09-30.
Approved: 2026-09-30.
Baseline: accepted PEI-012 at `c5afdbfdd6637f0b2a3df12bd7be5b59ae1c6400`.
Deliverable: approved design; implementation planning is authorized, coding is not.

## 1. Objective, authority, and scope

Introduce one reusable server-side boundary:

```text
PEI-011 verified ExternalIdentity
        ↓ exact verified subject
local User
        ↓ membership for this user and requested ledger
LedgerMembership
        ↓ sufficient database role
LedgerAccess
        ↓ required input to subsequent ledger-scoped services
```

Every successful authorization requires PEI-011 authentication and a fresh read
of authoritative membership state from PostgreSQL. A client-selected ledger UUID
is a target selector, never proof of permission. No client-selected local user ID
participates in the lookup.

Authority: [AGENTS.md](../../../AGENTS.md),
[CODEX_START_HERE.md](../../../CODEX_START_HERE.md),
[DESIGN.md](../../../DESIGN.md) §38,
[V1_ENGINEERING_SPEC.md](../../../V1_ENGINEERING_SPEC.md) §§4, 6.1–6.3, 10, 32–34, 37,
[SECURITY.md](../../../SECURITY.md) §§2–6, 15, 19–20, 25, and
[IMPLEMENTATION_PLAN.md](../../../IMPLEMENTATION_PLAN.md), PEI-013.

The accepted foundations are the
[PEI-010 design](2026-09-28-pei-010-user-ledger-membership-design.md) and
[plan](../plans/2026-09-28-pei-010-user-ledger-membership.md),
[PEI-011 design](2026-09-28-pei-011-external-jwt-verifier-design.md) and
[implementation record](../plans/2026-09-29-pei-011-external-jwt-verifier.md), and
[PEI-012 design](2026-09-30-pei-012-me-provisioning-design.md),
[implemented plan](../plans/2026-09-30-pei-012-me-provisioning.md), and
[acceptance evidence](../../validation/pei-012.md).

PEI-013 adds the access contract, database check, minimum-role policy, HTTP
dependency/error adaptation, and focused tests. It requires no migration,
membership-management API, invitation flow, provisioning change, or product
endpoint. Transaction/category/payment-method/evidence/report APIs, frontend
behavior, and the reusable PEI-014 cross-tenant resource test harness remain
outside this ticket. Test-local A/B fixtures prove this boundary without building
that later harness.

## 2. Baseline findings and recommended approach

At the accepted commit:

- `users.auth_subject` is unique and required. The membership primary key is
  `(ledger_id, user_id)`, with foreign keys and an owner/editor/viewer constraint.
- PEI-011 returns a strict, frozen `ExternalIdentity`. Its provider `role` claim
  determines acceptable token type and does not carry a local ledger permission.
- PEI-012 owns `/api/v1/me` provisioning and metadata refresh. It already supplies
  a synchronous PostgreSQL engine, explicit READ COMMITTED isolation, UTC session
  timezone, bounded database waits, and sanitized database failure classification.
- Application lifespan exposes the engine as `provisioning_engine` and the
  configured issuer as `trusted_issuer`. Reuse these; no second pool is needed.
- There is no general ledger authorization primitive or ledger product route.

Three approaches were considered:

| Approach | Assessment |
|---|---|
| Fresh membership query in a short authorization transaction | **Recommended.** Meets next-request revocation, avoids stale role state, and returns a small independent context. The in-flight request limit is explicit in §6. |
| Hold a membership row lock through the entire business operation | Can coordinate revocation with operation completion, but requires shared transaction ownership and a locking contract with future membership writers. That stronger requirement is not established for PEI-013. |
| Trust role claims or cache membership between requests | Rejected. JWTs/profile metadata are not authoritative local permissions; caching delays revocation and introduces invalidation and multi-process consistency work. |

Use the existing synchronous SQLAlchemy stack. The engineering spec's async
example specifies the authorization contract, not a requirement to introduce a
second database stack beside accepted PEI-012.

## 3. LedgerAccess and minimum-role contract

`LedgerAccess` is a strict, frozen Pydantic v2 model with `extra="forbid"`:

| Field | Type | Authoritative source |
|---|---|---|
| `user_id` | UUID | Local `users.id` resolved from the exact verified subject. |
| `ledger_id` | UUID | Ledger ID in the matching membership row. |
| `role` | `Literal["owner", "editor", "viewer"]` | Current `ledger_memberships.role` returned by PostgreSQL. |

It contains no ORM objects, Session, token, subject, email, display name, ledger
metadata, cached membership list, or client-provided permission values. It is
internal authorization context, not a new response/request schema. Construct it
only from a successful authorization result in production code.

The context is valid for the current request and selected ledger under §6's
snapshot policy. Do not serialize it into a token, persist it, place it in a
process cache, or pass it to a later request/background job as ongoing authority.
Frozen validation prevents accidental field mutation; it does not make a Python
object an unforgeable security token against arbitrary trusted server code.

Use one explicit role ordering: `viewer < editor < owner`. Never compare role
strings lexically or default an unknown role to viewer. All nine combinations
are defined here:

| Stored role | Minimum viewer | Minimum editor | Minimum owner |
|---|---:|---:|---:|
| viewer | allow | 403 | 403 |
| editor | allow | allow | 403 |
| owner | allow | allow | allow |

This matches the existing engineering-spec permissions:

| Existing action class | Minimum role |
|---|---|
| View ledger content, evidence, reports | viewer |
| Create/edit content, upload evidence, manage reimbursements/categories/payment methods | editor |
| Manage members/ledger settings; delete ledger | owner |

The table establishes permission meaning; it does not design or authorize these
later APIs. An owner permission is limited to that ledger, never all ledgers.

A separate capability system is unnecessary while every permitted action fits
this ordering. Explicit capability sets become preferable if a later approved
role has non-hierarchical permissions. Such a change must revise the policy and
matrix tests; it must not silently map new roles onto an existing rank.

Approved interfaces, not implementation code:

- `require_ledger_access(*, identity: ExternalIdentity, ledger_id: UUID,
  minimum_role: Role, session: Session, trusted_issuer: str) -> LedgerAccess`:
  database-backed authorization using a fresh caller-supplied Session; owns the
  short authorization transaction described in §6.
- `require_minimum_role(*, access: LedgerAccess, minimum_role: Role) -> None`:
  one reusable in-memory comparison of an already-authorized context; raises
  insufficient-role on failure. It is not a replacement for the database lookup.
- `require_ledger_role(minimum_role: Role)`: FastAPI dependency factory returning
  the synchronous dependency described in §5. Its requirement is a server-code
  constant, validated when the factory is created; there is no implicit default.

Use the same Role definition for authorization and the existing `/me` response.
An invalid required role is a programming/configuration error. An invalid stored
role or impossible duplicate query result is an internal integrity error. Both
fail closed, produce no context, and map to sanitized 500 when encountered while
serving a request; neither is a routine membership denial.

## 4. Authoritative identity and membership lookup

Consume `get_external_identity` from PEI-011 unchanged. Never parse another token,
accept a generic claims dictionary, or construct identity from body/query/header
fields. Verify that `identity.issuer` exactly equals startup `trusted_issuer`
before database acquisition. A mismatch after the verifier is an internal
configuration defect, not an alternate issuer or an ordinary 401.

Resolve identity exclusively by the exact verified subject. Preserve case and
characters; do not trim, lowercase, parse as UUID, or link by email/display name.
Keep PEI-011's single configured issuer per deployment. Changing issuer against
an existing database still requires an explicit identity migration.

One parameterized joined SELECT performs the logical user resolution and the
membership lookup in one statement snapshot:

```sql
SELECT u.id AS user_id, m.ledger_id, m.role
FROM users AS u
JOIN ledger_memberships AS m ON m.user_id = u.id
JOIN ledgers AS l ON l.id = m.ledger_id
WHERE u.auth_subject = :verified_subject
  AND m.ledger_id = :requested_ledger_id;
```

The unique subject resolves at most one local user; the membership primary key
then resolves at most one `(user_id, ledger_id)` pair. The ledger join ensures
there is an actual referenced ledger without a separate global existence probe.
The query returns scalar columns so no previously loaded ORM role can substitute
for the database result. There is no read of all memberships followed by a Python
membership check, and no unrestricted ledger lookup before authorization.

No result means generic not-found, including all of these states:

- verified external identity has not been provisioned as a local user;
- local user exists but has no membership in the target ledger;
- membership was revoked;
- target ledger does not exist, or a broken reference yields no joined ledger.

Do not create users, refresh metadata, repair memberships, seed categories, or
call `/me` internally. Explicit `/me` remains the provisioning entry point. A
valid token without a local user remains authenticated but has no ledger access;
it receives 404, not 401. No response distinguishes that case from other absence.

For a result, validate the stored role, construct the context, and apply the
server-selected minimum role. Insufficient role is 403 **only after membership
has been established**. Do not filter role in SQL in a way that collapses a
present but insufficient membership into 404.

## 5. HTTP dependency and untrusted identifiers

The factory returns a normal synchronous FastAPI dependency with a shared
request-local resolver subdependency. That resolver accepts Request, the raw
`ledger_id` **path** string, and `Depends(get_external_identity)`. It resolves
membership with minimum viewer; the factory's wrapper enforces its captured
minimum role before returning the context to the handler. Clients cannot supply
or override that requirement. Multiple role checks share that one request's
membership transaction, while each wrapper enforces its own requirement.

Execution order for a matched protected route:

1. PEI-011 verifies credentials and supplies `ExternalIdentity`.
2. Check the trusted issuer guard and parse the target path UUID.
3. Create a fresh Session using the existing application engine.
4. Execute the authorization primitive, finish its transaction, and close Session.
5. Enforce the factory's required role and return `LedgerAccess`; only then may
   the handler call a tenant service.

There is no independent Session dependency that can run before authentication.
The complete synchronous database scope runs in the dependency's worker thread;
FastAPI documents that normal `def` dependencies use its
[thread pool](https://fastapi.tiangolo.com/async/#dependencies).

Approved UUID policy: accept the standard 36-character hyphenated representation,
case-insensitive hex, then normalize to a UUID object. Do not require UUID4: a
well-formed UUID's version is not a permission. Reject whitespace, braces, URNs,
compact unhyphenated forms, extra delimiters, oversized strings, and invalid hex.
Nil and other well-formed unknown UUIDs simply produce a membership miss.

Parse after authentication and return the same generic 404 on malformed ledger
IDs, without opening a database connection or echoing input. Use a plain path
string at this boundary so automatic UUID validation does not return a 422 body
containing the submitted value. Route matching still occurs before dependencies:
an encoded slash or a missing path segment that does not match a route may get
the router's ordinary 404; this design does not install a global router policy.

Body, query, cookies, alternate headers, and JWT profile fields cannot select
the authoritative local user, role, or authorized ledger. The target comes only
from the declared path and must match the verified subject's membership. A query
`ledger_id`, `X-Ledger-ID`, `user_id`, `sub`, or `role` never overrides that path
or the verified identity. SQL uses bound UUID/subject parameters, never string
interpolation. Credential syntax and signature handling remain PEI-011's concern.

## 6. Transactions, freshness, revocation, and concurrency

The HTTP adapter owns Session creation/closure. `require_ledger_access` requires
a fresh inactive Session without pending writes, owns one short transaction,
and returns only after it ends successfully. Passing a Session already in a
transaction or with pending ORM changes is an internal caller error. Do not
commit or roll back somebody else's business transaction.

Use the accepted engine's READ COMMITTED isolation and UTC convention. Establish
READ ONLY and both transaction-local timeout settings before any membership
query or other ORM-generated SQL. Reject an already-active or pending-write
Session before beginning or acquiring a connection; never flush it as part of
authorization. PostgreSQL tests must verify the actual transaction characteristics,
not only inspect configuration or SQL strings. Retain transaction-local lock
timeout 5 seconds and statement timeout 10 seconds. Existing pool checkout
and connection bounds remain 5 seconds. These bounds are not a total request
deadline. No INSERT/UPDATE/DELETE, ORM flush, or `FOR UPDATE/SHARE` is part of the
check. A failure inside that transaction rolls it back and yields no context.
A role-wrapper denial occurs after the read transaction has ended and never
reaches the handler.

The adapter neither supplies its Session to the handler nor starts a business
transaction. A later service owns its own transaction and receives the context
as a required argument. This deliberately provides request authorization, not
atomic coordination between permission revocation and a future business commit.
No general unit-of-work, request transaction middleware, or async database stack
is introduced. SQLAlchemy Sessions must remain local to one sequential execution
scope; they are not safe to share concurrently across workers/tasks.
[SQLAlchemy session ownership](https://docs.sqlalchemy.org/en/20/orm/session_basics.html#is-the-session-thread-safe-is-asyncsession-safe-to-share-in-concurrent-tasks).

**Revocation guarantee:** every new protected request performs a fresh database
authorization query. A membership deletion committed before that SELECT begins
produces 404. A role downgrade committed before it begins uses the downgraded
role and produces 403 where the new role is insufficient. Use the primary
database, not a replica with unbounded replication lag. This follows PostgreSQL's
[READ COMMITTED statement snapshots](https://www.postgresql.org/docs/17/transaction-iso.html#XACT-READ-COMMITTED).

**In-flight limit:** a request whose authorization SELECT precedes the revocation
commit may finish using its already-checked role, including after the commit.
An uncommitted deletion/downgrade does not revoke access. Finishing a read-only
authorization transaction does not lock the membership through later work. A
future requirement that no operation complete after revocation would need an
approved stronger locking/transaction contract; this design does not claim it.

There is no positive or negative membership cache, process-global Session,
ORM identity reuse across requests, Redis permission cache, or JWT role snapshot.
The existing JWKS cache stores verification keys, not membership authorization.

FastAPI's default reuse of the same dependency result **within one request** is
acceptable: it distributes the same immutable decision to that request's
dependants and expires with the request. It never avoids the next request's
database query. Different minimum-role dependencies must each enforce their own
requirement; a viewer dependency result cannot satisfy an owner requirement by
cache-key accident. See FastAPI's
[request-local dependency behavior](https://fastapi.tiangolo.com/tutorial/dependencies/sub-dependencies/#using-the-same-dependency-multiple-times).

Concurrent requests use independent Sessions/transactions; no application mutex,
user row lock, or ledger row lock serializes authorization. User A and User B
cannot share mutable authorization state. Request cancellation may allow an
already-running synchronous read to finish and close its Session; it cannot
produce provisioning writes or a persistent authorization grant.

## 7. HTTP status and non-disclosure policy

Use the existing `{error: {code, message, details}}` envelope with empty details.
Do not expose subjects, local IDs, target IDs, actual/required roles, SQL, or
validation input in error bodies.

| Condition | Status and behavior |
|---|---|
| Missing credentials or unsupported scheme | Existing 401 `authentication_required`, Bearer challenge; zero database checkout. |
| Invalid/tampered/expired token | Existing 401 `invalid_token`, Bearer challenge; zero database checkout. |
| Duplicate/malformed bearer header | Preserve accepted PEI-011 400 `invalid_request` and challenge; this is credential transport syntax, not a ledger denial. |
| Identity provider unavailable | Existing 503 `identity_provider_unavailable` and Retry-After; no database authorization. |
| Authenticated, malformed ledger UUID | 404 `not_found`, message `Not found.`, empty details; zero database checkout. |
| Authenticated, no joined user/membership/ledger result | The identical 404 envelope; no distinction between private and nonexistent targets. |
| Authenticated member, insufficient role | 403 `insufficient_ledger_role`, message `Insufficient ledger permission.`, empty details. |
| Authorization database unavailable or known transient database failure | 503 `authorization_unavailable`, message `Authorization unavailable.`, empty details, `Retry-After: 1`; no stale allow/deny decision. |
| Unexpected defect, invalid stored role, issuer mismatch, invalid caller contract | 500 `internal_error`, message `Internal error.`, empty details; fail closed. |

The required distinction is therefore **401 for failed authentication, 404 for
non-members, 403 for insufficient members**. Do not change PEI-011's accepted
400 syntax-error or 503 outage semantics to force every failure into that trio.

No 403/404/database-503 response includes a Bearer challenge or a provisioning
hint. All dependency error responses use `Cache-Control: no-store`, including
404 so a denial cannot be reused after access is granted. Apply no-store to the
existing typed authentication error handler too, preserving its status/body/
challenge and `/me` behavior. Do not introduce global exception or response
middleware for unrelated routes. Test probe successes also use no-store.

Using 404 to conceal forbidden resource existence is explicitly supported by
[HTTP semantics](https://www.rfc-editor.org/rfc/rfc9110.html#name-403-forbidden).
For a known foreign ledger and a random nonexistent ledger, return identical
status, envelope, and authorization-relevant headers, with no preliminary
existence query. No constant-time latency guarantee is claimed; database/index
timing and malformed-input parsing can differ. Do not manufacture sleeps.

Availability classification follows PEI-012's accepted distinctions: pool
checkout timeout; recognized acquisition failures; SQLSTATE class `08`,
`55P03`, `57014`, `40P01`, `40001`, `57P01`–`57P03`, `53300`, `53400`; or a
recognized invalidated driver connection. A no-SQLSTATE driver acquisition
failure is not permission to classify every later OperationalError as 503.
Arbitrary integrity/programming errors remain 500. Reuse the existing classifier
through a narrow shared database helper; add no retry loop or string matching.

## 8. Mandatory service boundary and later resource scoping

Every later ledger-scoped handler must declare the dependency with an explicit
minimum role and pass its returned context into the service. Tenant services
must require `access: LedgerAccess`; there is no optional context, `None`
bypass, `is_admin` flag, or alternate public entry point accepting only raw IDs.

Preserve the engineering spec's explicit `ledger_id` service argument. The
handler derives it from `access.ledger_id`, and the service checks equality
before SQL. A mismatch is a server contract defect, producing a sanitized 500
before resource access, not authority to switch ledgers. A future signature has
the form `operation(*, access: LedgerAccess, ledger_id: UUID, session: Session,
...)`. This is a contract illustration, not an API/resource implementation.

At each public service entry, enforce that operation's constant minimum role
through `require_minimum_role`; this prevents a write service from accepting a
context obtained from a viewer-only handler. It does not refresh authorization
or extend the context beyond its current request.

All resource queries use the authorized ledger, including lists, counts, joins,
updates, deletes, relationship validation, and later evidence downloads. For a
resource selected by ID, the first query must constrain both that ID and
`access.ledger_id`. Never fetch globally and check ownership afterward. A
foreign child ID under an authorized ledger returns the same not-found result
as an absent child. Do not query the foreign ledger to improve that error.

Check ledger membership/required role before child resource lookup. A viewer
calling an editor operation therefore receives 403 regardless of whether a
submitted child ID exists; an editor gets 404 when the child is outside the
authorized ledger. This keeps role denial independent of child existence.

The required typed argument, runtime scope/role preconditions, scoped SQL, code
review, and endpoint tests together prevent common accidental omissions. The
model alone cannot stop intentionally unscoped SQL or manually forged objects
inside trusted application code; no claim of database-enforced row security is
made. RLS, generic repository wrappers, route registries, and a policy engine are
not needed for this ticket. Each later resource ticket must prove its own
boundary usage; PEI-013 tests cannot certify APIs that do not yet exist.

`/me` is the accepted provisioning boundary, not a route selecting a target
ledger. Do not wrap it in this dependency or introduce circular provisioning.
Its internal category seeder retains its existing owner-constrained query and
transaction locking. Replacing that seeder or creating category APIs is not part
of PEI-013.

## 9. Privacy-safe diagnostics and audit scope

Emit one compact structured authorization diagnostic for a denied/failed check:
fixed event name, fixed outcome (`not_found`, `insufficient_role`, `unavailable`,
`internal_error`), a server-generated request ID, and duration. Ordinary allows
need no additional event. Use the same `not_found` reason for private/missing/
malformed targets; do not record an existence distinction through extra probes.

Never log the token, subject, email/display name, JWT/profile claims, raw path or
target UUID, query/body/header data, database URL, SQL parameters, exception
repr/traceback inputs, or a serialized LedgerAccess. Do not use attacker-selected
identifiers as log/metric labels or trust an inbound request ID. Keep SQL echo
off, parameter hiding on, and accepted HTTP/access-log suppression in place.

SECURITY.md §20 requires summarized failed-authorization records. The approved
diagnostics meet that observability purpose but are not transactionally durable
auditing. Add no audit-event table or outbox in PEI-013. A process crash or logging
failure can lose a record; authorization must never grant access because logging
failed. Persistent auditing remains separately scoped.

[ADR 0002](../../adr/0002-pei-012-provisioning-scope.md) approved audit-table
deferral for PEI-012 specifically. The user separately approved PEI-013's limited
extension, recorded in [ADR 0003](../../adr/0003-pei-013-authorization-diagnostics.md).
That clarification authorizes summarized diagnostics, not an audit-table or
outbox implementation.

## 10. Deterministic tests and acceptance evidence

Reuse existing synthetic signing keys, frozen verifier clock, mocked JWKS
transport, guarded `postgres_engine`/`provisioning_engine`, and owned-row cleanup.
Use real signatures through the actual HTTP dependency in integration tests;
do not override `get_external_identity` for the authorization acceptance path.
Unit tests may construct verified-identity fixtures to exercise the core guard.

Register three routes **only in a test-created application**, for example
`/_test/ledgers/{ledger_id}/viewer`, `/editor`, `/owner`, each with a fixed
server-defined role requirement. They return a minimal success sentinel/context
for assertions and exercise a test-local service precondition. They implement
no business mutation or resource CRUD. `create_app()` must expose none of these
routes in its route table or OpenAPI; add no production test-mode switch.

Use PostgreSQL 17 with the existing migrations and disposable local `pei_*_test`
database safety guards. Commit setup data so independent request Sessions see
it. Remove only test-owned rows in FK order. No SQLite or mocked membership
result is acceptance evidence for isolation, revocation, or concurrency.

| Area | Required proof |
|---|---|
| Authentication precedes authorization | Missing/invalid/expired token yields 401; malformed bearer transport retains 400; unavailable verification retains 503. No database checkout, handler, or service runs. Invalid token plus malformed/foreign ledger still fails authentication first on a matched route. |
| Role matrix | All nine stored-role/minimum-role pairs produce the exact allow/403 matrix. Missing membership produces 404 for all three requirements. A test route with both viewer and owner dependencies still rejects an editor, proving request-local reuse cannot weaken the requirement. Unknown stored/required roles fail closed, never downgrade to viewer; simulate an invalid stored result without weakening database constraints. |
| Subject-only identity | Case-distinct subjects remain separate; identical email/name never merges access; changing verified metadata does not change local identity or permissions. Authorization does not write metadata/timestamps. |
| Cross-tenant isolation | A accesses A and B accesses B; A→B and B→A are 404, byte-identical to an absent ledger's error envelope. A's owner role grants nothing on B. An intentional shared membership uses that ledger's own role, not a stronger role held elsewhere. |
| Malicious identifiers | Valid signed A token plus B user/ledger IDs or elevated roles in headers/query/body/profile metadata cannot alter the decision. A path still resolves A; B path is denied. Invalid hex, SQL-like text, whitespace, compact/URN/braced UUIDs and oversized strings receive generic 404 before checkout. Valid uppercase UUIDs normalize; nil/unknown UUIDs miss. Tampered token subject fails verification. |
| No provisioning side effects | Unknown verified subject, existing zero-membership user, revoked membership, malformed target, allowed request, and role denial leave all user/ledger/membership/category rows and timestamps unchanged. Missing local user is 404. An explicit later `/me` call still provisions normally. |
| Service contract | Required context cannot be omitted; wrong ledger/context pairing fails before any resource query; viewer context cannot enter an editor test service. No alternate raw-user-ID route or permission argument exists. These test-local checks demonstrate the contract without claiming later resource coverage. |
| Transactions/lifecycle | Actual runtime engine reports READ COMMITTED/UTC; authorization query runs READ ONLY with 5s/10s local timeouts. Session/connection is released on allow, denial, and exception. No ORM model/session escapes in LedgerAccess. Active/pending caller Session is rejected without committing its data. |
| Error/privacy behavior | Exact 401/403/404/503/500 envelopes, challenges and no-store; narrow acquisition versus statement failures; unexpected database defects remain 500. Direct core issuer mismatch fails before database acquisition/SQL. Token/subject/metadata/URL/raw-ID/exception sentinels never appear in logs or error bodies. |
| Baseline/scope regression | Existing `/me`, JWT, schema, and liveness tests pass. Production routes/OpenAPI have no test probes or new product endpoints; migration head is unchanged. |

Revocation/concurrency cases use separate database connections, committed
transactions, and explicit events. No sleep establishes ordering:

1. **Next-request revocation across apps:** obtain success with the same signed
   token through two application/engine instances. Delete the membership on an
   independent connection and wait for COMMIT to return. The next request to
   each instance is 404 with zero handler calls. The user, ledger, and other
   memberships still exist. No token replacement, TTL wait, restart, or `/me`
   call is needed. Repeat to detect positive caching.
2. **Role changes:** commit owner→viewer, then assert viewer success and
   editor/owner 403 using the unchanged token. Commit editor and then owner
   updates to prove fresh role reads in both directions. Delete/reinsert with
   viewer role and prove no negative cache or stale owner privilege survives.
3. **Uncommitted change:** delete/downgrade in a held transaction, issue an
   authorization query on another connection, then roll back. The still-committed
   role remains effective. Repeat with COMMIT; subsequent queries observe the
   change. These gates pin the declared visibility semantics.
4. **Already-authorized request:** a test wrapper pauses after the real
   authorization transaction has completed and before the test handler proceeds.
   Commit revocation independently. A second request must receive 404 while the
   first remains paused. Release the first; it may complete successfully under
   §6's explicit policy. The dependency must not keep a hidden row lock alive.
5. **Independent users:** gate A in test-only execution, require B to complete
   with B's context while A is held, then release A. Interleave allowed and
   denied requests through both app instances; identities and roles never cross.

Patch narrow test boundaries, not production pause hooks. Always release events
and join workers in `finally` with bounded waits, including failed assertions.
Avoid concurrent test teardown/migrations against the same guarded database.
Where a timeout path is tested, use a real PostgreSQL cancellable statement or
observed lock conflict; short test-local timeouts are acceptable only alongside
independent assertions of the production 5s/10s values.

Before implementation acceptance, run the complete backend unit suite, these
real PostgreSQL integration tests, relevant PEI-010–012 regressions, Ruff, and
strict mypy. Record exact commands, counts/skips and PostgreSQL version. Skipped
database cases leave acceptance incomplete. This design records required tests;
it does not claim any new test has run or passed.

## 11. Minimal implementation shape

The later implementation plan should keep changes limited to:

- `app/auth/ledger.py`: Role/LedgerAccess, minimum-role helper, core authorization
  query/transaction, and typed failures.
- `app/auth/ledger_http.py`: dependency factory, strict path parsing, scoped
  HTTP mapping, and private diagnostics.
- A small shared database error helper extracted from PEI-012's existing
  classifier; preserve that code's accepted behavior and regression tests.
- Minimal application error-handler wiring and no-store handling for typed auth
  failures; reuse the current engine/lifespan and import a shared Role definition
  into `/me` without changing its response.
- Focused unit/HTTP/PostgreSQL authorization tests and supporting documentation.

Do not rename the engine/settings subsystem merely because its current name
mentions provisioning. Do not change models/migrations, add dependencies or
configuration, register product routes, create a permissions registry, or build
PEI-014's reusable resource harness. These boundaries describe the proposed
change; they are not an implementation task list or authorization to execute it.

## 12. Approval record — 2026-09-30

The user approved all four decisions:

1. **Approved — context and role policy:** the three-field immutable LedgerAccess,
   explicit `viewer < editor < owner` minimum-role matrix, and mandatory service
   context with explicit matching ledger ID. Defer a separate capability system
   until a concrete non-hierarchical requirement exists.
2. **Approved — session and revocation policy:** a fresh short READ COMMITTED,
   READ ONLY authorization transaction, no membership cache/row locks, and the
   guarantee that committed revocation applies to the next authorization query.
   Already-authorized in-flight requests may finish; permission is not locked
   through a later business commit.
3. **Approved — error and identifier policy:** identical non-revealing 404s for
   malformed/nonexistent/inaccessible ledgers and unprovisioned local identity;
   standard hyphenated UUID input; 403 only for known insufficient members;
   unchanged PEI-011 400/401/503 distinctions; and scoped no-store responses.
4. **Approved — audit scope clarification:** privacy-safe summarized diagnostics
   without a persistent audit table/outbox for PEI-013, and record that limited
   extension separately from PEI-012's accepted ADR.

**Approved implementation clarification:** establish READ ONLY and transaction-local
timeout settings before any membership query or other ORM-generated SQL. Reject
an already-active or pending-write Session. PostgreSQL tests must verify the
actual transaction characteristics. This requirement is incorporated into §6 and
the [implementation plan](../plans/2026-09-30-pei-013-ledger-authorization.md).

No design decisions remain open. Implementation planning and the narrow ADR
record are authorized; implementation and PEI-014+ work remain unauthorized.
