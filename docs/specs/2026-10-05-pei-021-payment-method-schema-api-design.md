# PEI-021 — Payment Method Schema and API

Status: Approved with the two implementation-planning clarifications in §15.
Implementation planning only is authorized; implementation is not authorized.
Date: 2026-10-05.
Accepted predecessor: `c7b52052ad031c444c9d4e8f14639c23f02511a6` (`c7b5205`).
The inspected working tree starts clean at that exact commit. The user's explicit
acceptance establishes this baseline; older validation documents' historical
“acceptance not asserted” wording does not reopen predecessor acceptance.

## 1. Purpose, authority and baseline

Introduce payment-method metadata for the manual financial journal. A method
identifies how a future transaction was paid; it is not an account, balance,
credit facility, financial posting, payment processor or credential vault.
Payment metadata remains optional for transactions. Cash is a first-class,
persisted method rather than a special transaction string or sentinel UUID.

Authority read: [AGENTS.md](../../../AGENTS.md),
[CODEX_START_HERE.md](../../../CODEX_START_HERE.md),
[DESIGN.md](../../../DESIGN.md) §§19, 32, 38,
[V1_ENGINEERING_SPEC.md](../../../V1_ENGINEERING_SPEC.md) §§4–6.8, 6.13, 14,
[SECURITY.md](../../../SECURITY.md) §§3–6, 9, 15, 19–20, 25, and
[IMPLEMENTATION_PLAN.md](../../../IMPLEMENTATION_PLAN.md), PEI-021.

The accepted foundation is:

| Ticket | Material and consequence for this design |
|---|---|
| PEI-010 | [Design](2026-09-28-pei-010-user-ledger-membership-design.md), [plan](../plans/2026-09-28-pei-010-user-ledger-membership.md), actual identity models/migrations: UUID ledger roots, memberships, FK constraints, UTC timestamps. |
| PEI-011 | [Design](2026-09-28-pei-011-external-jwt-verifier-design.md), [plan/implementation record](../plans/2026-09-29-pei-011-external-jwt-verifier.md): independently verified ExternalIdentity, real local signing/mocked JWKS test path, existing authentication errors. |
| PEI-012 | [Design](2026-09-30-pei-012-me-provisioning-design.md), [plan](../plans/2026-09-30-pei-012-me-provisioning.md), [validation](../../validation/pei-012.md), [scope ADR](../../adr/0002-pei-012-provisioning-scope.md): atomic Personal-ledger provisioning; payment methods were excluded. |
| PEI-013 | [Design](2026-09-30-pei-013-ledger-authorization-design.md), [plan](../plans/2026-09-30-pei-013-ledger-authorization.md), [validation](../../validation/pei-013.md): fresh request membership, explicit roles, private 404, separate resource transaction. |
| PEI-014 | [Design](2026-10-01-pei-014-cross-tenant-authorization-test-harness-design.md), [plan](../plans/2026-10-01-pei-014-cross-tenant-authorization-test-harness.md), [validation](../../validation/pei-014.md), [author guide](../../testing/tenant-isolation.md): real PostgreSQL A/B/shared scenarios with exact creation ownership. |
| PEI-015 | [Design](2026-10-02-pei-015-frontend-login-session-design.md), [plan](../plans/2026-10-02-pei-015-frontend-login-session.md), [validation](../../validation/pei-015.md): authenticated shell and bearer transport only; displayed memberships are not permission. |
| PEI-020 | [Design](2026-10-04-pei-020-category-schema-api-design.md), [plan](../plans/2026-10-04-pei-020-category-schema-api.md), [ADR 0005](../../adr/0005-pei-020-customizable-defaults.md), [guide](../../testing/categories.md), [validation and correction evidence](../../validation/pei-020.md): production scoped resource, manual authorized parsing, commit boundary, corrected cleanup and failure diagnostics. |

The current [model exports](../../../backend/app/models/__init__.py) contain
User, Ledger, LedgerMembership and Category only. There is **no PaymentMethod
model, table, migration, seeder, service, route or frontend management flow**.
The migration head is `20260930_0002`. Inspected resource references include
[category contracts](../../../backend/app/categories/contracts.py),
[service](../../../backend/app/categories/service.py),
[HTTP boundary](../../../backend/app/categories/http.py),
[isolation tests](../../../backend/tests/test_category_isolation_postgres.py) and
[concurrency tests](../../../backend/tests/test_category_concurrency_postgres.py).
Reuse their proven behavior, not category-specific system/default/name policies.

### Authority findings versus recommendations

| Topic | Existing requirement | Recommendation here / deferred behavior |
|---|---|---|
| Ownership | DESIGN §19.2's **suggested** model says user_id; V1 §4/§5/§6.8 and SECURITY §§4–5 require direct ledger ownership. | Ledger-scoped. Record the discrepancy explicitly in the proposed ADR below. |
| Purpose | Optional metadata; Cash, filtering, receipt matching and future reconciliation. | Metadata resource only; no balances, payment execution or transaction implementation. |
| Types | Roadmap says Cash + cards. DESIGN examples also mention Bank Transfer and Other. | Exactly cash/card in this ticket. Examples do not authorize bank-account/transfer/other resource types now. |
| Fields | V1 §6.8: id, ledger_id, type, network, nickname, last_four, institution, active, timestamps. | Keep these names and lengths; do not add display_name, is_system, sort_order, notes, arbitrary JSON or default-selection fields. |
| Card digits | Exactly four digits if stored; no PAN/CVV. Last_four is a nullable column. | Exactly four ASCII digits, required for card creation and null for Cash; immutable after creation. Type-specific requirement needs approval. |
| Roles | Owner/editor manage payment methods; viewer does not. | Viewer lists; editor/owner create/edit/deactivate/reactivate. No owner-only operation. |
| Lifecycle | DELETE should normally deactivate. | Always deactivate; no hard-delete API or future-reference placeholder. |
| Cash/defaults | Cash must exist as a supported first-class method. No singleton, system flag, automatic Cash seed or default payment selection is specified. | Optional singleton row, explicitly created; no automatic initialization or backfill. |
| Future references | Transactions have nullable payment_method_id FK. | Future resource must validate same-ledger references and active selection; its migration/tests remain future work. |
| Frontend | PEI-021 is schema/API; PEI-025 owns manual entry UI. | Backend only; no management/picker placeholder. |

