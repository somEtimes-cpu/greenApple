# PEI-020 — Category Schema and API

Status: Approved with required planning clarifications and conditional-plan corrections; see §18. Tasks 1–4 implementation authorized by the user on 2026-10-04 after baseline confirmation.
Date: 2026-10-04.
Execution record: the user-named accepted PEI-015 predecessor is
`8342518fe1ec5e937335a19ebd7da8f99fcc98a3`, confirmed against the PEI-015 branch
and unchanged runtime source. Documentation-only descendants are preserved.
The unresolved-acceptance statements below describe the earlier planning record,
not an additional product decision or a change to approved requirements.

Baseline: the **final accepted PEI-015 commit after correction re-review**. That
acceptance has not been established in this session. The inspected working
snapshot is `8342518fe1ec5e937335a19ebd7da8f99fcc98a3`, an immediate-predecessor
candidate, not an asserted accepted baseline. Reconcile this design and the
branch with the final accepted commit before execution.
Following the user's instruction to continue, a provisional plan may document
this exact verified source baseline without asserting missing acceptance. The
only subsequent committed changes are documentation (this design and the local
demo guide); backend/frontend source is unchanged. Do not modify PEI-015 or
perform its re-review as part of this ticket.

## 1. Objective, authority and scope

Make the existing Category table the first production ledger-scoped resource,
with an explicit access boundary and tests against its real SQL:

```text
verified ExternalIdentity → fresh membership lookup → LedgerAccess
    → explicit minimum role → ledger-scoped category operation
```

Authority is [AGENTS.md](../../../AGENTS.md),
[CODEX_START_HERE.md](../../../CODEX_START_HERE.md),
[DESIGN.md](../../../DESIGN.md) §§37–38,
[V1_ENGINEERING_SPEC.md](../../../V1_ENGINEERING_SPEC.md) §§4–6.4, 10, 13,
[SECURITY.md](../../../SECURITY.md) §§3–6, 15, 19–20, 25, and
[IMPLEMENTATION_PLAN.md](../../../IMPLEMENTATION_PLAN.md), PEI-020.

Foundation artifacts and actual implementations inform this design:

| Ticket | Artifacts |
|---|---|
| PEI-010 | [Design](2026-09-28-pei-010-user-ledger-membership-design.md), [plan](../plans/2026-09-28-pei-010-user-ledger-membership.md), identity models/migration/tests. |
| PEI-011 | [Design](2026-09-28-pei-011-external-jwt-verifier-design.md), [implemented plan/evidence](../plans/2026-09-29-pei-011-external-jwt-verifier.md), real verifier and HTTP extraction. |
| PEI-012 | [Design](2026-09-30-pei-012-me-provisioning-design.md), [plan](../plans/2026-09-30-pei-012-me-provisioning.md), [validation](../../validation/pei-012.md), [sequencing ADR](../../adr/0002-pei-012-provisioning-scope.md), category/seeder/provisioning code. |
| PEI-013 | [Design](2026-09-30-pei-013-ledger-authorization-design.md), [plan](../plans/2026-09-30-pei-013-ledger-authorization.md), [validation](../../validation/pei-013.md), [diagnostics ADR](../../adr/0003-pei-013-authorization-diagnostics.md), role dependency/service and transaction tests. |
| PEI-014 | [Design](2026-10-01-pei-014-cross-tenant-authorization-test-harness-design.md), [plan](../plans/2026-10-01-pei-014-cross-tenant-authorization-test-harness.md), [validation](../../validation/pei-014.md), [tenant isolation guide](../../testing/tenant-isolation.md), corrected ownership fixtures and assertions. |
| PEI-015 | [Design](2026-10-02-pei-015-frontend-login-session-design.md), [plan](../plans/2026-10-02-pei-015-frontend-login-session.md), [correction evidence](../../validation/pei-015.md), [session guide](../../testing/frontend-auth.md); acceptance remains conditional as stated above. |

There are no separate PEI-010/011 validation documents in this checkout. Their
plans, implementation and tests supply the available records. Historical pass
counts are not new PEI-020 evidence.

Recommend **backend API, contracts and tests only**. The ticket does not assign
frontend work; the specification's eventual `/categories` screen does not make
it necessary here. No frontend edits, placeholders, transactions/allocations,
payment methods, evidence, reimbursements, targets, reports, personalization
tables, invitations, RLS, audit table/outbox or generic repository/policy engine.
No new dependency, service or schema migration is needed for the proposal.

One necessary compatibility decision is explicit: editable defaults conflict
with PEI-012's existing full-manifest recovery checks. §4 proposes a narrowly
approved change to those checks; it does not silently redefine provisioning.

## 2. Actual Category baseline

The source of truth is [Category](../../../backend/app/models/category.py),
[migration 20260930_0002](../../../backend/alembic/versions/20260930_0002_categories.py),
[the manifest/seeder](../../../backend/app/categories/defaults.py),
[portable model tests](../../../backend/tests/test_categories.py) and
[PostgreSQL category tests](../../../backend/tests/test_categories_postgres.py).

Every column is NOT NULL. Migration head is `20260930_0002`, following
`20260928_0001`; the category revision creates no backfill.

| Column | Actual persistence and defaults |
|---|---|
| `id` | SQLAlchemy `Uuid`, PostgreSQL UUID primary key. Application UUID4 default; no database UUID default in the migration. The seeder supplies UUID4 explicitly. |
| `ledger_id` | Direct UUID FK to `ledgers.id`; no ON DELETE CASCADE or custom ON UPDATE action. PostgreSQL default NO ACTION applies. |
| `name` | `VARCHAR(100)`; check `length(trim(name)) > 0`. Database trimming in this check does not normalize the stored value. |
| `direction_scope` | `VARCHAR(16)`; named CHECK allows exactly `outflow`, `inflow`, `both`; no default. |
| `is_system` | BOOLEAN, database default false. |
| `is_active` | BOOLEAN, database default true. |
| `sort_order` | PostgreSQL INTEGER, database default 0; no nonnegative or uniqueness constraint. |
| `created_at` | TIMESTAMPTZ, database default `now()`. |
| `updated_at` | TIMESTAMPTZ, database default `now()`; **no automatic update trigger or ORM onupdate**. Writers must update it explicitly. |

`ux_categories_ledger_lower_name` is a **unique expression index** on
`(ledger_id, lower(name))`, not a named SQL UNIQUE constraint. It covers active
and inactive rows, every direction and both system flags. The same name is
allowed in different ledgers; a different direction or inactive state does not
free a name within one ledger. PostgreSQL's configured lower/collation semantics
are authoritative. The index does not trim, Unicode-normalize or Python-casefold.
Its ledger prefix already supports scoped lookup; no redundant index is proposed.

The database enforces types, nullability, name length/nonblank check, enum values,
FKs, UUID uniqueness and ledger/name uniqueness. It does **not** enforce trimmed
storage, automatic timestamp advancement, reserved names, immutability of system
rows, exactly one usable Unclassified per ledger, or application edit permissions.
Those require the accepted provisioning invariant plus the services below.

The current manifest is exactly:

| sort_order | name | direction_scope | is_system |
|---:|---|---|---|
| 0 | Unclassified | both | true |
| 10 | Food | outflow | false |
| 20 | Grocery | outflow | false |
| 30 | Gifts | outflow | false |
| 40 | Health/Medical | outflow | false |
| 50 | Home | outflow | false |
| 60 | Transportation | outflow | false |
| 70 | Personal | outflow | false |
| 80 | Investment | outflow | false |
| 90 | Utilities | outflow | false |
| 100 | Travel | outflow | false |
| 110 | Insurance | outflow | false |
| 120 | Subscription | outflow | false |
| 130 | Rent | outflow | false |
| 140 | Other | outflow | false |
| 150 | Paycheck | inflow | false |
| 160 | Bonus | inflow | false |
| 170 | Interest | inflow | false |
| 180 | Reimbursement | inflow | false |
| 190 | Refund | inflow | false |
| 200 | Other Income | inflow | false |

All 21 are initially active. This table documents the existing constant, not a
second implementation manifest. Only Unclassified is system-protected.

The internal seeder checks resolved owner membership, locks that ledger row,
inserts the manifest with expression-index `ON CONFLICT DO NOTHING`, then checks
the complete manifest. It owns no transaction/commit. Repeats preserve existing
IDs, timestamps, spelling/case, ordering, inactive non-system defaults and extras.
Wrong scopes/system flags or inactive Unclassified produce provisioning conflict.
`check_default_categories` applies the complete check without the ledger lock.

Existing tests cover these constraints, idempotent seeds, rollback on conflict,
owner precondition, migration preservation and metadata parity. PEI-012's separate
concurrency tests cover 20 seed calls and competing case-insensitive inserts.
They do not yet prove public category API behavior or resource isolation.

## 3. Category semantics and lifecycle

TransactionItem describes what was purchased; TransactionAllocation assigns
financial value; Category is the ledger-scoped classification target referenced
by that allocation. A category is not a merchant, tag, product, reimbursement
group or payment method. Category names such as Refund do not implement refund
accounting. No hierarchy, parent IDs, nested taxonomy or financial computation.

At creation, a non-system category may have `outflow`, `inflow` or `both` scope.
Recommend **direction_scope immutable after creation in V1**, even a no-op field
submission in PATCH. Widening outflow/inflow to both could preserve historical
compatibility, but adds a transition policy without a current product need.
Unrestricted narrowing/reversal risks later allocations. To correct scope now,
deactivate the category and create a distinct category; preserving the same name
requires explicitly renaming the old non-system category first. Never silently
merge/reassign IDs or rewrite historical references.

Recommend no hard deletion, including for currently unreferenced rows. Removal
means `is_active=false`; reactivation restores the same ID. This satisfies the
spec's historical-reference requirement without introducing unimplemented tables
or a changing reference-count policy. Future allocation/mapping tickets must use
FKs, allow historical reads of inactive categories, and separately define which
inactive categories may be selected for new financial writes. PEI-020 does not
pretend to enforce constraints on tables that do not exist.

Renaming changes the current label for the same classification ID. It does not
preserve a historical label snapshot or merge monetary history; those behaviors
are not promised. Inactive rows can still be renamed/reordered/reactivated by
an editor. Names remain reserved while inactive.

`is_system` means application-owned invariants, not provenance as a default.
**All system rows reject all valid PATCH and DELETE operations**, including
rename, deactivate/reactivate, reorder and requests repeating current values.
No owner override. This freezes Unclassified's name, both-direction scope,
active flag and initial order. Schema-invalid submissions still get validation
errors before any row is inspected (§8).

Client creation always sets `is_system=false`, `is_active=true`. The case-
insensitive name Unclassified is reserved for the internal system seed, including
when a corrupted ledger lacks that row; ordinary creation/rename cannot disguise
a user category as the fallback. Existing provisioned system IDs are retained.
No operation may toggle system ownership. The other 20 defaults are ordinary
editable categories, not a protected built-in taxonomy.

## 4. Default editing versus /me recovery: approved amendment and clarification

The current [provisioning service](../../../backend/app/provisioning/service.py)
calls the full seeder on every `/me` for a sole-owner private ledger. For other
owned ledgers it checks the full manifest. Consequently:

- Rename Food to Dining in the private ledger: the next `/me` can insert a new
  Food row, undoing the intended removal of that default name.
- Rename Food in a shared/multiple-membership owner case: the next `/me` returns
  `409 provisioning_state_conflict` because Food is missing.
- A renamed default's old name reused with another scope can also make `/me`
  fail its manifest compatibility check. Category GET avoiding the seeder alone
  would not solve this; PEI-015 bootstraps through `/me`.

Three alternatives were considered:

| Alternative | Consequence |
|---|---|
| Keep PEI-012's full recovery policy and prohibit default renaming | Avoids a provisioning change but makes ordinary non-system defaults permanently special, contrary to the intended editable category resource. Not recommended. |
| Add a durable initial-seeding marker/seed-identity mapping | Can distinguish customization from incomplete recovery, but needs schema/migration/backfill decisions and additional state. Unnecessary for an atomic first-provisioning path. |
| Keep full seeding for a newly created ledger; stop reconstructing user-editable defaults in established ledgers | **Recommended**, with an explicit narrow ADR amendment to PEI-012 recovery. No schema change. |