**Proposed ADR decision:** V1 payment methods belong to Ledger, not directly to
User. DESIGN §19.2 describes an early suggested shape; the concrete V1 schema,
security policy and accepted tenancy boundary determine implementation. Record
this as a narrow ADR during authorized implementation, with a corresponding
clarification to the suggested model. Do not silently introduce two ownership
columns or rewrite historical predecessor evidence. This document proposes the
resolution; it does not mark an ADR accepted.

## 2. Ownership and authorization

Every production operation follows:

```text
PEI-011 verified ExternalIdentity
  → local User by exact verified subject
  → fresh membership of the requested Ledger
  → immutable LedgerAccess(user_id, ledger_id, role)
  → server-selected minimum role
  → payment-method SQL constrained by access.ledger_id
```

Use PEI-013 unchanged. No email lookup, decoded-token trust, client-selected user,
permission headers, `/me` role cache, in-process membership cache or auth override.
The target ledger path selects a resource; it does not grant access. Permission
on Ledger A grants nothing on B. Shared S uses only that requester's S membership.

The route declares require_ledger_role(viewer/editor); the service repeats the
same minimum-role check. A service requires LedgerAccess, never a raw user ID,
role string or redundant ledger authority. Trusted callers must obtain it through
the real membership boundary; the immutable object is not a cryptographic token.

Committed revocation affects the next membership SELECT, with the same token and
app. A committed downgrade likewise affects the next request. An already-authorized
in-flight operation may complete after revocation; retain PEI-013's explicit limit.
No membership lock is held through payment-method work.

## 3. Types, Cash and existing ledgers

### Minimal types

Use a constrained string with exactly `cash` and `card`. Debit/credit is neither
a separate type nor a new subtype column in PEI-021. A user may call a card
“Personal Debit”; that label carries no financial semantics. Network is descriptive
text, not a source of debit/credit inference or authorization. No BIN lookup,
issuer API, expiry, billing address, account number, bank balance or credit limit.

### Cash alternatives

| Approach | Consequence |
|---|---|
| Required system Cash, seeded in `/me` plus migration/backfill | Guarantees availability immediately but changes initial provisioning, establishes a new corruption/recovery invariant, and requires existing-ledger migration policy. Not required by current authority. |
| Implicit Cash value with no row | Avoids setup but complicates future nullable UUID FKs and gives Cash a different isolation/reference path. Not recommended. |
| Explicit optional Cash row with database-enforced singleton | **Recommended.** One ordinary persisted reference when needed; no predecessor provisioning amendment. Empty payment-method lists are valid. |

The invariant is **zero or one Cash row per ledger across active and inactive
rows**, not exactly one always-active Cash row. Enforce it by type and ledger ID,
never by nickname. Cash is not system-owned; there is no is_system column or
protected-name registry.

An editor/owner explicitly POSTs Cash. It starts active. Nickname may be set,
renamed or cleared; absent nickname displays as Cash in a future UI. Cash cannot
carry network, institution or last_four. It may be deactivated and reactivated;
creating a second Cash row still conflicts when the first is inactive. Recover it
via `status=all` and PATCH active=true, retaining its UUID. DELETE never removes it.
A card nicknamed Cash remains a card; no behavior derives from display text.

### Provisioning and migration compatibility

A new ledger and an established ledger both start with zero payment-method rows
unless an authorized user explicitly creates one. Neither `/me` nor GET nor any
startup hook creates Cash, validates its existence, repairs it or selects it as
a default. There is no payment-method backfill, seed manifest or fallback checker.

The migration adds an empty table and indexes only. Existing ledger/user/category
rows and responses are untouched. An established ledger without Cash is normal,
not a 409. Repeated `/me` must preserve payment rows and their inactive/renamed
state and must never reconstruct a missing row. PEI-012 graph classification and
PEI-020 category-fallback policy are unchanged, including conflicts and non-owner
handling. Twenty first-login requests retain the accepted graph guarantee and
create zero payment methods.

Future expense entry can explicitly offer Cash creation through this API; no
such UI is included now. If always-available system Cash is preferred, that is a
different product decision requiring new-ledger and existing-ledger policy, not
an implementation detail that may be silently added later in this ticket.

## 4. Schema and integrity

Add `payment_methods` through one new Alembic revision after `20260930_0002`.
No existing migration is rewritten. Use the existing SQLAlchemy typed mapping,
application-generated UUID4 and UTC conventions.

| Column | Type / default | Rule |
|---|---|---|
| id | UUID primary key, generated by application | Required; immutable; not accepted from clients. |
| ledger_id | UUID NOT NULL FK ledgers.id | Direct tenant scope; immutable; no cascading deletion. |
| type | VARCHAR(32) NOT NULL | CHECK cash/card; immutable through API. |
| network | VARCHAR(32) NULL | Optional card descriptor; Cash requires NULL. |
| nickname | VARCHAR(100) NULL | Optional user label for either type. |
| last_four | CHAR(4) NULL | Card requires four ASCII digits; Cash requires NULL. |
| institution | VARCHAR(120) NULL | Optional card issuer/institution label; Cash requires NULL. |
| active | BOOLEAN NOT NULL DEFAULT true | Creation always true; later mutable. |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | Immutable. |
| updated_at | TIMESTAMPTZ NOT NULL DEFAULT now() | Real changes only, statement_timestamp() on update. |