Required approval clarification: this amendment changes ordinary-default
manifest recovery/validation only within ledger states already eligible under
PEI-012. Preserve its user/membership/ledger graph classification, ambiguity,
shared/non-owner handling, no-additional-ledger decisions, and refusal to infer
or repair ownership. Do not broaden accepted graph topologies. Add a narrowly
named `check_system_fallback_category` for the reduced check; keep
`check_default_categories` a full-manifest checker with unchanged semantics.
Mechanically, run the existing graph classification unchanged first: retain
structural validation, membership counts, branch predicates and conflict guards
before category-manifest work. A rejected graph must fail before the new checker
runs, regardless of whether its categories are valid. Only substitute category
validation inside an already accepted branch; category validity cannot promote
a shared/ambiguous/non-owner graph or authorize an additional ledger.

The approved amendment, with the later clarification applied, is precise:

1. New local user, or existing user with zero memberships: preserve PEI-012's
   user serialization, atomic ledger/owner creation and full 21-row seed. The
   original full-manifest internal seeder remains available for that purpose,
   with its same idempotency, locking and rollback behavior.
2. Existing memberships: do not insert missing ordinary defaults or require their
   original names/scopes. Preserve metadata refresh, stable membership response,
   timezone/currency checks and the no-additional-ledger rule.
3. Where `/me` already validates an **owned** ledger, check only that its single
   case-insensitive Unclassified row exists, is system-owned, active, and `both`.
   Every established accepted owner-ledger branch is check-only, including the
   sole-owner private case: missing or incompatible fallback is
   `409 provisioning_state_conflict`, with no automatic repair or partial writes.
   Do not validate ordinary names against the manifest.
   Non-owner memberships remain outside provisioning repair/check ownership.
4. Existing empty/partially populated owner ledgers therefore no longer receive
   automatic ordinary-default recovery. A ledger with valid Unclassified and
   no ordinary defaults is valid customized state within an already accepted
   graph. Missing fallback needs an explicit repair decision outside this API;
   automatic reconstruction would require a separately approved design amendment.
   Do not infer eligibility from display names, category counts,
   timestamps or first membership.

This revises the specific accepted recovery expectations, not JWT identity,
membership authorization, frontend session behavior or atomic initial seeding.
Record the approved policy in a new ADR during authorized implementation; retain
historical PEI-012 evidence and explicitly identify superseded recovery tests.
Do not ship rename while leaving the next login broken.

The conditional-plan correction removes the unapproved interpretation allowing
private-ledger fallback repair. No system-fallback insertion helper is authorized.
The new checker is read-only, and the existing full-manifest checker/seeder retain
their meanings. Within `/me`, full seeding occurs only for a newly created ledger.
No additional graph topology becomes accepted or repairable.

Category GET/POST/PATCH/DELETE never invoke any seeder or provision an unknown
subject. API calls do not continuously verify/repair the entire ledger taxonomy.
In normal provisioned state, first provisioning plus protected mutation rules
preserve the fallback. Neither `/me` nor category endpoints repair a missing or
incompatible fallback in an established ledger.

## 5. Authorization and role policy

Use unchanged `require_ledger_role("viewer")` for GET and
`require_ledger_role("editor")` for POST/PATCH/DELETE. Service entry points repeat
the same explicit minimum-role check against their supplied LedgerAccess.

| Operation | viewer | editor | owner |
|---|---|---|---|
| List active/inactive categories | allow | allow | allow |
| Create ordinary category | 403 | allow | allow |
| Rename/reorder ordinary category | 403 | allow | allow |
| Deactivate/reactivate ordinary category | 403 | allow | allow |
| Change a system category | 403 | 409 protected-state conflict | 409 protected-state conflict |

There is no owner-only category operation. No detail endpoint is proposed; if one
is later added, reading would use viewer. Hard deletion has no role because it
does not exist. Request fields, JWT roles, headers and permission on another
ledger cannot choose these requirements.

Every request resolves the local user by exact verified subject and freshly reads
the requested ledger's committed membership. No role cache or `/me` authorization
shortcut. A committed revocation/downgrade takes effect on the next authorization
lookup with the same token. PEI-013's already-authorized in-flight request may
finish; the resource transaction does not introduce a membership lock or promise
stronger revocation semantics.

## 6. Small REST surface

Retain the four endpoints already specified in V1_ENGINEERING_SPEC §13. DELETE
adds no physical deletion path: it is a bodyless deactivation convenience.
PATCH also supports deactivation, reactivation and one-row ordering changes.
No separate detail, activate, deactivate, reorder, bulk edit or seed endpoint.

| Endpoint | Minimum role | Request | Success | Semantics |
|---|---|---|---|---|
| `GET /api/v1/ledgers/{ledger_id}/categories` | viewer | Optional `status=active\|inactive\|all`; default active | 200 `CategoryListResponse` | Read only; repeated calls reflect committed state. |
| `POST /api/v1/ledgers/{ledger_id}/categories` | editor | `CategoryCreate` | 201 `CategoryResponse` | One ordinary active category; unique-name conflicts are 409, not upsert. |
| `PATCH /api/v1/ledgers/{ledger_id}/categories/{category_id}` | editor | `CategoryPatch` | 200 `CategoryResponse` | Absolute assignments of supplied mutable fields only. |
| `DELETE /api/v1/ledgers/{ledger_id}/categories/{category_id}` | editor | No body | 204, empty body | Set inactive. Already-inactive ordinary row remains 204 with no timestamp change. Missing/foreign stays 404. |

All responses produced by these operations, including auth/validation failures,
explicitly use `Cache-Control: no-store` for
this private mutable metadata. This is this resource's policy, not a universal
success assertion added to the PEI-014 harness. No ETag, conditional request,
Location URL pointing to a nonexistent detail route, or pagination contract.

POST is not replay-idempotent: retrying a committed name returns 409. A lost
response never justifies returning an arbitrary existing row as the result of
creation. The caller can explicitly list/reconcile its own ledger. PATCH uses
absolute assignments and is idempotent in the absence of intervening changes;
an exact repeat/no-op preserves `updated_at`. DELETE is idempotent deactivation.
Neither service nor frontend gains generic automatic mutation retries.

## 7. Request/response models and list behavior

Use strict Pydantic DTOs separate from SQLAlchemy entities; unknown fields are
forbidden. Public success models are frozen snapshots, not live ORM objects.
Request strictness includes rejecting boolean-as-integer and string coercion;
see [Pydantic strict validation](https://pydantic.dev/docs/validation/latest/concepts/strict_mode/).

| Model | Fields |
|---|---|
| `CategoryCreate` | Required `name`, required `direction_scope`; optional `sort_order`, default 0. No other writable fields. |
| `CategoryPatch` | Optional-by-omission `name`, `sort_order`, `is_active`; at least one must be supplied. |
| `CategoryResponse` | `id`, `name`, `direction_scope`, `is_active`, `is_system`, `sort_order`, `created_at`, `updated_at`. |
| `CategoryListResponse` | Exactly `{"categories": [CategoryResponse, ...]}`. Empty list is valid. |

Do not expose `ledger_id` redundantly, local user IDs, subjects, owners, membership
roles, constraint names or internal seed status. The requested authorized path
defines the ledger. ID, scope, system flag and timestamps are read-only public
fields; server-generated timestamps serialize as timezone-aware UTC ISO 8601.

Validation rules:

- Name: strict string; trim leading/trailing Unicode whitespace using Python's
  ordinary `str.strip()`, then require 1–100 Unicode code points. Preserve case,
  accents, internal spaces and punctuation. Reject remaining control characters
  (including NUL) and surrogate code points so valid API input cannot cause
  PostgreSQL text-encoding errors. No NFC/NFKC, accent folding, casefold storage,
  internal-space collapse or taxonomy aliasing.
- Direction: exactly `outflow`, `inflow`, `both`, case-sensitive; mandatory at
  creation. PATCH cannot contain direction_scope, even unchanged.
- sort_order: strict JSON integer in PostgreSQL INTEGER range
  `-2147483648..2147483647`. Negative and duplicate orders are allowed. No floats,
  booleans, strings, auto-renumbering or unique rank assumption.
- is_active: strict JSON boolean, PATCH only; creation is always active.
- Explicit null is invalid for every request field. Omission in PATCH means
  unchanged; `{}` is a sanitized 422, not an implicit no-op command.
- `id`, `ledger_id`, `is_system`, timestamps, user/role fields and any other keys
  are rejected rather than silently ignored. A non-object JSON body is invalid.
- POST/PATCH use `application/json` (optional charset parameter). Unsupported
  media type yields 415. Malformed JSON or schema validation yields sanitized
  422. DELETE rejects a nonempty body with 422. Unknown/duplicate query keys or
  values outside the list status enum yield 422 after authorization.

POST/PATCH have a fixed **4,096-byte request-body limit**, measured as received
bytes before UTF-8 decoding or JSON parsing. This comfortably holds the allowed
fields, including a 100-character name represented with JSON Unicode escapes.
It is an application boundary, not an environment option or presumed proxy limit.
After authentication/authorization and target parsing, consume `Request.stream()`
incrementally. Check accumulated size plus the next chunk before appending; stop
immediately when the limit would be exceeded. Retain at most 4,096 body bytes;
do not concatenate an oversized chunk or first call `body()`/`json()`. An ASGI
server may itself deliver a larger single chunk; do not retain or copy it into
an application buffer, and do not claim to control transport-layer allocation.

A valid Content-Length above the limit can reject early, but an absent, chunked
or understated length cannot bypass counting the actual stream. Do not drain
the remaining request body into memory after rejection. Reject unsupported
Content-Encoding with 415; do not add request decompression. DELETE's bodyless
check likewise stops on the first nonempty chunk instead of buffering its body.
Oversize is 413 `request_body_too_large`, fixed message `Category request too
large.`, empty details, no-store, no Bearer challenge, and no category Session or
write. Authentication/ledger/role errors retain their earlier precedence.

For list, the exact SQL order is:

```text
is_active DESC, sort_order ASC, lower(name) ASC, id ASC
```

Use the database's lower/collation rules consistently, not a Python re-sort.
UUID is the final stable tie-breaker. Stability means deterministic order for
unchanged rows in the same database, not identical locale ordering across all
possible deployments. The active-only default includes the shared Unclassified;
`status=all` includes active before inactive, and `status=inactive` gives only
inactive rows. No direction filter/search/count/pagination is needed at expected
personal-ledger category cardinality. If scale changes, revise the contract
explicitly; never silently truncate the list.

Unclassified's order is protected, but it is not specially pinned above every
user category: an explicit lower sort value may precede it. This avoids a hidden
ordering rule. The initial 21 rows retain their existing manifest order.

## 8. Non-revealing errors and validation order

Use the existing global envelope with fixed messages and empty details:

```json
{"error":{"code":"not_found","message":"Not found.","details":{}}}
```

Resource missing/foreign/malformed UUID uses that same 404 envelope, identical
to inaccessible-ledger denial. No category-specific not-found wording is needed.

| Condition | HTTP / code |
|---|---|
| Missing/wrong auth scheme | Existing 401 `authentication_required` |
| Invalid token | Existing 401 `invalid_token` |
| Malformed auth transport | Existing 400 `invalid_request` |
| Unavailable verifier | Existing 503 `identity_provider_unavailable` |
| Unknown local subject, inaccessible/revoked/nonexistent/malformed ledger | Existing 404 `not_found` |
| Known member, insufficient required role | Existing 403 `insufficient_ledger_role` |
| Authorization database unavailable | Existing 503 `authorization_unavailable` |
| Valid authorized operation, category absent/foreign/malformed UUID | 404 `not_found` / `Not found.` |
| Invalid JSON, schema, filter or disallowed fields | 422 `validation_error` / `Invalid category request.` |
| Unsupported POST/PATCH content type | 415 `unsupported_media_type` / `JSON content required.` |
| Unsupported request content encoding | 415 `unsupported_media_type` / `JSON content required.` |
| POST/PATCH body exceeds 4,096 received bytes | 413 `request_body_too_large` / `Category request too large.` |
| Duplicate or system-reserved name in this ledger | 409 `category_name_conflict` / `Category name is unavailable.` |
| Valid mutation targeting a system row in this ledger | 409 `category_system_immutable` / `System category cannot be changed.` |
| Recognized resource database availability failure | 503 `category_unavailable` / `Category operation unavailable.` |
| Unexpected programming/integrity/serialization failure | 500 `internal_error` / `Internal error.` |

Keep PEI-011's existing WWW-Authenticate challenges on its 400/401 auth failures;
there is none on category validation, 403/404/409 or resource 503. Preserve
verifier Retry-After; authorization/resource 503 uses `Retry-After: 1`.
No raw validation input, field values, exception messages or SQL diagnostics.

Required processing order:

Category routes capture `category_id` and all category query parameters as raw
Request input, not FastAPI UUID/constrained Path/Literal/Enum/typed Query
parameters. Read `request.path_params["category_id"]` and
`request.query_params.multi_items()` in the authorized handler; preserve repeated
keys for manual rejection. No category validation dependency may execute before
PEI-011/013. OpenAPI descriptions document the contract without enabling early
framework validation; internal parsed service types remain permitted.

1. PEI-011 verifies authentication. PEI-013 parses ledger UUID and establishes
   membership/minimum role. Ledger UUID policy remains its exact 36-character
   hyphenated hexadecimal policy; malformed targets do not acquire a DB connection.
2. For item mutations, parse category ID using the same UUID representation
   policy, after authorization and before opening a resource Session. Invalid
   category ID has already incurred the legitimate membership lookup, but causes
   no category checkout/query. Nonmembers never reach this step.
3. Parse/validate the operation's query/body after the access dependency succeeds.
   For POST/PATCH, avoid framework body parsing that could return raw validation
   output before authentication: use the Request in the authorized handler and
   the bounded stream reader and strict DTO boundary there. Keep blocking SQLAlchemy work off the async
   event loop: after authorized async body reading, dispatch the synchronous
   resource operation to a worker that owns its Session. Document DTO request bodies/errors in OpenAPI
   explicitly. Do not replace global FastAPI validation for unrelated routes.
4. Open the resource Session and make the ledger-scoped query. Missing/foreign
   target wins over name-conflict/system checks requiring an actual category.
   Then apply system policy, reserved-name policy and the mutation.

A viewer's mutation returns 403 regardless of category existence. An editor's
well-formed foreign and nonexistent ID requests both return the same 404. An
invalid body can get 422 for either ID before lookup; compare equivalent valid
requests in the existence-leak tests. No constant-time response promise is made.

## 9. Names, uniqueness and concurrent creation

API writes store `" FOOD "` as `"FOOD"`; `"Food"`, `"food"` and that trimmed form
therefore conflict within one ledger. Case-only rename of the same ordinary row
is allowed and is a real label change. Identical names in A and B remain valid.
Deactivation does not release the name; reactivate or explicitly rename the old
category instead of creating a second row with its retained name.

PostgreSQL's existing expression index is the final arbiter. Do not use a
preflight SELECT as uniqueness enforcement, Python casefold equivalence, a
partial-active index or direction-dependent uniqueness. A create uses INSERT;
it never upserts or merges a conflicting category. Reserved-name checking is a
separate fixed system-name rule, with the same safe name-conflict response.

Two transactions inserting equivalent keys contend in the unique index. If the
leader commits, the waiter fails uniqueness; if it rolls back, the waiter may
insert. Thus, without an intervening rename, at most one equivalent creation
commits. Map only SQLSTATE `23505` with diagnostic constraint/index name
`ux_categories_ledger_lower_name` to the intended 409; other integrity failures
are not expected name conflicts. The index name stays internal.
[PostgreSQL unique-index arbitration](https://www.postgresql.org/docs/17/index-unique-checks.html)
defines the wait/recheck behavior.

The normal successful race has one 201 and one 409. A real timeout/outage can
instead produce 503; never claim its outcome is a duplicate without evidence.
The deterministic acceptance race releases the leader within the configured
timeout and requires the precise 201/409 result.

No migration rewrites old rows. The accepted seeder produces trimmed names, but
the baseline schema permits externally inserted `" Food "`. Such legacy/manual
values remain as stored and are not retrospectively equated by `trim` in the
index. API normalization guarantees apply to API writes; any discovered legacy
cleanup needs an explicit, conflict-aware repair decision, not an automatic GET
or migration rewrite. Unicode-equivalent spellings need not be equal unless
PostgreSQL's existing index considers them equal.

## 10. Service boundary and transaction ownership

Introduce small category-resource services alongside the internal provisioning
seeder; no generic repository or permission framework. The logical interfaces
require only the authenticated context and operation data:

- `list_categories(*, access: LedgerAccess, session: Session, status)`.
- `create_category(*, access: LedgerAccess, session: Session, data: CategoryCreate)`.
- `update_category(*, access: LedgerAccess, session: Session, category_id: UUID, data: CategoryPatch)`.
- `deactivate_category(*, access: LedgerAccess, session: Session, category_id: UUID)`.

Do not accept a second ledger_id, raw user ID, role, generic claims dictionary or
client authorization context. The route supplies only PEI-013's result. These
services require viewer/editor at entry; direct callers cannot bypass the role
check. Trusted server code must not manufacture LedgerAccess to avoid membership
lookup; its frozen type is not a cryptographic capability.

List WHERE is always `Category.ledger_id == access.ledger_id`, plus the requested
active filter. Targeted reads and writes always include **both** category ID and
that ledger predicate. Never `session.get(Category, id)` or global lookup followed
by a Python ownership comparison. Updates explicitly retain both predicates;
do not accidentally turn a scoped read into an ORM primary-key-only UPDATE.
Creation derives its ledger_id solely from access. No cross-tenant fallback query.

The HTTP layer opens/closes a fresh Session only after authorization and
validation, in the same worker that uses it; each service owns its own single
transaction. Reuse the existing
engine/pool, without renaming its `provisioning_engine` application-state key as
unrelated cleanup. The authorization transaction is already complete and closed.

Reject an active, failed or pending-write Session, including a Session bound to
an already-active Connection, without flushing/committing/rolling back caller
work. Establish READ COMMITTED with READ ONLY for list or READ WRITE for mutation,
and transaction-local 5s lock/10s statement timeouts, using driver SQL before any
ORM-generated statement. Existing UTC, 5s connect and 5s pool limits remain.
Verify actual PostgreSQL characteristics and reset on pooled reuse in tests.

For PATCH/DELETE, select and lock **only the scoped category row** FOR UPDATE,
then check system protection and calculate the supplied-field changes. This
serializes edits to that row without a ledger-wide mutex. Perform an explicitly
scoped UPDATE only if a stored value changes. Creation/list need no category
row lock; ordinary API operations never lock membership rows or invoke the seed
ledger lock. Operations on different categories/ledgers can proceed independently.

On real change set updated_at with PostgreSQL `statement_timestamp()` at the
UPDATE; preserve created_at. No-op PATCH/repeated DELETE preserves both. List
never changes timestamps. No other category is renumbered or updated.

Materialize and validate detached public DTOs while the transaction is open.
Serialization to private bytes may also happen before commit to expose encoding
failures inside the transaction, but these bytes are not an HTTP success response.
Only after commit returns successfully may the service return its result and the
HTTP layer construct/emit Response or JSONResponse with 200/201/204. No success
object, headers, ASGI response-start, streaming yield or background task may
escape before commit confirmation. A failed or uncertain commit discards any
prepared DTO/bytes and follows the safe error path. No ORM model/Session escapes.
Route response models still document the public DTOs in OpenAPI; no generic
prepared-response framework is necessary.

## 11. Update concurrency, rollback and availability

No version column, ETag, If-Match or lost-update detection in V1. A row lock makes
the read/check/change sequence coherent, but does not detect a user's stale form.
For a conflicting field, the later serialized committed assignment wins. Apply
only PATCH's supplied fields, so a concurrent name edit and active-flag edit do
not overwrite each other's unrelated fields. Name collisions across two rows
still use the unique index and safe 409.
[READ COMMITTED row-update behavior](https://www.postgresql.org/docs/17/transaction-iso.html#XACT-READ-COMMITTED)
supports this deliberately limited contract.

Deactivation versus reactivation follows the same serialization; it is not a
permanent tombstone. A replay after somebody else's edit can override that field,
which is why automatic mutation retries are not introduced.

Any exception before confirmed commit rolls back all this operation's changes,
including updated_at. A failed unique rename must not leave other PATCH fields
changed. Prepare no successful response before commit confirmation. A driver
failure during COMMIT can leave outcome uncertain: return the safe failure,
perform no compensating delete, and let an explicit list/retry reconcile. Never
promise that a network/commit failure implies no category was created.

Reuse `database_unavailable` unchanged: connection/pool acquisition is classified
at acquisition, and subsequent errors use its narrow SQLSTATE/invalidated-driver
rules. Recognized connection, lock/statement timeout, deadlock/serialization and
resource-unavailable failures map to resource 503. Do not broaden it so every
OperationalError, IntegrityError, FK/check violation or programming error is 503.
Expected name conflicts are handled separately by exact SQLSTATE/index identity;
other constraints/configuration/serialization defects are sanitized 500.
Cancellation propagates through cleanup; it is not rewritten as a generic 500.

## 12. Isolation proof using the real resource

Use the accepted `tenant_scenario`, `tenant_client`, `token_for`, exact-ID/privacy
assertions and committed role-change helpers. Primary HTTP tests use locally
signed tokens, the real PEI-011 verifier with mocked JWKS transport, real PEI-013
membership queries, production category routes and PostgreSQL. No auth dependency
overrides, fake membership results or injected LedgerAccess in acceptance HTTP.

Start with A owner of Ledger A, B owner of Ledger B, and optionally S with
explicit A viewer/B editor roles. Deliberately collide display metadata and
category names. Expected role results are literal, not calculated with production
ranking logic. Commit setup before independent HTTP Sessions can observe it.

| Proof | Required assertion |
|---|---|
| A/A and B/B list | Exact own category ID sets, contents and ordering, with no foreign IDs/names/nested data; test active/inactive/all. |
| A/A and B/B mutations | Actual create, rename, reorder, deactivate and reactivate affect only the targeted own rows. |
| A token → B ledger and reverse | GET/POST/PATCH/DELETE all get the private 404; compare missing-ledger envelope and headers. |
| A authorized ledger + B category ID, and reverse | PATCH and DELETE equal nonexistent-category 404, even if the foreign row is system/inactive. Not merely a wrong-ledger-path test. |
| Same names across ledgers | Creation and edits remain independent; conflicts only reflect names in the authorized ledger. |
| Role on another ledger | Owner/editor elsewhere grants nothing in target ledger. |
| Shared S | A viewer reads but every write gets 403; B editor performs ordinary mutations. Both retain unrelated personal-ledger owner roles without inheriting them on S. |
| Complete role matrix | For each real route, viewer/editor/owner have the explicit §5 outcomes; system restrictions apply equally to editor and owner. |
| Freshness | Same app/token after committed downgrade, upgrade and revocation observes new behavior on the next request; no token replacement, `/me`, restart or delay. |
| Denied side effects | Independent observer compares both tenants' rows, including timestamps, after every denied POST/PATCH/DELETE; counts and values unchanged. |
| Malicious authority fields | Extra body identity/role/ledger/system fields reject; query/header role hints cannot grant access; path UUID alone is never authorization. |
| Unprovisioned subject | Valid signed token gets private 404 and creates no user, ledger, membership or category. |

No detail/delete-hard/download/related-resource route exists to test. Deactivation
does have delete-shaped isolation proof through DELETE and PATCH. Future financial
resources still owe their own list/detail/write/related-ID proofs; PEI-020 is not
coverage for APIs or historical-reference tables that do not exist.

Direct committed synthetic rows are the default for isolation tests. Use real
`/me` only to prove initial defaults and customization/provisioning interactions.
For categories created by actual POST, the test must track returned exact IDs and
clean them before the base scenario closes. Prearrange a unique operation name
inside a scenario-owned ledger for failure reconciliation when a commit may have
preceded response loss; verify the exact created row, never adopt an existing
conflict. Finish requests/workers before that reconciliation. Unknown/ambiguous
ownership fails cleanup rather than broadening deletion. No global truncation or
delete-all-by-ledger workaround; another independent scenario must survive.

## 13. Deterministic concurrency and rollback tests

Reuse existing test-only SQLAlchemy hooks, events and independent PostgreSQL
observers. No production test flags, arbitrary sleeps or a barrier-only claim
that SQL operations actually overlapped. Bounded polling of observed database
conditions is acceptable; the condition, not elapsed time, proves the ordering.

1. **Equivalent POST race:** let A's production service execute its INSERT and
   hold before commit; start B with an equivalent normalized name in the same
   ledger. Observe B blocked by A via `pg_blocking_pids`/transaction wait from an
   independent observer. Release A before timeouts. Require 201/409, exactly one
   committed row, correct scope, and no unrelated changes. Repeat with leader
   rollback: the waiter succeeds and no partial leader state remains.
2. **Other ledger independence:** while A is held, same-name creation for B's
   ledger completes before A is released. This proves the test didn't serialize
   everything in a process/ledger-independent lock.
3. **Serialized edits:** hold one actual scoped row lock, observe a competing
   PATCH wait, release and check final supplied-field values. Test same-field
   last-write behavior, disjoint fields, two renames colliding on one name and
   deactivate/reactivate ordering. No claim of optimistic conflict detection.
4. **Rollback:** inject failure after INSERT or UPDATE and before commit; observer
   sees zero new row or the original values/timestamps. A unique conflict in a
   multi-field PATCH rolls back all changes. Serialization failure before commit
   must also roll back. Separately test commit uncertainty without falsely
   asserting absence or deleting a possibly committed row.
5. **Availability:** actual lock/statement timeouts and pool exhaustion produce
   sanitized 503 and reset resource Session settings. Distinguish unexpected
   constraint/programming failures as 500, and uniqueness as 409. Shorter local
   timeout settings may establish tests after asserting real production values.

Release gates, join workers, remove listeners, close sessions and clean exact
owned rows in `finally`. A worker timeout/exception is a failed test, never
evidence for the expected 409. Final observations use fresh connections.

## 14. System, default and sensitivity regressions

Require the following resource-specific tests in addition to the unchanged
internal seeder's concurrency/constraint tests:

- Real first `/me` creates exactly the existing 21-row manifest with one active
  system Unclassified/both; API listing shows its actual IDs and flags.
- Every allowed ordinary-default edit persists across repeated `/me` after the
  §4 amendment: name changes are not recreated, inactivity/order are preserved,
  old names may be reused after rename, and multi/shared owner ledgers do not
  produce false manifest conflicts. Reusing a deactivated retained name is 409.
- Missing ordinary defaults on an established owner ledger are not restored;
  missing or inactive/non-system/wrong-scope Unclassified in any checked
  established owner state, including a sole-owner private ledger, yields
  provisioning conflict without repair or partial metadata writes. Initial creation and
  zero-membership atomic provisioning retain PEI-012's 20-request guarantee.
- Existing graph classification runs before category checks. Vary fallback
  validity independently across graph fixtures; structural/topology conflicts
  must persist without invoking the checker, and accepted non-owner branches
  retain their existing skip/no-additional-ledger behavior.
- Invalid category IDs and invalid/unknown/duplicate query parameters cannot
  produce early 422 responses for unauthenticated, inaccessible or insufficient-
  role requests. Assert auth outcomes and zero category-parser/resource work;
  authorized malformed category IDs yield 404, invalid queries 422.
- Editor and owner cannot rename, change active state or reorder a system row,
  even with no-op values; DELETE cannot deactivate it. Immutable/extra/null
  fields are rejected. Full row and timestamps remain unchanged after denial.
- A foreign system ID gives 404, not a system-specific conflict. System-reserved
  name cannot be manufactured if the fallback is deliberately missing.
- Repeat PATCH/no-op and repeat DELETE retain timestamps; real changes advance
  updated_at while preserving ID/ledger/created_at/scope/system flag.

At least these disposable **actual production-source** mutations must be caught:

1. Remove the authorized-ledger predicate from the production list query: the
   exact A-ID assertion must fail because B's row is returned with a 200.
2. Remove it from the production targeted lookup/update path: the foreign-ID
   PATCH/DELETE and independent state-preservation test must fail. Test an ID
   known to exist only in B; a status-only wrong-ledger test is insufficient.
3. Disable the production system-row protection: a valid rename or deactivate of
   Unclassified must make its protection regression fail for changed state or
   wrong success, not an unrelated validation error.

Use a temporary patch/disposable checkout, restore exact production source in
`finally`, verify restoration, then run the original tests green. No retained
mutation hook, alternate unscoped repository, mocked membership success or
test-only production route. If another independent guard still blocks a mutation,
report that truth and choose a focused mutation exercising the intended boundary;
do not claim a mutation was detected merely because a test runner failed.

## 15. Remaining tests, privacy and diagnostics

Pure DTO tests cover length after trimming, blank names, Unicode/control/NUL/
surrogate cases, preserved internal spacing/case, direction enums, strict
booleans/integers and boundary values, omitted/null/empty PATCH and unknown fields.
Service tests cover explicit LedgerAccess/minimum role, scoped SQL and Session
preconditions, transaction modes, no-op timestamps, uniqueness classification,
serialization and rollback. HTTP tests cover actual schemas/OpenAPI, request
ordering, status codes/envelopes/headers, malformed ledger/category UUIDs and
private sentinel absence. No newly global exception handler changes `/me` or auth.

Bounded-body tests must exercise exact 4,096-byte and 4,097-byte bodies, one
oversized chunk, many small chunks, absent/understated Content-Length, early
declared oversize, multibyte byte-counting and unsupported compression. Use
controlled ASGI receive events to prove reading stops at the first excess and
does not consume a later sentinel chunk. Prove no category checkout/write for
413 and that unauthorized requests do not consume/parse the body. Do not rely
only on a client that buffers its complete request before the test starts.

Commit-gate tests must show that a detached DTO can exist while no HTTP success
Response has been constructed or response-start emitted. Release to confirmed
commit and require success; inject failed/uncertain commit and require only the
safe error with no exposed DTO/category body. Include the empty DELETE success.

Log fixed operation class (`list`, `create`, `update`, `deactivate`), outcome,
server-generated correlation ID and duration if diagnostics are useful. Do not
log category names, request payloads, subjects/emails, bearer/refresh tokens,
foreign resource IDs, SQL parameters, database URLs or exception repr/tracebacks
containing those values. Preserve `echo=False` and `hide_parameters=True`.
Safe diagnostic failures cannot turn a committed operation into an apparent
rollback or convert a denial into an allow. These summaries are not durable
audit history; there is no new audit table/outbox under the user's scope.

Probe captured logs and response JSON/headers using private sentinels, including
raw validation/DB errors, without printing sentinel values when assertions fail.
Validation evidence uses sanitized counts and commands. No real financial data
or provider credentials. Existing server access-log policy is not a reason to add
category payload/target logging.

PostgreSQL is authoritative. Reuse the guarded local `pei_*_test` URL validation,
empty-schema check and migration owner; separate invocations need fresh databases.
Function-scoped scenarios use exact FK-safe cleanup: created resource/category
rows, exact memberships, ledgers, users. Unexpected unowned references fail.
SQLite may retain existing portability smoke but proves neither case-insensitive
PostgreSQL behavior nor races. Acceptance requires zero required skips/xfails,
full backend regression, Ruff and strict mypy.

## 16. Documentation and predecessor regression

During authorized implementation, document the endpoint/DTO table, error policy,
system/default lifecycle, no-hard-delete rule, no optimistic concurrency promise,
and a short real-category A/B harness example. Record the approved §4 recovery
amendment in an ADR and link it from PEI-012/020 guidance without rewriting old
acceptance evidence. There is no implementation checklist or plan in this design.

PEI-015's corrected session-generation, usable-credential, deny/ack logout and
artifact-privacy behavior stays unchanged. Its pending acceptance must be resolved
before selecting the implementation baseline. After category/provisioning changes,
rerun backend regression and the explicit real-browser `/me` integration as
**separate** invocations on fresh guarded databases, per its corrected guide;
combining the directory and contained explicit pytest file can select only the
file and is not full regression. Preserve existing frontend tests/build; no
category UI or live-provider claim is added. Existing outstanding hosted-provider
validation remains a predecessor limitation, not something PEI-020 silently fixes.

## 17. Acceptance boundary

Acceptance must prove, through production routes and services:

```text
authenticated A member → list exactly A's selected categories
editor/owner → create and permitted edits → committed only in authorized ledger
viewer → read allowed, all mutations denied without state changes
foreign ledger OR foreign category under own ledger → private not-found
concurrent equivalent creation → one row, winner 201 and loser safe 409
Unclassified protected + ordinary defaults editable → later /me stays compatible
```

No schema change is recommended: the existing columns/index/FK are sufficient.
Schema parity/migration smoke must remain green. The approved recovery-policy
change requires focused regression, even though it requires no migration.
Financial references, frontend category management and future resources are not
claimed implemented or proven by this ticket.

## 18. Approval record and required planning clarifications

All seven decisions below are approved with the required clarifications: preserve
PEI-012 graph eligibility and existing full-checker meaning (§4); bound manually
parsed streamed request bodies (§7–8); and construct/emit HTTP success only after
confirmed commit (§10–11). The conditional-plan corrections additionally require
no established-ledger fallback repair, unchanged graph classification before
category checks, and raw category ID/query capture with validation only after
authentication and ledger/minimum-role authorization. Before execution, reconcile
the branch against the final accepted PEI-015 SHA. The plan records verified
source and unresolved acceptance separately. Implementation is not authorized
by design or conditional planning approval.

1. **API and role policy:** retain the spec's GET/POST/PATCH/DELETE surface, no
   detail/bulk endpoints; viewer reads, editor and owner perform ordinary writes.
   PATCH handles rename, order and activation; DELETE means deactivation (204).
2. **Lifecycle and system protection:** no hard delete, even unreferenced;
   inactive names remain reserved. Protect every is_system row from all valid
   PATCH/DELETE operations, including order and no-ops, without owner override;
   reserve Unclassified for internal creation. The other 20 defaults are editable.
3. **Direction:** allow outflow/inflow/both on creation, then prohibit all scope
   edits in V1. No historical reassignment or implicit category replacement.
4. **List and public contract:** active-only default with explicit active/inactive/
   all filter; order by active, sort_order, database lower(name), UUID. No
   pagination or pinned system-first exception. Approve §7 DTOs/strict validation,
   safe §8 errors, category-specific no-store, and no optimistic version/ETag.
5. **Normalization:** trim outer whitespace before the 1–100-character check,
   preserve other spelling without Unicode normalization, and keep PostgreSQL's
   all-row case-insensitive ledger uniqueness authoritative. Accept signed
   32-bit sort values and stable ties; no automatic renumbering or legacy rewrite.
6. **Necessary PEI-012 recovery amendment:** approve §4's new-ledger-only full
   seeding and system-only checks for established accepted owned ledgers, with
   no automatic ordinary-default restoration or missing-system reconstruction.
   Missing or incompatible fallback in every checked established owner state
   returns provisioning conflict without repair. Run the existing graph
   classification unchanged first; category validity never overrides it.
   Record this explicit change in an ADR; do not silently preserve reseeding or
   add a provisioning marker. This is the material predecessor behavior change.
7. **Scope/schema:** keep PEI-020 backend-only and reuse the existing schema
   without a migration. No financial tables, frontend category management,
   durable audit/outbox or unrelated PEI-015 corrections.

The final accepted PEI-015 commit is a sequencing prerequisite, not a new product
decision. The plan must distinguish a verified source baseline from an accepted
one while the acceptance record is unresolved. No implementation is authorized.