Use the spec's `active`, `nickname` and `last_four`, not category-derived naming
or a second `last4` alias. The column's nullable declaration serves Cash; the
conditional CHECK requires last_four for cards. This is stricter than an
unconditional nullable field and is an explicit recommendation for approval.

Database constraints/indexes:

- NOT NULL, PK and ledger FK as above. No ON DELETE CASCADE; unexpected references
  must prevent ledger removal rather than silently discard metadata.
- Named type CHECK with the two literal values.
- Named type/metadata CHECK: `(cash AND last_four/network/institution all NULL)`
  OR `(card AND last_four IS NOT NULL AND exact four ASCII digits)`.
  Explicit IS NOT NULL is necessary; SQL NULL must not satisfy the card branch
  by yielding an unknown CHECK result.
- Exact digit check uses length=4 and removal of only the ten literal ASCII digit
  characters leaving nothing (nested replace is portable to the smoke database).
  This excludes spaces, signs, Unicode digits and padding-only short values.
- Nullable text fields, when present, must be nonblank under trim, with explicit
  length limits matching the declared widths. API validation has the stronger
  Unicode whitespace/control and PAN-like-input rules in §5.
- `ix_payment_methods_ledger_id` supports all list filters and the ledger FK.
- Unique partial index `ux_payment_methods_ledger_cash` on ledger_id WHERE
  type='cash', without an active predicate. This alone arbitrates singleton Cash
  insertion races. PostgreSQL documents unique partial indexes for subset
  uniqueness in [Partial Indexes](https://www.postgresql.org/docs/17/indexes-partial.html).
- No uniqueness on nickname, network, institution, last_four or any combination
  of card metadata. No ledger/name reservation and no active-only card uniqueness.

CHAR(4) preserves the engineering-spec shape, but it is not the validation layer:
PostgreSQL pads CHAR and explicit length-limited casts can truncate values.
Validate the original JSON string before binding; never slice, cast an oversized
input to CHAR(4), or rely on a driver/database conversion to make it safe.
See [PostgreSQL character types](https://www.postgresql.org/docs/17/datatype-character.html).
Database checks constrain stored values; they cannot reconstruct a value already
truncated by an unauthorized direct SQL caller. Tests must prove the API rejects
oversized original input before resource SQL.

SQLite remains migration/model smoke. Use equivalent partial-index predicates
for its supported smoke path; PostgreSQL determines real constraints, transactions,
concurrency and acceptance. Verify empty-database upgrade, populated predecessor
upgrade with unchanged existing rows, model/migration parity, FK/index/check
behavior and downgrade on a disposable database. Downgrade drops this new table
only; it is destructive to payment metadata and is not a routine rollback for
an installation with payment-method data. Prefer a forward correction there.

## 5. Safe metadata, naming and PAN rejection

### Last four

Canonical wire field: `last_four`, for example `"last_four": "1234"`.
A card requires a JSON string that full-matches `[0-9]{4}`. Leading zeros are
preserved. No trimming, Unicode-digit normalization, integer coercion, masking,
Luhn check, issuer inference or server-side truncation. Reject null, integers,
floats, booleans, whitespace, three/five digits, separators, full numbers and
strings containing a final newline. Cash creation forbids the field even if null.

This metadata is neither an identifier for deduplication nor proof of card
ownership. Two cards with identical last four, labels and institution are allowed,
in one ledger or different ledgers. Resource identity is its UUID.

### Descriptive text and display

Network, nickname and institution are optional strict strings. On supplied
non-null values apply outer `str.strip()`, then require 1–32/100/120 Unicode code
points respectively; reject retained Cc control characters, NUL and Cs surrogates.
Do not silently turn blank strings into null. Preserve case, accents and internal
spacing; do not apply Unicode normalization or casefold for storage. All three
may be explicitly null on a card to omit/clear descriptive metadata.

The nickname is a label, not a stored formatted card string. A future UI composes
`nickname or network or "Card"`, then a fixed mask and the separately returned
last_four; institution is optional secondary text. Cash uses nickname or Cash.
There is no computed display_name column and no frontend formatting work now.
No label uniqueness: names are not stable card identities and legitimate cards
can share them. Rename does not reserve or release a namespace. Matching text
never merges methods, tenants or histories.

### Rejection boundary and its limits

There are no PAN, card_number, cvv, cvc, PIN, track-data, expiry, password, token,
notes, attachment or arbitrary metadata fields. Extra fields at every DTO level
are forbidden, including null-valued forbidden fields. No raw JSON, rejected
payload, validation-input object or provider blob is persisted elsewhere. A full
number submitted as last_four is rejected, never reduced to its suffix.

Recommend an additional conservative guard on free text: count Unicode decimal
digits (`Nd`) across the **merged stored values** of nickname, network and
institution, treating null as empty. Reject a combined count of **12 or more**.
Count digits regardless of intervening letters, spaces, punctuation or field
boundaries. Counting does not normalize/store a transformed string. This catches
ordinary long-number pastes, spaced/dashed forms, Unicode decimal substitutions
and splitting a long number across the approved descriptors. No Luhn condition
is used; an invalid checksum is not permission to store a number.

On POST check the full candidate; on PATCH validate individual supplied fields
before resource SQL, then check the merged candidate after scoped row lock and
before UPDATE. Partial edits cannot bypass the limit by distributing digits
across requests. Do not concatenate the separate structured last_four into a
fictitious PAN for matching. A request-level failure is always the same sanitized
422, never a response echoing which number was found. This guard is an application
rule, not a database classifier or a claim that all direct SQL writers enforce it.

This deliberately restrictive rule may reject legitimate digit-heavy labels;
it is a genuine approval decision. It prevents common literal PAN-like metadata,
not arbitrary encoding, spelled-out secrets, covert use across separate records,
or a three-digit secret disguised as an ordinary nickname. Text labels cannot
provide complete DLP/PCI enforcement. The acceptance claim is strict supported
fields, exact last-four validation, rejection of specified PAN-like inputs, no
raw-payload persistence and no rejected-value disclosure—not a compliance
certification or a claim that arbitrary user text is incapable of carrying secrets.

## 6. Lifecycle and mutability

All methods are created active. DELETE always deactivates; PATCH active=true
reactivates the same row. There is no hard-delete endpoint, even before transaction
tables exist. Repeated deactivation succeeds with 204 and unchanged timestamps.
Historical rows remain interpretable and available through status=all/inactive.

Type and last_four are creation-only. Moving Cash to Card, replacing a physical
card's last four or correcting mistaken last-four entry requires a new card row
and deactivation of the old row. This avoids quietly changing the durable payment
reference. Cards with unknown last four are not created under this recommendation;
a future transaction may leave payment_method_id null until the user supplies
metadata. No placeholder “unknown card” or automatic method creation is added.

Nickname, network and institution are descriptive and may be corrected/cleared;
active may change. Cash permits nickname/active only. These metadata edits update
the description future historical displays will read. PEI-021 provides no metadata
version/history snapshot, so it does not promise to reproduce an old label exactly.
Network/institution edits do not change payment behavior or create an account.

A future transaction ticket must prove same-ledger FK selection, permit retained
references to inactive methods for existing records, and define selection for new
transactions. An FK alone to the global method ID will not prove tenant isolation.
No transaction table, composite FK placeholder or historical-reference query is
created here.

## 7. API and DTO contract

Prefix: `/api/v1/ledgers/{ledger_id}/payment-methods`.

| Operation | Minimum role | Input | Success | Retry/idempotency |
|---|---|---|---|---|
| GET collection | viewer | Optional status=active/inactive/all | 200 `{ "payment_methods": [...] }` | Read-only, no provisioning; safe to repeat. |
| POST collection | editor | CashCreate or CardCreate below | 201 PaymentMethodResponse | Creates a new resource; no replay/dedup contract. Cash duplicate conflicts. No automatic retry. |
| PATCH `/{payment_method_id}` | editor | PaymentMethodPatch below | 200 PaymentMethodResponse | Absolute assignments; a no-op preserves timestamps. Concurrent changes may alter a replay's meaning; no automatic retry. |
| DELETE `/{payment_method_id}` | editor | No body or query | 204 empty | Deactivates; repeat is a no-op. No generic automatic replay. |

Owner includes editor. Viewer reads but every mutation is 403 before parsing the
payment target/body. Cash follows ordinary write permissions; there is no system
mutation exception. No detail, bulk, reorder, initialize, default-selection or
management-action endpoint. Every operation owns one resource transaction (§10).

### Requests

All request models are strict, frozen, extra-forbid; optional means exactly what
is stated below. Strict validation prevents coercion of numbers/booleans to text,
as described in [Pydantic strict mode](https://pydantic.dev/docs/validation/latest/concepts/strict_mode/).

- CashCreate: required type='cash'; optional nullable nickname, default null.
  All other keys are forbidden, including network/institution/last_four:null.
- CardCreate: required type='card' and last_four; optional nullable network,
  nickname and institution, default null. Clients cannot set active on creation.
- PaymentMethodPatch: optional nickname/network/institution (nullable to clear)
  and active (strict non-null boolean). At least one field must be supplied.
  Omitted means unchanged; an explicitly supplied null is a change for the three
  nullable descriptors. Reject empty patch. Cash rejects supplied network or
  institution, including null, after scoped target resolution. Type/last_four are
  forbidden even if the supplied value equals the stored value.

Every request forbids id, ledger_id, user_id, role, is_system, created_at,
updated_at, display_name, is_active, last4 and arbitrary extra properties.
No hidden aliases or silent ignored data. Unknown JSON objects/arrays, nested
metadata and duplicate object keys are rejected with fixed 422. Duplicate-key
rejection happens in the bounded JSON boundary before DTO construction so no
first/last-key selection can hide a forbidden or malformed value.

Illustrative safe creation contracts:

```json
{"type":"cash"}
```

```json
{"type":"card","nickname":"Personal Debit","network":"Visa","last_four":"1234","institution":null}
```

### Responses

Frozen public DTO, never an ORM entity: id, type, network, nickname, last_four,
institution, active, created_at, updated_at. IDs are canonical UUID strings;
timestamps are timezone-aware UTC. Nullable fields appear explicitly as null.
Cash always returns null network/last_four/institution. There is no ledger_id,
user_id, role, raw input, is_system, PAN, storage detail or computed display string.
Response validation must enforce the type/metadata invariant, not only field types.

List defaults to active only; accept exactly one optional status query key with
active, inactive or all. Reject unknown, repeated, blank or unsupported query
values; reject all query keys on mutations. No type/search/order filter or
pagination: this is a small per-ledger metadata dictionary, matching category
scope rather than transaction-history cardinality. Cardinality/pagination changes
need a later explicit contract; this is not a universal no-pagination policy.

Order: active DESC; Cash before Card; database lower(coalesce(nickname, network,
type)) ASC; last_four ASC NULLS LAST; UUID ASC. Return that order for every filter.
The type rank is explicit, not lexical ordering. UUID breaks equal metadata ties.
Do not reorder by institution, creation time or inferred default. Stable ordering
within a database does not promise identical collation order across deployments.

All matched payment-method operation successes/errors use Cache-Control: no-store,
including 204, because responses carry financial metadata. This is the resource's
explicit policy, not an inferred global success policy from the harness.

## 8. Authorized raw-input boundary

Reuse PEI-020's behavior, not imports of private category helpers or a new generic
repository/policy framework. A small payment-method HTTP adapter is sufficient.

1. PEI-011 verifies the bearer. PEI-013 validates the ledger UUID and resolves
   fresh membership, then enforces the route's explicit viewer/editor role.
2. Capture payment_method_id from raw Request.path_params and query parameters
   from duplicate-preserving Request.query_params.multi_items(). Only now validate
   them. Do not use a UUID path converter, typed UUID/Literal/Enum Query field,
   Body DTO or category/payment validation dependency that can run ahead of auth.
3. Item UUIDs use PEI-013's exact 36-character hyphenated hexadecimal syntax;
   malformed method IDs return private 404. Validate query, media type and body
   as appropriate. Input validation precedes a resource Session.
4. POST/PATCH read at most **4,096 received bytes**, cumulatively checking each
   stream chunk before appending. No Request.body()/json() whole-buffer read first.
   Content-Length is only an early rejection hint; absent, inaccurate or chunked
   lengths cannot bypass the cap. Stop on the overflowing chunk without draining
   the remainder. A transport's already allocated chunk is outside this buffer
   guarantee. The small descriptor object needs no larger limit; clients must
   fit escaping/whitespace within the same byte budget.
5. Require application/json with optional charset; reject unsupported content
   encoding rather than decompressing. Decode strictly and reject duplicate JSON
   keys, malformed/deeply invalid JSON and invalid DTOs using fixed errors.
   DELETE rejects on its first nonempty chunk without buffering the body. GET
   consumes no body and it cannot influence selectors or persistence.
6. Dispatch the synchronous resource operation to a worker owning its fresh
   Session. OpenAPI explicitly documents both path parameters, filter, union
   requests, nullability, responses and failures without enabling early parsing.

Authorization takes precedence over malformed ID/query/body/oversize input for
a matched protected route. Malformed ledger uses zero DB checkouts; malformed
method ID may use only the prior membership transaction. Foreign/missing target
IDs remain indistinguishable under equivalent authorized input. Routing misses
such as a missing path segment retain ordinary framework behavior; no global
router policy is added. Preserve cancellation/disconnect propagation.

## 9. Errors and privacy semantics

Use `{ "error": { "code": ..., "message": ..., "details": {} } }`.

| Condition | Status / code / fixed message |
|---|---|
| Missing credentials / invalid token / malformed auth transport | Preserve PEI-011 401 authentication_required, 401 invalid_token, 400 invalid_request and their exact messages/challenges. |
| Provider unavailable | Existing 503 identity_provider_unavailable. |
| Inaccessible, nonexistent, revoked, unprovisioned or malformed ledger | PEI-013 404 not_found / Not found. |
| Known member below required role | 403 insufficient_ledger_role / Insufficient ledger permission. |
| Membership DB unavailable | Existing 503 authorization_unavailable. |
| Own ledger + malformed, missing or foreign payment method | The identical 404 not_found / Not found. |
| Second Cash row in this ledger (active or inactive) | 409 payment_method_cash_conflict / Cash payment method already exists. |
| Body exceeds cap | 413 request_body_too_large / Payment method request too large. |
| Unsupported media/encoding | 415 unsupported_media_type / JSON content required. |
| Invalid JSON, fields, digits, text, query or merged Cash/card metadata | 422 validation_error / Invalid payment method request. |
| Known transient resource database failure | 503 payment_method_unavailable / Payment method operation unavailable. |
| Unexpected integrity/programming/serialization error | 500 internal_error / Internal error. |

No duplicate-card/name conflict exists because card metadata is not unique.
After generic request validation, resolve the scoped target before any
row-dependent Cash-field/merged-text validation. A foreign Cash/card ID cannot
reveal its type by producing a different 422. Missing and foreign IDs get the same
status/code/body shape/message/headers; no constant-time claim.

No last four, nickname, network, institution, UUID, subject, email, actual/required
role, validation input or SQL details in denials. Preserve Bearer challenge only
on the existing authentication-layer errors (including its malformed-transport
400); none on 403/404/409/422/resource 503. Preserve existing auth headers; resource
503 uses Retry-After: 1. Never log exception/SQL representations while mapping.

Only SQLSTATE 23505 with the exact Cash unique index name maps to Cash conflict.
Other constraints/programming defects stay sanitized 500, not 409 or availability.
Use the existing narrow database_unavailable classification, acquisition handling
and pool timeout behavior unchanged; do not broaden it to arbitrary SQL failures.

## 10. Services and transaction ownership

Small resource-specific interfaces, expressed as contracts rather than code:

- list_payment_methods(access: LedgerAccess, session: Session, status) → detached list bytes.
- create_payment_method(access: LedgerAccess, session: Session, data: CashCreate | CardCreate) → detached item bytes.
- update_payment_method(access: LedgerAccess, session: Session, payment_method_id: UUID, data: PaymentMethodPatch) → detached item bytes.
- deactivate_payment_method(access: LedgerAccess, session: Session, payment_method_id: UUID) → None.

Parameters are explicit/keyword-only in implementation. List requires viewer;
all others editor. No redundant ledger_id, user_id or role parameter. Creation
writes only access.ledger_id. List WHERE includes that ledger. Target SELECT
and UPDATE each include both requested method ID and access.ledger_id. Never
session.get(id), an unscoped fallback read, a Python ownership check after global
fetch, or an ORM primary-key-only UPDATE after a scoped SELECT.

The HTTP worker opens/closes a fresh Session from the existing provisioning_engine.
Authorization's READ ONLY transaction has already ended. Each service owns one
READ COMMITTED transaction; list is READ ONLY, mutations READ WRITE. Reject an
active/failed/pending-write Session or active bound Connection before acquisition,
without autoflush or committing/rolling back somebody else's work. Establish
transaction mode, UTC, local lock_timeout=5s and statement_timeout=10s through
driver SQL before ORM/query work. Preserve existing pool/connect bounds. Verify
actual PostgreSQL settings and pooled reset, not just SQL source strings.

PATCH/DELETE lock the one scoped payment row FOR UPDATE. Merge only explicitly
supplied fields into its current state, validate Cash and text rules, and update
only changed fields with both ID and ledger predicates. Advance updated_at with
statement_timestamp() only on changes. No-op PATCH and repeated DELETE preserve
timestamps. No ledger/user/membership lock, global mutex or timestamp-as-version.
List and POST need no row lock beyond normal INSERT/index arbitration.

Validate detached response DTOs and optionally prepare private JSON bytes inside
the transaction. Return only after commit confirmation. The HTTP adapter may
construct and emit 200/201/204 only after that return and worker cleanup; a prepared
DTO is not permission to emit success. Serialization failure before commit rolls
back; failed/uncertain commit cannot expose the prebuilt body or success headers.

All writes roll back together on validation/constraint/serialization failure.
On a connection failure during commit, the complete mutation may have committed;
return safe failure without replay or compensating deletion. Do not claim failure
means nothing happened. GET status=all can help a user inspect state, but matching
metadata does not prove an uncertain card POST's identity. No idempotency-key,
ETag/version, lost-update detection, generic retry, audit table or outbox is added.

## 11. Concurrency and deterministic proof

Cash singleton correctness does not depend on SELECT then INSERT. Concurrent
Cash POSTs each attempt INSERT with independent generated IDs. PostgreSQL's
partial unique index permits at most one committed row for that ledger:

- Winner commits → winner 201, waiting competitors exact safe 409.
- Winner rolls back → a waiter may create the sole row and return 201.
- Existing inactive Cash → conflict; neither reactivation nor replacement is
  an implicit side effect of POST.
- Another ledger's Cash insertion progresses independently.

Concurrent card POSTs with identical labels/last_four are both valid: two 201s
and two UUIDs. There is no false uniqueness promise and no silent deduplication.
Clients should not blindly retry after transport uncertainty.

Row locks serialize edits/deactivation on the same method. Disjoint PATCH fields
merge against the latest locked row; same-field changes follow the last successful
serialized write. A deactivate/reactivate race follows that row-lock order.
There is no optimistic conflict detection. Different rows and ledgers need not wait.
Merged PAN-like text checks use the latest row, so concurrent descriptor edits
cannot jointly exceed the text-digit cap through a stale read.

For blocking proofs, gate actual production INSERT/UPDATE after execution and
before commit; observe the waiting backend through pg_blocking_pids using a fresh
observer. A barrier alone is not evidence of SQL overlap. Release gates within
transaction limits; use bounded waits and finally blocks to release, join, remove
listeners and clean exact owned state. Test actual timeout SQLSTATEs and rollback
separately from production timeout-setting assertions. No arbitrary sleeps.

## 12. Required isolation and correctness tests

These are acceptance requirements, not an execution plan or claims of tests run.
Use PEI-014's function-scoped committed A/B fixtures, deliberately matching display
metadata, optional shared S roles, real signed tokens and PEI-011 verification
with mocked JWKS. No get_external_identity override, fabricated LedgerAccess in
HTTP acceptance, membership mock or production test switch.

### Production A/B matrix

- A/A and B/B list/create/PATCH/deactivate/reactivate work at the appropriate role.
- A-token/B-ledger and B-token/A-ledger privately deny all four operations.
- Separately use an authorized A path with B's active card, inactive card and Cash
  IDs, and the reverse. PATCH/DELETE equal a missing UUID externally. Compare
  body/code/status/relevant headers, not status alone; observe unchanged complete
  rows/timestamps independently after every denied mutation.
- Lists contain exactly the expected ledger IDs' resources, including exact
  active/inactive/all sets and order. Matching labels, network, institution and
  last_four across tenants must not combine them or leak metadata.
- Viewer reads; viewer mutations get 403. Editor and owner have identical ordinary
  write capabilities, including Cash lifecycle. Owner/editor elsewhere grants no
  privilege here. S's membership alone determines S permissions.
- Same app/token observes committed downgrade, upgrade and revocation on the next
  request without `/me`, sleep or token replacement. Revocation gives private 404.
- Unknown verified subject never provisions anything. Malicious user/ledger/role
  body/query/header/JWT metadata cannot select authority; unsupported fields fail
  only after authentication and ledger permission have been decided.
- Two scenarios coexist without state/cleanup contamination. No test treats a
  successful category suite or wrong-ledger-path denial as child-ID proof here.

### Validation and schema

Pure DTO tests cover every bound, omission/null distinction, strict boolean/text,
unknown key, duplicate JSON key, Unicode control/surrogate, leading-zero last four,
ASCII-only full match, newline/separator/full-number input and immutable field.
Check OpenAPI required path parameters, union fields, nullability and safe errors.

PostgreSQL direct writes prove required columns, ledger FK, all type/metadata
CHECK branches including NULL, nonblank/length rules, exact digit rejection,
Cash singleton across inactive rows, nonunique card metadata and aware timestamps.
A NULL result in a CHECK must not accidentally permit a card without last four.
Test schema upgrade against an existing synthetic PEI-020 ledger/category graph;
its rows remain byte/value-equivalent and no Cash appears. No live-data backfill.

HTTP tests combine hostile ID/query/body with malformed/missing/invalid auth,
nonmembership and insufficient role: expect PEI-011/013 errors before resource
validation/body consumption/checkout. Valid membership plus malformed method ID
gets private 404, not a framework 422; invalid query gets fixed 422 afterward.
Body tests cover 4,096/4,097 bytes, multiple chunks, absent/false Content-Length,
UTF-8 byte counts, huge declared length, oversized chunk and an unread sentinel
chunk. Unsupported encoding, malformed JSON, cancellation and empty DELETE are
separate cases. No test uses an external proxy limit as proof.

Service tests verify role checks, both SQL predicates, actual transaction settings,
caller-session rejection, no-op timestamps and merged state validation. Fail after
INSERT/UPDATE and during DTO preparation; observers see no partial writes. Gate
commit for all successes including DELETE: neither Response construction nor
ASGI success-start occurs while held, on failure or on uncertain outcome. An
observer may see a complete committed row after uncertain commit; never compensation.

### PAN/CVV acceptance tests

Generate synthetic sensitive sentinels in memory; do not print or commit their
values. Independently test card_number, pan, cvv, cvc, PIN/track/secret-style fields
and nested metadata as extras, with null and populated values. They must produce
fixed 422 rather than be ignored, and create/change zero rows. No echoed input,
ValidationError representation or raw body is captured by production diagnostics.

Send full-number-like values in last_four and each text field, spaced/dashed and
Unicode-decimal variants, and split digits across descriptors. Test the combined
11/12-digit text boundary, including two-step/concurrent PATCH attempts against
stored state. Structured last_four still has its own exact four-digit rule.
Allowed card metadata persists exactly; no side table/blob retains rejected data.
The test describes its finite rejection coverage, not universal DLP protection.

### Predecessor compatibility

Explicit real `/me` tests prove empty methods stay empty, existing Cash/card edits
and inactive state survive, category defaults/fallback/topology behavior is
unchanged, and no unknown-subject payment request provisions a graph. Preserve
PEI-011–020 regression suites and current production route inventories: only the
approved two new paths/four methods, no test probes or product-resource expansion.

## 13. Sensitivity, ownership and private failure evidence

Use disposable mutations of the **actual production payment-method path** and
require intended assertion failures, not fixture/import failures or arbitrary
nonzero exits:

| Disposable defect | Required detection |
|---|---|
| Remove production list ledger predicate | Exact-ID/metadata isolation assertion catches foreign rows despite 200. |
| Remove targeted SELECT and UPDATE ledger scope as needed to expose the defect | Foreign-child mutation test detects wrong response or committed state change. If a remaining guard prevents it, do not claim sensitivity to a leak. |
| Ignore extra fields / accept card_number or cvv input | Forbidden-field contract test fails even if the field was silently dropped rather than stored. |
| Remove API last_four validation | Invalid input no longer gets pre-resource 422/zero resource checkout; a surviving DB CHECK/500 must still fail the intended contract test. |
| Remove database last_four CHECK | Direct PostgreSQL constraint test catches persistence bypass. |
| Remove merged free-text digit guard | Label/PATCH rejection and unchanged-state test fails for the intended payload. |
| Remove Cash partial unique index in a disposable test schema | Concurrent Cash singleton proof fails. No production weak-mode flag. |
| Construct success before commit | Commit gate detects premature Response construction/emission, including 204. |

There is no system Cash protection under this recommendation, so a fake
system-guard mutation would prove nothing and is not required. Instead test actual
Cash singleton/type/metadata and lifecycle rules. Restore changed production
source exactly in finally and verify its digest/diff, then rerun the unmodified
regression. Test-process-only mutations must not change parent production source.

### Exact cleanup ownership

Direct setup registers only successfully inserted UUIDs and commits explicitly;
HTTP requests use independent Sessions. A test-specific payment resource fixture
cleans its exact IDs before PEI-014 deletes categories, memberships, ledgers and
users in FK-safe order. Do not broaden base cleanup to all reachable methods or
truncate tables. Unexpected unowned references fail and roll back cleanup.

Card labels are nonunique: **never adapt category name reservation into payment
ownership**. Capture a correlated completed 201 receipt with its exact created
UUID through a test-local HTTP client response hook. Also require an independent
test-local creation witness for that operation's actual server-generated INSERT
UUID; a returned ID plus matching metadata is insufficient when duplicates are
legal. A narrow test-side UUID-allocation/INSERT observation may supply that
witness, scoped to the exact operation and removed in finally. It changes no
production API, authorization dependency or client identity. The witness alone
does not prove commit or grant cleanup authority. Require the matching completed
201 receipt and independently committed row/ledger before registering ownership.
A client-local request marker is not transmitted or used by production. For
lost/corrupted outer responses, only an already captured valid receipt and witness
authorize exact-ID reconciliation. No receipt, ambiguous outcome,
409/500/503 or a matching label/last_four/Cash singleton grants cleanup authority.
Leave an uncertain candidate intact and fail safely; an owned disposable database
may later be removed as a whole only by the fixture that actually created it.
Finish/join all requests before receipt reconciliation. Remove hooks in finally.

Prove cleanup preserves another scenario's row, a concurrent winning Cash row,
a card with identical metadata, and foreign/wrong success-response IDs. Include
wrong IDs for both preexisting and concurrently created same-ledger cards with
identical metadata: even a syntactically valid 201 must not adopt them. Include
whitespace-normalized text, rolled-back setup and lost responses. No uncorrelated
engine event or response's claimed ID alone is ownership evidence. Keep these
checks in the resource's small test helper; no production receipt table or generic
resource framework.

### Diagnostics that remain private when tests fail

Do not log last_four, descriptors, raw/rejected bodies, foreign UUIDs, SQL parameters,
auth payloads, subjects/emails or database URLs. Optional structured diagnostics
contain only operation class, fixed outcome/status, generated request correlation
and timing. Use no exception repr/str, exc_info or payload capture for these paths.
No persistent audit table/outbox is introduced; retain predecessor summarized
authorization diagnostics and audit deferral without redesign.

DTOs/test payload wrappers and private row snapshots need redacted repr where
failure diagnostics may render them. Keep full exact state equality, not a weaker
snapshot omitting sensitive columns. Fixed error messages and `raise ... from None`
alone do not remove traceback arguments/locals. Use PEI-020's dedicated private
state-failure signal and outer test-only boundary: let the payload-bearing HTTP
work frame and its cleanup unwind before raising a fresh fixed assertion outside
the exception handler. Hiding frames alone fails under --full-trace.

Require both direct-helper and **actual HTTP isolation caller** negative controls.
Commit a mismatch immediately before the real denied-write state comparison,
then scan stdout, stderr, complete rendered tracebacks and JUnit under long and
full traceback modes with untruncated locals/arguments. Scan for foreign IDs,
labels, last four and synthetic rejected-number/auth sentinels. Also exercise
captured-log, malformed-response and commit-error failure paths. Clear both pytest
log buffers on detected disclosure; parent scanners must return payload-free
results before asserting, so their own failures do not re-expose the sentinels.
No raw child output is forwarded. Use owner-only temporary receipts/reports and
delete them in finally. Mutating away the caller boundary must make this privacy
control fail for disclosure. No reliance on short tracebacks or only direct-helper
coverage; this is the central lesson of accepted `c7b5205`.

These controls cover supported application/pytest reporting paths, not arbitrary
external log sinks, host memory dumps or malicious administrators. Do not enable
request-body/SQL-parameter logging as part of this ticket.

## 14. Documentation, regression and acceptance

During eventual implementation, document the approved fields, Cash lifecycle,
strict last_four and text rules, four routes, safe errors, no-retry semantics,
exact ownership cleanup and mandatory private child-ID matrix in a short payment
boundary guide. Record the ownership clarification and selected product policies
in a narrow ADR. Link from start/ticket guidance; don't duplicate SECURITY.

Require real guarded PostgreSQL with zero required skips/xfails, pure validation,
service/HTTP/isolation/concurrency suites, existing backend regressions, migration
smoke/parity, Ruff and strict mypy. Preserve URL/empty-schema/migration-ownership
checks. Each acceptance invocation uses a fresh owned `pei_*_test` database.
Keep the full backend directory run and explicit frontend_session_e2e.py run
separate on fresh databases, as documented by predecessors. The latter verifies
the existing browser→bearer→`/me` shell remains compatible; no payment UI is built.
Record actual outcomes, restoration evidence and limitations only after execution,
with no sensitive values in committed validation. No unrelated dependencies,
frontend session, CORS, deployment or schema-framework refactor.

Acceptance proves:

```text
member → list only that ledger's payment metadata
editor/owner → create/edit/deactivate/reactivate approved Cash/card metadata
viewer → read only
foreign ledger or foreign child ID → private denial with unchanged rows
Cash creation race → at most one committed row in that ledger
same card metadata → independent UUID resources, never identity/dedup authority
last_four → exactly four ASCII digits; full-number/forbidden-field inputs rejected
commit failure → no emitted success; no partial or compensating writes
existing/new ledger without Cash → valid; /me never initializes payment methods
```

No transactions/allocations, receipts/evidence, reconciliation/bank APIs, expense
posting, default payment selection, membership management, category/payment-method
frontend, financial accounts or PEI-022+ behavior. Nothing in this design is an
implementation plan or an authorization to implement.

## 15. Approval record and implementation-planning clarifications

Implementation Tasks 1–4 were subsequently authorized on the accepted PEI-020
baseline, with two additional clarifications: verify exact predecessor schema
inventory/data through the destructive, test-only payment downgrade; and retain
only minimal redacted correlation state in the test-local INSERT witness, covered
by full-trace/JUnit privacy controls with unconditional listener/spy removal.
The approved finite input-rejection claim is not universal DLP.

All six decisions below are approved. Recommendation/approval language earlier
in this document records the design rationale rather than an open decision.
Carry these two clarifications into the implementation plan:

- The supported API structurally excludes PAN/CVV fields, rejects full-number
  last_four, rejects forbidden/unknown metadata fields, and applies the approved
  merged 12-digit descriptor defense. This is not universal DLP or a claim that
  arbitrary user text cannot encode sensitive information.
- Cash is an optional singleton payment-method resource per ledger. Zero Cash
  rows is valid; inactive Cash remains the singleton and must be reactivated
  rather than replaced. No `/me`, migration backfill, GET-time initialization or
  repair may be introduced. It is not required, default or system Cash.

The UUID/FK/timestamp and migration requirements, ledger permission matrix,
four-route shape and backend-only roadmap scope remain as specified. Planning
approval does not authorize implementation or PEI-022+ work.

1. **Ownership clarification:** approve the proposed ADR resolving DESIGN §19.2's
   suggested user_id to the concrete ledger-scoped V1/security model. Keep one
   ledger_id, no user ownership column. Schema migration is required because no
   payment-method table exists; no data backfill or predecessor migration rewrite.
2. **Types and Cash lifecycle:** cash/card only; no structured debit/credit subtype.
   Approve persisted **optional singleton Cash across active/inactive rows**, not
   system-protected; nickname editable/clearable and deactivation/reactivation
   allowed. No is_system field, required fallback, reserved Cash label or duplicate
   Cash row. Bank Transfer/Other and wider financial types remain deferred.
3. **Initialization and existing ledgers:** explicit authorized POST only. Neither
   new-ledger `/me`, existing-ledger `/me`, reads nor migration automatically creates
   Cash. Existing ledgers may have zero methods. No default-selection behavior,
   backfill or repair; any required-system-Cash alternative needs a separate
   provisioning/compatibility amendment before planning it.
4. **Card metadata and mutability:** retain network/nickname/institution as optional
   nullable bounded descriptors; require exact four ASCII digits in last_four for
   cards, null for Cash. Make type/last_four immutable; correction/replacement uses
   a new card and old-row deactivation. Allow descriptive edits, including clearing,
   and accept that historical displays use current descriptors. No new subtype,
   expiry, account, notes or arbitrary metadata fields.
5. **Text security and naming:** approve trimming/limits, no label or card-metadata
   uniqueness, and the combined **12-or-more Unicode decimal digits** rejection
   for merged free-text descriptors. This intentionally conservative guard has
   false positives and finite coverage; it is not a complete DLP/compliance claim.
6. **Lifecycle/list contract:** always soft-deactivate, even unreferenced; no hard
   delete. Active-only default, explicit active/inactive/all, no pagination, and
   the stable ordering in §7. Retain the spec's GET/POST/PATCH/DELETE surface with
   viewer read/editor+owner write, bounded authorized input and explicit no-store;
   no detail/bulk/default endpoint or frontend management is added.
