# PEI-024 — Transaction CRUD/API

Status: Decisions §22.1–§22.11 approved; durable audit correction returned for review.
No implementation or implementation plan is authorized by this document.
Date: 2026-10-07.
Accepted predecessor: **f9ab5669e89028259b87a8402bc63e0cfef4ba7f**.

## 1. Baseline, authority and scope

The inspected checkout is `pei-023-transaction-allocation` at
**e6f0fd950a1a5cd61a79ab00f17a7b32921db9f9**, one commit after the accepted
predecessor. That delta changes allocation fixture/privacy tests and validation
evidence, not production behavior. It is **not implicitly accepted by this design**.
The accepted versions of allocation_support and PEI-023 evidence were read with
`git show f9ab566:...`; production files are identical across that delta. Before
planning/execution, use exact accepted f9ab566 plus approved documents, or separately
review/accept and explicitly adopt the later SHA. Do not fold the correction into
PEI-024. This document changes neither predecessor implementation nor evidence.
The accepted PEI-022 LOW membership-removal coverage gap remains deferred.

Authority inspected:

- [AGENTS.md](../../../AGENTS.md), [CODEX_START_HERE.md](../../../CODEX_START_HERE.md),
  [DESIGN.md](../../../DESIGN.md) §§11–14, 26–27, 32,
  [V1_ENGINEERING_SPEC.md](../../../V1_ENGINEERING_SPEC.md) §§6.13–6.15, 6.26,
  10, 15, 33–39, [SECURITY.md](../../../SECURITY.md) §§3–5, 15, 19–20, 25,
  and [IMPLEMENTATION_PLAN.md](../../../IMPLEMENTATION_PLAN.md) PEI-024–026/083.
- PEI-020 [design](2026-10-04-pei-020-category-schema-api-design.md),
  [ADR-0005](../../adr/0005-pei-020-customizable-defaults.md), Category service/HTTP
  parser and real isolation tests; [category author guide](../../testing/categories.md).
- PEI-021 [design](2026-10-05-pei-021-payment-method-schema-api-design.md),
  [ADR-0006](../../adr/0006-pei-021-ledger-payment-methods.md), PaymentMethod model,
  service/HTTP parser, isolation tests and exact INSERT/response ownership witness.
- PEI-022 [design](2026-10-06-pei-022-transaction-schema-design.md),
  [ADR-0007](../../adr/0007-pei-022-transaction-schema.md), Transaction model,
  TransactionAmount, migration and schema/relationship/financial privacy tests.
- PEI-023 [design](2026-10-06-pei-023-transaction-allocation-design.md),
  [plan](../plans/2026-10-06-pei-023-transaction-allocation.md),
  [ADR-0008](../../adr/0008-pei-023-transaction-allocation.md),
  [primitive](../../../backend/app/transactions/allocations.py), contracts/model,
  composition/concurrency/isolation/sensitivity tests, and accepted validation record.
- PEI-013 [design](2026-09-30-pei-013-ledger-authorization-design.md), actual
  LedgerAccess/HTTP dependency; PEI-014 [design](2026-10-01-pei-014-cross-tenant-authorization-test-harness-design.md)
  and [tenant-isolation guide](../../testing/tenant-isolation.md);
  [transaction author guide](../../testing/transactions.md).

**Classification convention:** “Required” below means existing repository/user
authority. Concrete PEI-024 contracts described as recommendations, or not already
identified as required, are proposed choices for approval. “Deferred” means no
implementation or placeholder is included now.

| Area | Required now | PEI-024 recommendation | Deferred |
|---|---|---|---|
| Routes | Roadmap create/list/detail/edit/void; V1 §15 specifies five routes including POST /void. | Exact contracts below. | Restore, hard deletion, bulk operations, allocation endpoints. |
| Aggregate | Parent and complete canonical allocations save atomically using PEI-023. | Omitted PATCH allocations retain and revalidate stored content; actual amount/direction/currency changes require an explicit full set. | Itemization, proposals, relations. |
| Authorization | Real JWT, fresh LedgerAccess, scoped queries and service minimum-role checks. | Viewer reads; editor/owner write/void. | Stronger in-flight revocation, RLS, policy engines. |
| History | Void retains the original fact and allocations. | Voided records otherwise immutable; legacy allocation deficiencies remain visible on reads. | Restoration/audit-history UI. |
| Money | Decimal/NUMERIC(19,4), nonnegative parent, positive children, exact sum. | Strict decimal-string HTTP grammar; pinned currency catalog. | FX, currency-dependent rounding. |
| Listing | Pagination is explicit PEI-024 acceptance. V1 lists an eventual filter vocabulary. | Dated keyset pages and the currently useful structural filters. | Merchant/text/amount search and absent-resource filters, staged explicitly below. |
| Audit | SECURITY §20 requires transaction create/update/void records; V1 §6.26 specifies persistent audit_events. | Persist a minimal event in the same resource transaction as each actual financial mutation (§17). | Audit HTTP/UI, generalized dispatch/outbox, unrelated event producers and value-level edit history. |

PEI-024 is backend API/contracts/tests. No PEI-025 frontend, transaction history UI,
TransactionItem, evidence/OCR/proposal acceptance, normalized merchant, transfer
pairing, refund/reimbursement relations, recurrence, reconciliation/import or reports.

## 2. Actual persistence and reusable boundaries

There are seven registered tables; Alembic head is **20261006_0005**. There are
currently no Transaction HTTP routes. The following are accepted, not redesigned:

- Transaction has sixteen columns: id, ledger_id, direction, transaction_kind,
  amount, currency, occurred_on, occurred_at, merchant_display_name, source_name,
  payment_method_id, notes, status, created_by_user_id, created_at, updated_at.
  Amount permits zero. Its optional PaymentMethod FK is the immediate same-ledger
  `(ledger_id, payment_method_id)` pair, not a global-ID-only FK.
- Category has direction_scope outflow/inflow/both, is_active/is_system and
  protected Unclassified. Ordinary defaults can be customized. No fallback repair
  is authorized. PaymentMethod uses **active**, not Category's is_active; Cash is
  an optional singleton including inactive rows, never required/default/system.
- TransactionAllocation has id, ledger_id, transaction_id, category_id, amount,
  source, confidence, user_confirmed, created_at, updated_at. Positive rows,
  same-ledger parent/category FKs and one canonical row per category are enforced.
  Provenance includes user/model/learned_rule/item_rollup/default_unclassified.
- PEI-023's `replace_allocations_in_transaction` requires editor-minimum access
  and an active root psycopg Connection with real READ COMMITTED / READ WRITE,
  UTC, lock_timeout=5s, statement_timeout=10s; no autocommit/savepoint. It locks
  the scoped parent, then one Category FOR SHARE at a time in ascending UUID order,
  validates eligibility/exact total, applies a scoped diff, checks stored results
  and returns provisional immutable records plus changed. It never commits.
- Exact unchanged inactive Category retention includes amount, source, confidence
  and user_confirmed. Retained allocation IDs/created_at persist; unchanged rows
  retain updated_at. Voiding has no child deletion/status hook.

PEI-024 adds **one audit_events migration** after 20261006_0005, using the existing
V1 §6.26 table contract (§17). No Transaction/Allocation/Category/PaymentMethod
schema or index changes are needed. It also adds wire DTOs, a small resource-specific
service/HTTP adapter, local currency data and resource-specific tests. No generic
repository, event/outbox framework, new money framework, replacement allocation
implementation or production test flag.

## 3. Routes, roles and replay semantics

All paths start `/api/v1/ledgers/{ledger_id}/transactions`.

| Method/path suffix | Minimum role | Request | Success |
|---|---|---|---|
| GET collection | viewer | Validated list query (§10); body ignored | 200 TransactionListResponse |
| POST collection | editor | TransactionCreate (§5) | 201 TransactionDetail; relative Location to its real detail route |
| GET /{transaction_id} | viewer | No query parameters; body ignored | 200 TransactionDetail |
| PATCH /{transaction_id} | editor | TransactionPatch (§6) | 200 TransactionDetail |
| POST /{transaction_id}/void | editor | No query parameters or body | 200 TransactionDetail, including unchanged allocations |

Owner includes editor; no owner-only financial operation. Each service repeats
the explicit minimum-role check. DELETE, PUT, restore and all allocation routes
are absent, as are new test-only production routes. A matched route's auth/errors
and successes use **Cache-Control: no-store**. No ETag/conditional-write semantics.
Framework routing misses/method mismatches are not a new global API policy.

POST is **not replay-idempotent**: two requests, even financially identical, can
create two UUID-distinct facts. No Idempotency-Key contract, deduplication/upsert or
automatic replay. An Idempotency-Key header grants no guarantee and is not consumed.
PATCH uses absolute assignments: repeating it without intervening changes is a
no-op after validation, with stable timestamps. Repeated void is a no-op success.
None of these facts authorizes a generic client/service mutation retry.

## 4. Authentication before raw resource validation

Preserve this order for matched protected routes:

```text
PEI-011 bearer verification
→ PEI-013 ledger syntax + fresh local User/membership + server-selected minimum
→ raw transaction path/query/media/body validation
→ fresh resource Session and transaction
→ scoped resource SQL and locked candidate validation
```

No FastAPI UUID/enum/typed Query/Body dependency may validate Transaction input
before LedgerAccess. Capture transaction_id from Request.path_params and queries
from duplicate-preserving multi_items. Manually document request/response schemas
in OpenAPI without enabling early parsing. The path UUID grammar is exactly 36
hyphenated hexadecimal characters, either case; malformed item ID gets private
404. DTO/query UUID fields use that same syntax, but malformed values there get
422. Server outputs UUIDs in canonical lowercase form.

Absent/invalid authentication retains PEI-011's exact responses. A malformed ledger
still causes zero DB checkouts. Invalid Transaction path/query/body may have used
the earlier membership transaction, but must cause no resource Session checkout.
Resolve a scoped existing target before row-dependent decisions about voided state,
merged direction/kind, retained methods or omitted allocations. Never globally fetch
the target to diagnose why it is missing. Routing/protocol errors before FastAPI
are outside this application-level precedence guarantee.

### Bounded JSON and input shape

Recommend **65,536 received bytes**, fixed for POST-create/PATCH, and at most
**100 allocation entries** in an explicit set. This supports 4,000-codepoint notes,
bounded labels and a substantial manual split without exposing the unbounded
internal primitive as an unbounded public lock loop. These are HTTP/service input
limits, not a migration or retroactive maximum on historical child rows.

After authorization, stream incrementally and check accumulated bytes plus the
next chunk before appending. Do not call body()/json() first. Stop at overflow;
retain at most the cap and do not drain the remainder. A valid Content-Length can
reject early but absent/chunked/understated values cannot bypass actual byte counting.
This bounds the application's retained buffer, not a transport's preallocated chunk.
All independent field and byte limits apply; excessive JSON whitespace/escaping can
reach the body cap even if decoded field lengths would pass.

Require application/json, optionally charset=utf-8, and no Content-Encoding other
than identity. Reject ambiguous duplicate media/encoding headers or unsupported
charset/encoding with 415; no decompression. Malformed/duplicate Content-Length
is 422 at this boundary when not already rejected by the server. Strict UTF-8
decoding, one JSON object, no duplicate keys at any nesting depth, no NaN/Infinity,
no unknown fields at any level. Malformed/deeply invalid JSON is fixed 422.
No writable field needs a JSON numeric token: reject numeric tokens directly
during request decoding rather than converting money through float. Booleans are
not numeric coercions. Unknown/duplicate query keys are 422 after authorization.

Void accepts an absent/empty body; reject on the first nonempty chunk with 422
without accumulating it. It needs no JSON Content-Type. GET bodies are ignored
and never influence selectors. Preserve cancellation/disconnect propagation;
cancellation of the waiting HTTP task does not prove a worker's commit was undone.

## 5. Create and exact wire values

TransactionCreate is strict and separate from ORM/internal allocation records.

| Field | Create requirement and meaning |
|---|---|
| direction | Required exact inflow/outflow. |
| transaction_kind | Required purchase/income/refund/reimbursement/transfer/adjustment. |
| amount | Required nonnegative MoneyString below. |
| currency | Required exact catalog code below; no ledger-base-currency fallback. |
| occurred_on | Required business DATE string. |
| occurred_at | Optional, default null; precise offset-bearing instant. |
| merchant_display_name | Optional, default null; current free-text label. |
| source_name | Optional, default null; current free-text source label. |
| payment_method_id | Optional, default null; selection validated under a scoped lock. |
| notes | Optional, default null. |
| allocations | Required array, including explicit [] for zero. Each element has exactly category_id and positive amount. |

Server generates Transaction/allocation UUIDs, sets ledger_id from access,
created_by_user_id from access.user_id and status=confirmed. Forbid all those
authority/identity/status/timestamp fields in input, including client allocation
IDs, source, confidence and user_confirmed. Reject unknown attributes rather than
discard them. Both merchant and source labels may be present; no new payee entity.

Every successful create is a balanced aggregate. Positive amount requires one or
more positive allocations summing exactly to it; zero requires an empty set.
Duplicate category IDs are invalid. PEI-023 remains the sole canonical balancing
and category-eligibility validator; no intermediate parent is committed.

### MoneyString and confidence

Recommend ASCII grammar **`(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,4})?`**, full match,
with the existing NUMERIC(19,4) upper bound. Examples of accepted representations
are `"0"`, `"1.23"`, `"1.2300"`; normalize output to exactly four places,
including `"0.0000"`. Positive allocation input also rejects all zero forms.
Reject JSON numbers, signs/negative zero, exponents, commas, surrounding whitespace,
leading-zero integer forms such as `"01"`, non-ASCII digits, missing integer or
fraction digits and more than four fractional digits, even trailing zeros.

The wire grammar is intentionally narrower than PEI-023's internal Decimal binder,
which accepts redundant trailing zeros at larger exponents. Convert accepted
strings directly to Decimal, never float; canonicalization uses a fresh sufficient
context, not ambient precision. PEI-022's bounds and PEI-023's exact summation remain
the final typed/service guards. No minor-unit rounding or arithmetic in the UI is
made authoritative by this contract.

Public requests/responses contain **no confidence field** in PEI-024. Existing
internal confidence remains Decimal or None and is preserved when retaining rows.
A future API exposing it must use a similarly strict decimal-string/null contract;
that API is not added now.

### Currency

Required authority is a three-character ISO 4217 code; CHAR coercion alone cannot
validate the caller's string. Recommend an exact ASCII `[A-Z]{3}` input and an
offline, checked-in, versioned allowed-code set derived from SIX's **current and
historical** lists, excluding **XTS and XXX**. Historical codes are allowed for
manual historical facts without enforcing withdrawal-date ranges. Other listed
currency/fund units remain codes, not new account types. Unknown/withdrawn-but-not-
catalogued/private codes are rejected; do not lowercase/trim/truncate or infer USD.

SIX publishes current and historical ISO lists as maintenance-agency data; ISO
also describes the historical-code list. This makes it possible to validate old
records without a live network lookup. [SIX currency data](https://www.six-group.com/en/products-services/financial-information/market-reference-data/data-standards.html),
[ISO currency-code overview](https://www.iso.org/iso-4217-currency-codes.html).

At implementation, derive and review the small code set from the official downloads
with source URLs, retrieval/publication versions, checksums and exclusions recorded
alongside it. No new Python package or runtime/startup download is needed. Changes
are reviewed data updates, not silent remote policy changes. This design inspected
the official landing pages; it does not claim a complete vendored catalog has been
downloaded or validated already. Currency minor-unit metadata does not override
PEI's four-place storage; no currency conversion, rate or sum across currencies.

Validate currency on creation and whenever PATCH supplies it. An unchanged omitted
legacy code remains readable/retainable even if absent from the pinned catalog;
voiding never depends on catalog membership. Generic DESIGN language allowing an
unknown extraction value does not imply a new unknown-currency confirmed-transaction
sentinel. Supporting unknown currency for confirmed saves would need a separate
product/schema decision.

### Date/time and text

- occurred_on: exact valid Gregorian `YYYY-MM-DD`, years 0001–9999, no timestamp,
  whitespace or inferred today. Future dates are allowed. The business date is
  independent of occurred_at's UTC or ledger-local calendar day.
- occurred_at: null or RFC3339 subset `YYYY-MM-DDTHH:MM:SS[.1–6 digits](Z|±HH:MM)`;
  valid calendar/time/offset, uppercase T/Z, explicit known offset. Reject naive
  input, leap-second/24:00 forms, -00:00 unknown-offset form, more than microsecond
  precision and values that cannot normalize into the supported UTC datetime range.
  Store/output UTC; do not derive or overwrite occurred_on or ledger timezone.
- merchant_display_name/source_name: null or strict string, reject Cc/Cs anywhere,
  trim ordinary Unicode boundary whitespace, then 1–255 Unicode code points.
  Preserve internal spacing/case; no normalization, merchant matching or exclusivity.
- notes: null or strict string; normalize CRLF/CR to LF, reject Cs and Cc except
  LF and horizontal TAB, trim boundary whitespace, then 1–4,000 code points and
  at most 16,000 UTF-8 bytes. Multiline text is supported. Blank is invalid, not
  an implicit null; send null to clear. No NFC/NFKC or universal DLP claim.

Response text represents stored history, including older values exceeding new
write limits; never silently trim/truncate history on GET. Input DTO limits must
not be copied onto response DTOs in a way that makes otherwise representable
legacy facts unreadable. JSON escaping is required; no frontend rendering is added.

## 6. PATCH, omission, manual provenance and legacy balancing

PATCH permits the same eleven fields as create, optional by omission, with at
least one present. Status and server-owned fields remain forbidden even when the
supplied value matches storage. Omitted means unchanged. Null clears only
occurred_at, merchant_display_name, source_name, payment_method_id and notes;
required financial fields and allocations cannot be null. [] explicitly requests
the empty allocation set. The locked merged candidate must obey PEI-022's matrix:

| Kind | Legal direction |
|---|---|
| purchase | outflow |
| income/refund/reimbursement | inflow |
| transfer/adjustment | either |

Reject invalid combinations with fixed 422. Never flip direction/kind or infer a
refund relation. Changing currency is manual correction of the whole fact, not FX.

**Recommended allocation omission rule:**

| PATCH case after locking current parent | Required behavior |
|---|---|
| amount, direction or currency actually changes | allocations must be present as the entire desired set; otherwise 422. Even a both-scope category does not waive explicit financial intent. |
| Those values unchanged, allocations omitted | Load the current complete set and reconstruct the identical internal inputs, preserving provenance. Always call the primitive to revalidate balance/eligibility. |
| allocations supplied | Treat it as whole-set replacement; never row-by-row add/remove. |
| Positive parent with allocations=[] | Exact-balance failure, 422. |
| New amount zero with allocations=[] | Remove the previous set atomically. |
| Empty PATCH | 422 before resource Session. |

An explicitly supplied equal amount/direction/currency is not an actual change
requiring retransmission; compare normalized values to the locked current row.
Changing only kind still requires the merged direction/kind check and primitive
revalidation. The server does not manufacture Unclassified on create/edit/read.
PEI-025 must construct a complete set, including an explicit fallback remainder
when its own approved UI behavior calls for it; the backend checks all arithmetic.

### Public manual input versus stored provenance

Clients choose only category_id and amount. Translate those into PEI-023 inputs:

- New row, or retained category with a changed amount: **source=user,
  confidence=None, user_confirmed=true**. Saving a manual classification is user
  confirmation, not a fabricated confidence score.
- Retained category with exactly the same amount: preserve its stored source,
  confidence and user_confirmed, whether allocations were omitted or supplied.
  Comparing category/amount uses the locked current set, not client provenance.
- Removed/re-added categories receive new manual provenance and new row identity.

This is a narrow manual-DTO adaptation; all balance, active/scope, fallback and
canonical replacement logic stays in PEI-023. It allows a full resubmission to
retain an inactive historical row exactly, including non-user provenance. It also
prevents an unrelated edit from falsely rewriting prior classification history.
There is no “confirm unchanged model result” operation now; proposal review owns
that later. Client source/model/confidence/confirmation fields always fail validation.

Explicit sets are limited to 100 rows. An omitted historical set is not truncated
or rejected merely because an internal predecessor writer created more than 100
rows; it is loaded and revalidated under bounded database statements. The public
limit constrains supplied replacement work, not database-wide historical cardinality.

## 7. PaymentMethod selection and complete lock order

Null is valid. For a non-null candidate, query **id AND access.ledger_id**, never a
global lookup. New/changed selections require `PaymentMethod.active=true`.
The unchanged currently referenced method may remain inactive, including explicit
resubmission of the same UUID. Clear-to-null is allowed; selecting an inactive
method again after clearing is a new selection and fails. No auto-reactivation,
Cash initialization or type-based privileges. Missing and foreign valid UUIDs
produce the same private 404 before active/type information can be observed.

Recommended supported mutation lock order:

```text
Transaction FOR UPDATE (or own new row, then explicit parent lock)
→ candidate PaymentMethod FOR SHARE, when non-null
→ PEI-023: same Transaction lock, then requested Categories individually
  FOR SHARE in ascending UUID order
→ allocation DML and final parent timestamp/materialization
```

Lock the non-null candidate even when retained; validate the inactive exception
against the locked prior parent reference. A single candidate needs no payment-ID
sort. Never lock a PaymentMethod before an existing Transaction, nor invoke a
separately committing PEI-021 service inside the aggregate operation. Do not acquire
new PaymentMethod locks after category locks. PEI-023's reacquisition of the same
already-held parent lock introduces no reverse dependency.

FOR SHARE blocks ordinary active-flag updates; KEY SHARE does not provide that
selection guarantee. If deactivation commits first, a new selector waits, sees
inactive and fails. If selection locks first, deactivation waits through the entire
save, then may deactivate without changing the historical reference.
[PostgreSQL row-lock modes](https://www.postgresql.org/docs/17/explicit-locking.html).

PEI-021 currently locks only its method row and does not then lock Transactions;
PEI-020 locks only its Category. Standalone PEI-023 locks parent then Categories
and never PaymentMethod. Thus supported paths introduce no opposite Payment→parent
or Category→parent acquisition. Future bulk/relation operations must design their
own parent order; none is added here. Privileged delete/rekey/FK races may still
abort and must roll back without retry; no claim eliminates all possible DB deadlocks.

## 8. The concrete aggregate owner and publication boundary

Recommend keyword-only resource services requiring LedgerAccess and a fresh Session:

```text
list_transactions(access, session, query) → detached list bytes
get_transaction(access, session, transaction_id) → detached detail bytes
create_transaction(access, session, data) → detached created detail plus location ID
update_transaction(access, session, transaction_id, data) → detached detail bytes
void_transaction(access, session, transaction_id) → detached detail bytes
```

These are contracts, not implementation signatures to begin coding. No raw user ID,
role or redundant ledger_id parameter. No ORM instance/lazy relationship escapes.
The HTTP worker opens/closes one fresh resource Session from the existing engine.
The service rejects active/failed/pending-write Sessions and active bound Connections
before resource acquisition. Use Core statements on **session.connection() inside
one session.begin()**; never engine.begin() as a second independent transaction.
No arbitrary ORM autoflush or cached parent object is authoritative.

Mutation owner establishes READ COMMITTED / READ WRITE, UTC and transaction-local
5s lock/10s statement timeouts with driver SQL before any resource query. Existing
pool/connect bounds remain. Check actual psycopg transaction/autocommit behavior;
SQLAlchemy logical begin alone is insufficient. The primitive verifies its accepted
contract; PEI-024 must satisfy it, not change or work around it.

### Create

Validate wire values and the create matrix first. In the resource transaction,
insert the server-owned parent with payment_method_id initially null, then lock
that own scoped row. This avoids acquiring a PaymentMethod FK lock before the
explicit parent→method order. Lock/validate a requested method, assign its ID on
that same row, construct manual AllocationInputs and call the unchanged primitive
on the same connection. The temporary allocation-less parent is uncommitted and
cannot escape. Insert its transaction.created audit event on that connection,
then materialize/validate the detached aggregate before the single commit.

### PATCH

Lock scoped parent; missing/foreign is 404 before stored-state checks. Reject voided
state. Load current children scoped to ledger/parent; compute the merged candidate,
allocation omission rule and manual provenance. Validate its matrix and requested
values; lock/check the candidate payment method. Execute changed parent fields on
the same connection, then invoke the primitive. Earlier parent updates are allowed
inside this transaction precisely because every allocation failure must escape it.

After primitive success, set parent.updated_at with statement_timestamp() only if
parent fields or the canonical child set actually changed. Never edit amount or
direction after primitive validation. A second parent timestamp update is not a
second transaction/commit. Retain id, creator and created_at. If parent fields or
the canonical child set changed, insert one transaction.updated audit event in
the same transaction. Equal complete PATCH leaves every parent/child field and
timestamp stable after revalidation and inserts no audit event.

### Failure and success

```text
try:
    with resource transaction:
        establish settings
        scoped locked parent and payment work
        allocation primitive on the same Connection (create/edit)
        final timestamps; audit INSERT for the actual create/update/void
        detached DTO validation and private serialization
except:
    classify/map after outer rollback/exit
else:
    optional summarized diagnostic for confirmed outcome (not the audit INSERT)
    return detached service result
HTTP adapter constructs success Response and ASGI emits it
```

The audit INSERT never owns or commits another transaction. Its failure must
escape exactly like allocation or materialization failure; a save without its
required event cannot be reported as successful. No expected domain error is
caught/suppressed inside the transaction. A pure AllocationTotalMismatch does not
automatically poison PostgreSQL: allowing the
context to exit normally would commit parent-only work. This real service must
prove the propagation rule, not rely on PEI-023's test-local owner evidence.
DTO/serialization/postcondition failures also escape and roll back. No savepoint
that releases invalid parent work, no inner allocation commit and no success
Response object before acknowledged outer commit. Prepared private bytes are allowed;
they are not publication. The separately completed membership transaction is not
part of the one **resource** commit count.

Connection failure during commit can mean the whole aggregate **and its audit
event** committed, or neither. Return a safe failure, no prebuilt success body/
Location, no replay/compensating delete and
no assertion that nothing happened. After acknowledged commit, a lost HTTP response
likewise does not undo the save. The user may inspect own-ledger history, but matching
financial fields cannot prove an uncertain POST's identity. Durable replay safety
requires a later explicit idempotency design, not heuristic duplicate matching.

## 9. Read contracts and coherent snapshots

Recommended TransactionDetail has exactly:

```text
id, direction, transaction_kind, amount, currency,
occurred_on, occurred_at, merchant_display_name, source_name,
payment_method_id, notes, status, created_at, updated_at,
allocations: [{category_id, amount}, ...]
```

Money strings always have four places; dates use YYYY-MM-DD; present instants and
timestamps use UTC `Z` with six fractional digits. Nullable values appear as null.
Allocations use the primitive's category UUID ascending order. No allocation IDs,
source/confidence/confirmation, timestamps, ledger/user IDs, creator identity,
roles, category names or payment descriptors. Those provenance fields remain
internal until a product requirement exposes them. Current Category/Payment APIs
already supply display metadata; no category-name snapshot or joins for labels.

For GET detail, recommend **one short REPEATABLE READ / READ ONLY resource
transaction**, UTC and the existing local timeouts established before queries.
Load the scoped parent and then its scoped allocations on the same connection,
validate/materialize a detached detail, and release the snapshot before returning.
No write locks. A parent read before concurrent commit X and child read after X
still describe the same pre-X snapshot. The independent authorization transaction
remains PEI-013 READ COMMITTED / READ ONLY.

Alternatives: one LEFT JOIN statement also provides a coherent detail and avoids
stronger isolation, but repeats parent columns or adds aggregation/reconstruction;
it is a valid future simplification with equivalent tests. Two statements at
READ COMMITTED are rejected because their snapshots can differ. A parent write
lock for GET adds unnecessary reader/writer blocking. PostgreSQL distinguishes
statement snapshots at READ COMMITTED from a transaction snapshot at REPEATABLE
READ. [PostgreSQL isolation](https://www.postgresql.org/docs/17/transaction-iso.html).

Mutation responses are materialized under their parent lock using current own
writes; they need no second read transaction. A read's successful transaction exit
releases resources; it creates no financial commit/publication claim.

TransactionSummary for list has all scalar Detail fields **except notes**, and no
allocations field. It thus includes id/date/amount/currency/direction/kind/status,
merchant/source, optional instant/payment ID and row timestamps. Use one scoped
SELECT for the page and any EXISTS category predicate, with READ COMMITTED / READ
ONLY. Do not load every allocation or add total-count/financial-total queries.
Each summary is a stored fact, not a claim its legacy allocations are balanced.

TransactionListResponse is exactly
`{"transactions": [TransactionSummary, ...], "next_cursor": string|null}`.
No notes/previews, labels from other resources, global counts or inferred totals.

## 10. List filters and cursor pagination

Recommend these sole query keys now; unknown/repeated keys, even equal repeated
values, fail fixed 422 after authorization:

| Key | Meaning |
|---|---|
| date_from, date_to | Optional inclusive business-date bounds; strict DATE grammar, from <= to. |
| direction | Optional exact inflow/outflow. |
| kind | Optional exact transaction_kind enum; the query name remains V1's kind. |
| status | confirmed, voided or all; **default all**. |
| category_id | Optional syntactically valid UUID; a scoped allocation EXISTS filter. |
| payment_method_id | Optional syntactically valid UUID; exact scoped-parent FK value filter. |
| limit | ASCII integer 1–100, default **50**; no sign/whitespace/leading zeros. |
| cursor | Optional opaque continuation token below. |

Filters combine with AND. A legal but impossible kind/direction filter combination
returns an empty list rather than asserting a new invalid stored fact. Foreign and
missing **filter** IDs both produce empty 200 results; do not look them up globally
or report their active/type/existence. This differs from attaching a missing child
in a write, which gets private 404. Inactive and system categories/payment methods
may filter historical references. No `payment_method_id=null` text shorthand.

Category EXISTS must constrain allocation.ledger_id=access.ledger_id,
allocation.transaction_id=Transaction.id and the requested category ID, while the
outer Transaction WHERE independently constrains access.ledger_id. No global join
or DISTINCT workaround that hides incorrect scoping. The payment filter needs no
PaymentMethod join. Do not fetch/filter all tenants in Python.

V1 §15's merchant, min_amount, max_amount and search vocabulary is deliberately
staged to PEI-083 structured search; has_evidence and reimbursement_group_id also
require their absent domains. `page`/offset, custom sort, totals, currency search
and bulk history export are not accepted now. This staged subset needs approval
and an ADR annotation; the eventual V1 filter requirement is not erased.

### Cursor contract

Order is **occurred_on DESC, id DESC**, using the existing ledger/date/UUID index.
Fetch limit+1, return up to limit and produce next_cursor from the last returned
row only if the extra row exists. An empty/final page has null cursor. Continue
with the lexicographic `(occurred_on, id) < (last_date, last_id)` predicate, always
alongside ledger and all current filters. The anchor row need not still exist.

Recommend versioned, unpadded base64url of bounded UTF-8 JSON with exactly
`v:1`, `occurred_on`, `id` and `scope` (a lowercase SHA-256 digest). Scope hashes
canonical JSON of authorized ledger UUID and all normalized effective filters,
including default status; omitted optional filters are explicit null. Exclude
limit so page size can change. Serialize normalized UUID/date/enum values in fixed
key order; the cursor is deterministic for the same anchor/filter tuple. Token cap
**1,024 ASCII characters**, decoded payload cap **768 bytes**, complete raw query
cap **4,096 bytes**, all checked after authorization and before resource checkout.
Reject bad alphabet/padding/UTF-8/JSON/duplicate or extra keys/version/date/UUID/
digest shape/context with 422 validation_error. The version must be the JSON
integer 1, not true, a float or a string; monetary parsing is never involved.
No global anchor-ID lookup.

This token is opaque to API consumers but **not signed, secret or authorization**.
The unkeyed digest detects context mismatches; it does not prevent forgery. A caller
can deliberately construct a different valid navigation position but cannot change
access.ledger_id or omit filters. No secret rotation/crypto/session state is added.
Reuse across another ledger/filter fails context validation without revealing data.
Cursor values encode private record information: do not log query strings/tokens.

Unchanged rows have a deterministic total order, including equal dates. Pages are
not an exported database snapshot: concurrent inserts, changed dates or changed
filter membership can move records, yielding omissions/repeats across page requests.
Document refresh/restart behavior rather than promising snapshot pagination.
Voided facts and transfers remain visible by default; reporting inclusion is a
separate concern. No offset pagination fallback.

## 11. Void, concurrent editing and state policy

POST /void locks the scoped Transaction FOR UPDATE. An already-voided row returns
its current detail with no DML/timestamp change. Otherwise change only status to
voided and updated_at, retaining every other parent field and every allocation
field. Insert one transaction.voided audit event for that actual transition.
Materialize under the same lock, then commit once and publish. A repeated void
inserts no new event. Do not invoke replacement merely to void: it would reject
historical deficiencies and could
change classification. Voiding a legacy unallocated/unbalanced fact is permitted.

Any ordinary PATCH of a voided target returns **409 transaction_voided**, including
an otherwise no-op or metadata-only request. No restore operation; status is never
a generic PATCH/create field. This immutability is an API policy, not a new database
trigger or a claim of tamper-proof/value-level audit history. The durable event
records the transition without copying the financial content. Detail/list continue
to show voided rows.

Both PATCH and void use the parent lock. If edit commits first, void preserves that
entire edited aggregate. If void commits first, waiting edit reads voided and fails
without changes. Repeated concurrent voids converge on one transition. Concurrent
PATCH uses the current locked row: same-field last successful serialized value wins;
disjoint fields merge when both resulting aggregates remain valid. Allocations are
whole-set replacements, so their last valid serialized set wins, not per-row merge.
No updated_at-as-version, ETag, stale-edit conflict detection or invisible retry.

## 12. Legacy and corrupted-state behavior

Separate “row satisfies persistence constraints” from “public save has a valid
aggregate.” No financial-data migration/backfill/read-time normalization or
category repair. The additive audit migration does not reconstruct earlier events.

| Stored state | GET/list | PATCH | Void |
|---|---|---|---|
| Positive amount with no allocations; zero with inappropriate children; unbalanced set | Return representable stored data honestly; detail shows the actual set. | Omitted allocations cannot commit invalid state: 409 transaction_state_conflict. Explicit complete valid replacement can correct it atomically. | Allowed, preserves all fields except parent status/update time. |
| Inactive current method | Readable. | Unchanged reference allowed; new inactive selection rejected; clear/change to eligible method allowed. | Allowed. |
| Inactive allocated category | Readable. | Exact unchanged retention/removal per PEI-023; changed/re-added inactive selection rejected. | Allowed. |
| Stored direction-incompatible category or selected malformed fallback | Readable without joining/reclassifying labels. | Omitted invalid set gets state conflict; explicit replacement must pass primitive. No fallback repair. | Allowed. |
| Missing unrelated fallback | Readable. | A valid ordinary set needs no global fallback check; selecting its missing ID gets private 404. | Allowed. |
| Legacy text/currency outside new write limits/catalog | Readable if representable under the persisted types. | Omitted scalar retained; supplied scalar must pass current input rules. Allocation revalidation still required. | Allowed. |
| Known stored-value violations detected by explicit validation, such as a nonfinite amount | Fixed 409 transaction_state_conflict, no partial success payload; list fails the page rather than silently drops rows. | No generic repair; require an explicitly supported valid candidate, otherwise state conflict. | No misleading success if the preserved response cannot be represented; rollback. |

The service need not independently calculate allocation balance to detect legacy
problems. When allocations are omitted, it reconstructs existing internal records
and calls the primitive. Fixed eligibility/total/fallback failures originating from
that retained set map **after rollback** to transaction_state_conflict. If allocations
are explicit, use the specific request errors in §13. Unexpected programming/SQL
defects remain 500; do not broadly turn exceptions into “corrupt state.”

An explicit correction replaces the current canonical classification only; it is
not a historical-version reconstruction. Replacing the whole invalid set with an
explicit valid one is permitted by PEI-023. Reads never imply that transfers or
voided facts count in future totals; no reporting is implemented.

## 13. Error envelope, ordering and privacy

Use `{ "error": { "code": ..., "message": ..., "details": {} } }`.
No field values, Pydantic input, totals, names, IDs, SQL/constraints or actual/required
roles. Fixed 404 is exactly `not_found` / `Not found.` everywhere below.

| Condition | Status/code | Fixed message or preserved contract |
|---|---|---|
| Missing auth / invalid token / malformed auth transport | 401 authentication_required / 401 invalid_token / 400 invalid_request | Unchanged PEI-011. |
| Provider or membership lookup unavailable | 503 identity_provider_unavailable / authorization_unavailable | Unchanged PEI-011/013. |
| Inaccessible/missing/revoked/unprovisioned/malformed ledger | 404 not_found | Not found. |
| Known member lacks role | 403 insufficient_ledger_role | Insufficient ledger permission. |
| Malformed/missing/foreign Transaction item ID | 404 not_found | Not found. |
| Well-formed missing/foreign requested PaymentMethod or Category | 404 not_found | Not found. |
| Body exceeds cap | 413 request_body_too_large | Transaction request too large. |
| Unsupported media/encoding | 415 unsupported_media_type | JSON content required. |
| Invalid JSON/query/cursor/field/money/date/currency/matrix, missing required explicit set | 422 validation_error | Invalid transaction request. |
| Explicit set total mismatch | 422 allocation_total_mismatch | Allocations must equal the transaction amount. |
| Explicit selection violates category active/scope rule | 422 allocation_category_ineligible | Category cannot be selected. |
| Explicit selected fallback/provenance state incompatible | 409 allocation_state_conflict | Allocation state is incompatible. |
| Newly selected inactive method | 422 payment_method_ineligible | Payment method cannot be selected. |
| PATCH target is voided | 409 transaction_voided | Voided transaction cannot be edited. |
| Retained invalid aggregate/unrepresentable stored state | 409 transaction_state_conflict | Transaction state requires correction. |
| Recognized resource DB/pool availability failure, including unconfirmed commit | 503 transaction_unavailable | Transaction operation unavailable. |
| Unexpected internal/constraint/materialization defect | 500 internal_error | Internal error. |

Use the existing narrow database_unavailable predicate and acquisition/pool timeout
handling; do not classify every OperationalError/IntegrityError as 503 or every FK
as client 404. Expected selection/matrix checks precede predictable constraints,
which remain defense in depth. AllocationTransactionContractError and
AllocationInvariantError are internal 500 defects. InvalidAllocationInput from
otherwise validly decoded explicit client data maps to fixed validation; failure
in server reconstruction of stored values is handled as the named state case,
not a blanket exception conversion.

Unexpected driver decoding, enum materialization or programming failures remain
sanitized 500 when they cannot be narrowly classified as a known stored-value
violation. Do not relabel arbitrary response-model/serialization bugs as 409.

Audit INSERT failures use this same narrow resource-error classification after
outer rollback: recognized availability failures are 503, unexpected schema/FK/
constraint/programming defects are 500. No new public audit error or private event
identifier is exposed, and no audit failure is downgraded to a warning and success.

Auth/ledger/role precede any Transaction validation. Valid item syntax/query/body
precedes resource SQL; scoped parent resolution precedes stored-state/child decisions.
The method is checked before categories; categories are checked in the primitive's
UUID order before its total. No “all errors at once” response or foreign lookup for
better diagnostics. Missing-versus-foreign comparisons use equivalent otherwise
valid requests; if an earlier own-ledger error fires, swapping one inaccessible
ID must not reveal a different state of that foreign row.

Every application response on these routes has no-store. Preserve existing Bearer
challenges on authentication-layer 400/401 only, none on resource/authorization
denials. Preserve provider Retry-After; resource/authorization 503 uses Retry-After: 1,
which is not permission to retry a POST blindly. No constant-time equivalence claim.

## 14. Query fit, configuration and predecessor preservation

Existing indexes fit the proposed queries:

- transactions(ledger_id, occurred_on DESC, id DESC): ordered range/keyset history.
- transactions(ledger_id, payment_method_id): method filter and FK referencing side.
- transaction_allocations(ledger_id, transaction_id, category_id): complete set load
  and parent-scoped EXISTS; (ledger_id, category_id): alternate category-filter path.
- Existing PK and parent pair keys: scoped item lookup and relational integrity.

Status/kind/direction filters can filter a ledger's dated range; there is no measured
reason yet for every filter combination to get an index. No speculative text/search/
amount index. Verify representative EXPLAIN/query shape during later implementation
without a brittle assertion on one planner choice. Apart from audit_events and its
two FK-supporting indexes (§17), no table/index changes are needed. No allocation
backfill, `/me` changes or new deployment service/configuration. Static currency
data is packaged application data, not an environment/network feature.

No changes to PEI-011 authentication, PEI-013 READ ONLY membership transaction,
PEI-020 category lifecycle, PEI-021 optional Cash or PEI-023 primitive are required.
PEI-023 does not gain an HTTP reader/wrapper. PEI-024's service owns its own scoped
read logic and uses the primitive only for canonical save validation/replacement.

## 15. Exact HTTP creation and cleanup ownership

The PEI-021 witness is a useful pattern, not an adequate copied receipt rule for
an aggregate with generated child IDs. Recommend a **Transaction API test-local
operation witness**, with no production receipt field/table/header or authorization
override. It covers POST, newly inserted allocation rows during PATCH, and audit
rows created by POST/PATCH/void. audit_events is a business audit requirement, not
a product idempotency or test-receipt facility.

For each operation, a client-local marker and context correlate the request,
server worker, generated UUIDs, actual Core INSERTs, exact resource connection/root
transaction and final commit outcome. Observe/wrap only test-side module allocators
and SQLAlchemy/driver execution boundaries; delegate real behavior. Do not choose
server IDs, mock authorization, retain SQL/parameter payloads or consume RETURNING
rows on behalf of production. Preserve only redacted exact keys and fixed counters/
outcomes. Prove context correlation works through TestClient/threadpool and two
simultaneous requests; an engine-wide uncorrelated event is not evidence.

Cleanup ownership requires **all** of:

1. Exact parent/child/audit UUID generation and successful actual INSERT observations
   for this operation on its one resource transaction, with expected ledger/parent keys.
   Event keys must also match the operation's actor, resource and event type.
   Retained allocations and pre-existing events are not generated creations and
   cannot be adopted.
2. Acknowledged return from the **real DBAPI COMMIT** for that same transaction.
   SQLAlchemy's pre-commit event or service provisional result is insufficient.
3. Independent committed observation of those exact keys and their relationships,
   after requests/workers have finished. Verify expected complete child key set
   and exact newly inserted audit keys; unexpected/unowned references cause
   refusal, not expanded ownership. An audit row found by resource_id alone is
   not creation/commit evidence or permission to clean up that row.

After these checks, register exact creations before later response assertions can
fail. A corrupted response naming another row must fail the HTTP test but cannot
redirect ownership. An acknowledged, witnessed commit followed by a lost/malformed
HTTP response can still authorize cleanup of the exact witnessed creations; this
is a proposed resource-local refinement of PEI-021's valid-receipt rule, justified
by stronger commit evidence. A response ID or matching financial data alone never
qualifies. The test witness is neither product idempotency nor universal knowledge
of commit outcomes.

4xx/500/503/no response do not by themselves grant or revoke ownership: an ordinary
validation rollback has no acknowledged creation; an erroneous 500 after a proved
commit remains a failing test with exact cleanup possible. Lost acknowledgement
has **no commit witness**, even if a row appears later. Fail cleanup closed; run
such controls in their own disposable database whose owning fixture may drop the
whole DB. Do not infer rights from financial equality, reachability or row presence.
Do not reuse a test-reserved generated UUID for another operation during its witness.

PATCH tests use one exact ownership registry per Transaction. Concurrent operations
on it register only their newly committed child/event IDs; do not create independent
cleanup owners that adopt each other's retained rows. Removed allocation IDs may
remain tombstoned in that registry; deleting an already removed owned ID is harmless.
Void creates no allocation ownership, but an actual void creates one witnessed
audit row. A no-op creates neither. Direct synthetic audit setup likewise registers
exact keys only after confirmed commit; rolled-back events grant no ownership.

Cleanup order is exact owned audit events → allocations → Transactions →
methods/categories → membership/ledger/user graph. Audit FKs must be cleared before
the ledger/user graph; deleting events before the financial rows also avoids
test-created dangling resource references. An audit event's resource reference is
not a database FK (§17), so cleanup must explicitly refuse unowned events referring
to an owned Transaction before deleting it. Presence checks authorize refusal only,
never deletion/adoption by resource_id, ledger_id, actor or event type. Preserve
unrelated events even if they have identical metadata. No global truncation except
the exclusively owned disposable database fixture's existing teardown authority.

## 16. Privacy and diagnostics

Do not log money/currency-linked facts, merchant/source/notes, allocation values,
category labels/IDs, payment metadata, raw target/user/ledger IDs, bodies, query
strings/cursors, SQL parameters, token/subject/email data or exception repr/locals.
Keep existing request/SQL debug logging disabled. DTOs and test payload/snapshot/
witness wrappers have fixed redacted repr/str; responses expose only §9 fields.
There is no universal DLP claim for free text or protection against host/debugger
compromise. These are diagnostic-log restrictions. The private audit table stores
only the necessary actor/ledger/resource identifiers expressly required by V1
§6.26, under the separate minimal-content rules in §17; do not echo them in logs,
responses or validation evidence. Audit ORM records and test wrappers have redacted
representations, and audit rows participate in full-field private snapshots.

Fixed exception strings and `raise ... from None` alone do not remove private
arguments/locals/context. Public handlers map after the resource owner has unwound;
never serialize raw Pydantic errors or log SQLAlchemy exceptions. Test work, fixture
construction, teardown, observer, response-reconciliation and scanner frames must
finish/unwind before a fixed outer failure. Keep full all-field equality and
redacted transitive pytest fixture representations. Safe labels alone do not make
payload-valued parametrization/callspecs safe; build data inside protected frames.

PEI-024 must establish these boundaries for its own fixture lifecycle at the accepted
baseline, including setup/teardown failures. The newer e6f0fd9 correction is not
silently imported as a dependency or evidence. Either independently implement the
necessary resource-local protection or adopt that predecessor only after separate
acceptance. Do not weaken assertions by dropping financial columns.

## 17. Durable transaction audit in the resource transaction

**Required, not deferred:** SECURITY §20 requires transaction create/update/void
recording; V1 §6.26 specifies persistent audit_events. PEI-024 will satisfy that
requirement for its supported financial mutations. The proposed diagnostic-log
substitute is withdrawn. No SECURITY/V1 exception or amendment is requested.
ADR-0002/0003's earlier provisioning/authorization deferrals remain narrow and
unchanged; this table's existence does not silently add producers to those paths.

### Existing V1 table authority and narrow persistence choices

Use **exactly the nine V1 §6.26 columns**, retaining the specified nullable fields:

| Column | V1 type/nullability | PEI-024 value/constraint |
|---|---|---|
| id | UUID primary key | Independently generated server UUID; no reuse of Transaction/allocation/request IDs. |
| ledger_id | UUID nullable FK | Immediate FK to ledgers.id, NO ACTION on delete/update. Transaction events always use access.ledger_id. |
| user_id | UUID nullable FK | Immediate FK to users.id, NO ACTION on delete/update. Transaction events always use access.user_id, the acting user, not necessarily the Transaction's creator. |
| event_type | VARCHAR(128) NOT NULL | Fixed service-selected transaction.created, transaction.updated or transaction.voided. |
| resource_type | VARCHAR(64) NULL | Fixed transaction for these events. |
| resource_id | UUID NULL | The created or scoped, locked Transaction.id. |
| request_id | VARCHAR(128) NULL | Canonical server-generated UUID string for this resource operation; never an unchecked client header. |
| metadata_json | JSONB NULL | **SQL NULL for all PEI-024 events**. No before/after financial values, field dumps or request payload. |
| created_at | TIMESTAMPTZ NOT NULL | Database-generated timestamp at event INSERT, stored/read as UTC; use statement_timestamp() on PostgreSQL. No updated_at. |

The table's nullable shape permits later security events without a ledger/user/
resource, as V1 specifies; it is not permission for this writer to omit its known
actor or target. Keep event_type/resource_type as bounded strings, not a global
database enum/CHECK restricted to these three events. Validate the fixed writer
vocabulary internally. Retain normal PostgreSQL type, PK, NOT NULL and FK integrity.
Use the established UUID/UTC model conventions; SQLite gets JSON/timestamp model
and migration smoke equivalents, not JSONB/durability acceptance claims.

V1's generic resource_type/resource_id pair has no polymorphic FK. Do not change
it into a transaction-only composite FK, add parent keys or invent new authority
columns. The private Transaction writer supplies the resource ID from its own
scoped parent and binds the ledger/actor from LedgerAccess. No public caller can
submit audit values. Direct privileged SQL can fabricate resource/ledger pairings;
this audit reference is not an additional database tenant-integrity guarantee.
Payment/Category/Allocation same-ledger FKs and supported mutation scoping remain
unchanged. The user FK is not a membership FK, so removing membership does not
erase events or block on audit membership references. User/ledger deletion or
rekey with retained events is restricted; no cascade or SET NULL silently removes
attribution. This adds no account/ledger-deletion workflow.

Add only indexes on audit_events(ledger_id) and audit_events(user_id) for the two
referencing FKs and scoped internal inspection/cleanup. The PK supports exact event
ownership. No JSON/search/event-type/request-id uniqueness index, reporting index
or transaction linkage column is needed. Request IDs are correlation, not replay
keys; the schema does not promise operation idempotency or one event per resource
for its entire lifetime.

### Event semantics

| Supported outcome | Durable event in the same resource transaction |
|---|---|
| POST creates a valid parent and complete allocations | Exactly one transaction.created. |
| PATCH changes any parent field or canonical allocation row | Exactly one transaction.updated, including allocation-only changes. |
| PATCH validates but changes nothing | None; no state transition occurred and parent/child timestamps remain stable. |
| First confirmed → voided transition | Exactly one transaction.voided, preserving parent facts/allocations. |
| Already voided → repeated void no-op | None; the original void event remains unchanged. |
| GET/list, denied/invalid request, failed save or confirmed rollback | No transaction mutation event. Existing summarized authorization diagnostics remain separate. |

Generate the request correlation once inside the trusted resource operation and
use it for its event and optional sanitized diagnostics. There is no new public
request/response field or required header. Independent requests receive independent
correlation IDs even when financial values match. The service chooses event_type;
no generic HTTP audit ingestion, arbitrary metadata parameter or dynamic dispatcher.
One small private insert routine within the Transaction service is sufficient; it
uses the existing active Connection and cannot open, commit or swallow errors from
another transaction. Internal callers cannot opt out of the owner's audit step.

After final parent/allocation changes and before detached response validation,
insert the event using that **same Connection/root transaction**. A successful save
has one resource commit covering Transaction, allocations and audit together. No
post-commit/background event write, savepoint that forgives event failure, second
Session, outbox, queue, callback delivery or external audit service is introduced.
Authorization still completes its independent READ ONLY transaction first.

The audit INSERT follows the approved Transaction → PaymentMethod → Category
locking sequence. Its normal ledger/user FK KEY SHARE checks add no explicit
ledger/user FOR UPDATE or membership lock. Concurrent audit inserts have compatible
FK locks; there is no new per-ledger serialization point. Current `/me` may briefly
hold the acting User lock but does not acquire existing Transaction/Category write
locks afterward, so it does not introduce a reverse dependency for this path.
Keep the same bounded timeouts and rollback/error classification for FK waits.

Audit failure escapes the outer transaction. Earlier parent/child DML rolls back;
response-materialization failure after the event INSERT also rolls back all three.
No success is constructed until the shared commit is acknowledged. If COMMIT's
acknowledgement is lost, financial changes and event may all have committed, or
none; the API exposes the existing safe failure without retry or compensation.
An event seen later is not a replay receipt or permission for test cleanup. Under
normal PostgreSQL durability settings the committed row survives process/logging
failure; this design does not weaken database durability settings or claim to
survive destructive administrator actions/storage loss.

Supported application code only inserts audit rows: there are no UPDATE/DELETE
operations, retention job or audit API. Later edits/voids append their own event
and never change earlier events. This is a durable action/actor/target trail, not
tamper-evident storage, a before/after financial copy or full version reconstruction.
created_at is event insertion time, not a commit timestamp or guaranteed total
commit ordering across concurrent resources. Values erased by edits cannot be
recovered from empty audit metadata. Existing allocation provenance remains intact.

Optional post-commit logs contain only operation/outcome, generated correlation and
duration. They are observability, **not durable audit**. A logging failure cannot
remove the committed event, retry the mutation or imply rollback. Do not log event,
resource, actor or ledger UUIDs, metadata contents or audit SQL/exception payloads.

### Additive migration and predecessor preservation

Reserve **20261007_0006**, down_revision **20261006_0005**, for audit_events and its
two indexes; confirm the revision is still available when planning. The exact
execution baseline remains accepted **f9ab5669e89028259b87a8402bc63e0cfef4ba7f**,
not the unaccepted e6f0fd9 correction. A revision-number collision requires explicit
reconciliation, not adoption of intervening code.

Upgrade adds an empty table and preserves every column/value of the seven accepted
tables. No fabricated audit backfill, transaction/allocation rewrite, historical
actor inference, `/me` change or previous-event producer is included. Existing
financial rows get events only for later supported actual mutations. Downgrade
removes only PEI-024's audit table/indexes and restores the 0005 schema, preserving
predecessor rows; it **destroys any recorded audit history** and is not a safe
operational rollback after use. Test empty/populated downgrade characterization
in disposable databases only; no routine deletion of production history.

## 18. Required acceptance: public aggregate behavior

Acceptance uses real PostgreSQL, real locally signed tokens/PEI-011 verification
with mocked JWKS, actual fresh PEI-013 membership, PEI-014 independent A/B/shared
scenarios and actual production HTTP routes. No identity/dependency override or
mock membership success. PostgreSQL tests must run with zero required skips/xfails;
SQLite remains model/migration smoke. These are future required proofs, not executed
results. No live-provider/browser acceptance claim follows from backend tests.

### Wire and supported saves

- Every route's role, exact DTO/envelope/headers/OpenAPI and raw validation order.
  Invalid token/transport, wrong role and inaccessible ledger take precedence over
  malformed item/query/cursor, invalid JSON and oversized bodies. Invalid resource
  input uses no resource checkout; malformed ledger uses none at all.
- Byte cap at/below/above boundary with accurate/absent/understated Content-Length,
  chunked streams and oversized individual chunks; duplicate JSON keys at all
  levels, numeric money, unknown nested authority/provenance, media/encoding and
  malformed recursion. No body buffering before auth or resource SQL on rejection.
- Decimal strings at zero, minimum quantum and maximum; lossless four-place output,
  hostile Decimal context, excess scale and non-ASCII/sign/exponent inputs. Currency
  shape/catalog/current/historical/excluded codes and no network/fallback. Strict
  date/offset/microsecond/UTC-boundary and text/null/control/length cases.
- Create exact set, zero empty set, explicit Unclassified, duplicate categories,
  under/over-allocation and missing remainder. Real parent/allocation rows preserve
  exact values, creator identity and manual provenance. Creation never leaves an
  API-created positive parent without balanced allocations.
- PATCH financial-presence/omission/null matrix; same-field/disjoint-field changes,
  exact no-op timestamps, changed-only manual provenance and unchanged historical
  provenance retention. Existing internal non-user rows cannot be forged through
  public fields. Voided rows are immutable; repeated void preserves all fields.
- All legacy/state rows in §12: honest reads, failed unrelated edit on an invalid
  retained set, explicit valid correction, no automatic fallback/repair and void
  preserving deficient history. Transfers/refunds/reimbursements/adjustments keep
  their approved standalone semantics and direction/category rules.

### Real service rollback and publication

Before each failure, snapshot every column of all eight tables consistently,
including audit_events (all nine columns, with redacted diagnostic representations).
Use the actual POST/PATCH owner to cause strict input/domain, unknown/foreign child,
total, inactive/scope/fallback, SQL constraint/lock timeout, postcondition and
response-materialization failures after parent DML where applicable. Domain errors
that leave PostgreSQL usable are essential. Each must leave the outer context and
restore exact parent/child/audit state. New parent/children/events remain absent on
confirmed rollback; no claim is made for uncertain commit. Also raise after
primitive return, during audit INSERT and after audit INSERT. Include a non-SQL
audit-path exception that leaves PostgreSQL technically usable, so rollback cannot
be credited merely to the database aborting itself. Test real void audit failure
as well: status/update time and the entire allocation set must remain unchanged.

Instrument the actual resource connection and Response construction/ASGI send:
one resource commit, no second connection/inner commit, and no successful Response,
status/header/body publication before acknowledged commit. Test pre-commit failure
and physical commit followed by lost acknowledgement separately in owned databases;
no success payload, retry, compensation or accidental ownership in the latter.
At a gate after the event INSERT and before COMMIT, an independent observer sees
none of the pending aggregate/event changes. After acknowledged commit it sees
all of them. For deliberately lost acknowledgement, an observer may verify the
all-or-none database result inside the owned disposable database, without granting
cleanup rights or changing the external failure contract.
Verify actual transaction isolation/read mode/timeouts/autocommit and pooled reset,
not a mock that setting statements were called.

### Durable audit and migration

- PostgreSQL upgrade from exact accepted 0005 creates the nine-column V1 table,
  PK/two FKs/two indexes, correct nullability and UTC timestamp/JSONB types. Model
  and migration agree. Compare every predecessor row/column unchanged; no backfill.
  Verify PK, non-null and invalid non-null FK rejection. Nullable fields remain
  nullable as V1 specifies, while the supported transaction writer always supplies
  actor/ledger/target/correlation. SQLite is portability smoke only.
- Real HTTP create, parent edit, allocation-only edit and first void each append
  exactly one correctly attributed event. Re-read through an independent committed
  connection after the resource Session closes. Inspect all fields: exact event
  type/resource, current LedgerAccess actor/ledger, generated IDs, timestamp and
  SQL NULL metadata. No-op PATCH, repeated void and GET/list append none. Earlier
  events remain byte/value-identical through subsequent updates/voids.
- On a shared ledger, B edits a Transaction created by A: the update actor is B,
  creator remains A, and the audit ledger/resource is the authorized shared target.
  Wrong JWT roles, client user/ledger fields or request-id headers cannot forge
  audit attribution. Unrelated A/B operations never share event ownership.
- Every rejected request/domain failure leaves the event set unchanged. Simulated
  audit failure rolls back parent and allocations through the real owner, with the
  prescribed 500/503 mapping. Logging failure after acknowledged commit cannot
  lose the durable event or roll back/replay the financial mutation.
- Upgrade/downgrade/re-upgrade preserve the seven predecessor tables in populated
  disposable fixtures. Populated downgrade removes audit history as documented;
  tests must not call that a lossless operational rollback. No new audit routes,
  outbox/dispatcher, prior-ticket producer, metadata snapshot or client audit field.
- Test exact owned audit-key cleanup, refusal on unowned resource-linked events,
  unrelated-event preservation and safe failed setup/teardown reports. Native
  failures cover audit DTO/model/witness/snapshot data and SQL exception context,
  not just sanitized public errors. No event identifiers enter committed evidence.

### A/B parent and child isolation

- A/A and B/B list/create/detail/edit/void succeed at the appropriate role. A-token
  B-ledger and the reverse deny privately for every method with complete unchanged
  state. Same display metadata and duplicate financial values remain independent.
- Under A's authorized ledger, B Transaction UUID equals a random missing UUID for
  detail/edit/void; reverse too. Include confirmed/voided, allocated/legacy-unallocated
  and active/inactive method references. Compare status/code/message/body/headers.
- A Transaction plus B method ID and B category ID each independently match missing
  child behavior on create/edit. Include active/inactive Cash/card, ordinary active/
  inactive/system categories; foreign active/scope/type never changes denial.
- List contains exactly expected own IDs on every page/filter, never foreign or
  nested data. Category/method foreign filter IDs equal missing-filter empty pages.
  Same-date pagination, final/empty pages, anchor deletion, invalid/context-mismatched
  cursor and changing limit keep scoped ordering; no snapshot-across-pages claim.
- Literal viewer/editor/owner matrix, roles on another ledger, shared membership's
  own role, unknown verified subject without provisioning. Same token/client after
  viewer→editor, editor→viewer and revocation immediately observes the next lookup;
  take full before/after snapshots around the change and denied write. Existing
  in-flight authorization behavior remains documented, not strengthened silently.
- Malicious body/query authority fields are rejected; user/role/ledger headers
  cannot override the verified subject, creator or target membership. No JWT role
  claim or locally displayed permission is accepted as application authority.
  Every denied write preserves all audit rows as well as the full financial state.

## 19. Deterministic concurrent and read-snapshot proofs

Use events/barriers, actual PostgreSQL backend PIDs/pg_blocking_pids, independent
observers, bounded waits and finally release/join/rollback. Worker start or elapsed
sleep is not overlap proof. Hold gates only within configured timeouts; a timeout/
deadlock is not the expected successful serialization result.

1. **PATCH/PATCH:** hold the first real HTTP owner's parent lock before commit;
   observe the second blocked. Test same-field later value, disjoint merge and two
   full allocation sets. A waiting amount/direction change must validate against
   current state; no partial or mixed set can commit. Each actual serialized change
   contributes its own correctly attributed event; a waiting no-op contributes none.
2. **PATCH/void, both orders:** prove parent blocking. Edit-first produces edited
   then voided complete history; void-first produces fixed 409 for waiting PATCH.
   Concurrent voids make one actual transition, one void event and a stable repeated
   timestamp. The rejected waiting edit cannot leave an update event.
3. **Payment selection/deactivation, both orders:** gate selection after explicit
   SHARE acquisition **before assigning a non-null FK**, so the FK's KEY SHARE
   cannot masquerade as the selection lock. The real PEI-021 writer must wait;
   reverse order sees inactive and rolls back create/edit. History remains intact.
4. **Category selection/deactivation:** exercise at least one real aggregate HTTP
   composition of PEI-023's lock guarantee with existing Category API. Retain its
   full internal opposite-input-order regression; do not replace it with a fake
   reimplementation. Different Transactions/ledgers must progress independently.
5. **Detail snapshot:** pause after actual parent SELECT; commit a real PATCH that
   changes parent amount and allocation set, then release child SELECT. Response
   must contain complete old data; the next detail sees complete new data. Writer
   must not be blocked by a GET write lock. Detect every parent/child field, not
   only a coincidentally equal sum. This proves the chosen REPEATABLE READ strategy.
6. **List snapshot:** gate the real statement while a mutation is uncommitted and
   verify each returned scalar summary is a coherent committed version. Category
   EXISTS and outer parent operate within that statement; no N+1 child reads.
7. **Exact ownership:** simultaneous identical creates have distinct correlated
   parent/child/audit witnesses; corrupted/wrong/foreign/other-concurrent-success IDs
   cannot redirect cleanup. Rollback, partial allocation INSERT then failure,
   acknowledged commit with response loss, uncertain COMMIT and cleanup refusal
   all preserve unrelated exact keys.

## 20. Sensitivity and native failure privacy

Run disposable defects against the real production source/queries/owner, not just
PEI-014's test-local witness. Each selected regression passes first, fails for its
intended reason under the defect and passes after exact source/schema restoration.
No mutation flag, alternate weak path or retained monkeypatch in production.

| Disposable defect | Required detector |
|---|---|
| Remove list Transaction ledger predicate | Exact A/B list IDs/filter/page isolation. |
| Remove item parent predicate or mutation predicate | Foreign-versus-missing outcome and full-state preservation for detail/edit/void; later child/FK refusal is not equivalent proof. |
| Remove PaymentMethod ledger predicate | Foreign child private error, including inactive method; a later FK error must not count as success. |
| Remove/bypass primitive Category scoping in the actual invoked path | Public Category child denial and unchanged aggregate. |
| Weaken route/service role check | Real role-matrix request/service tests; disable redundant guards only when needed to demonstrate the claimed reachable defect. |
| Use READ COMMITTED for two detail reads | Gated parent/child snapshot test detects mixed versions. |
| Skip payment SHARE lock or active check | Real selection/deactivation observation and explicit inactive selection test. |
| Skip allocation replacement for a parent edit | Amount/omitted-set and real-owner rollback/aggregate validity tests. |
| Catch allocation error inside outer context and commit | Actual HTTP service full-state rollback regression detects persisted parent-only work. |
| Omit the required audit INSERT | Successful create, allocation-only edit and first-void exact event-count/content regressions fail despite otherwise valid financial success. |
| Write audit after commit/on a second transaction | Actual Connection/root identity plus gated visibility and failure tests detect missing/orphaned events or financial changes surviving audit failure. |
| Suppress audit INSERT failure inside the owner | Inject a usable-transaction audit error after parent/child DML; full-state rollback and no-success assertions detect unaudited financial commit. |
| Use creator/client context instead of current actor/ledger/target | Shared-ledger B-editing-A attribution and A/B exact event assertions fail without relying on an unrelated FK rejection. |
| Emit another event for no-op PATCH/repeated void | Stable no-op event-set assertions fail, including two concurrently serialized voids. |
| Copy request/financial fields into audit metadata | Complete audit row equality requires SQL NULL metadata and catches the copy without publishing its values. |
| Construct/emit success before commit | Commit gate and Response/ASGI observers detect premature success even if later send was blocked. |
| Permit voided edit or generic status restore | Void immutability/status-injection regression. |
| Trust client source/confidence/creator fields | Strict public DTO/manual provenance and identity assertions. |
| Weaken streaming cap or money string parser | Chunked/understated-size and numeric/excess-scale wire regression. |
| Treat pre-commit event/response ID as cleanup ownership | Rollback/wrong-response/uncertain-commit control refuses adoption. |
| Weaken private work/fixture/scanner boundary | Native artifact scanner detects actual disclosure, not merely a missing report. |

Cover request validation, auth denial, resource/child not-found, list/detail mismatch,
allocation failure, audit insertion/attribution/snapshot failure, commit failure,
cleanup reconciliation and cursor errors in native pytest child controls. Include
**fixture setup and teardown**, not only test bodies.
Inspect stdout/stderr/log captures, long/full tracebacks, --showlocals with untruncated
arguments, complete JUnit, passing test names and callspecs. Scan UUID canonical/hex,
monetary/scalar representations, descriptive/payment data, URLs/cursors and auth
sentinels without exposing the scan needles. Retain exact full-field snapshots;
redacted repr never means omitted fields. Protect both pytest logging buffers and
transitive fixture dictionaries. Cancellation/skip/exit propagate appropriately.

Import/setup errors, unrelated timeouts, skipped PostgreSQL or another guard's
different failure do not establish sensitivity. Capture/scan frames return fixed
classifications before assertions, so scanner failures cannot print secrets.
Owner-only temporary reports are removed in finally. Committed validation contains
only safe commands, counts, outcomes, restoration evidence and actual limitations.

## 21. Documentation and acceptance boundary

On later approval, document the Transaction API/OpenAPI, manual provenance adapter,
exact PATCH/null/legacy rules, strict money/currency/date parsing, cursor limitations,
lock order, read snapshot, void semantics and exact cleanup witness in a concise
Transaction API author guide. A narrow ADR records the filter staging, product
decisions and same-transaction durable audit mapping to SECURITY §20/V1 §6.26,
including minimal content, no-op semantics and the additive migration. It does not
amend/relax either authority or silently expand earlier audit producers. Preserve
the internal PEI-023 contract and prior validation evidence. No implementation plan
is part of this file.

Acceptance requires real authenticated own-ledger CRUD/void with eligible references,
exact Decimal balanced saves in one commit, coherent detail reads, private parent/
child denial, fresh roles, retained voided history, durable correctly attributed
audit rows in the same commit, actual rollback and post-commit publication, exact
cleanup and sensitive-failure controls. Run full backend regression,
Ruff/format and strict type checks; preserve PEI-011–023 behavior and only add the
five specified routes. No frontend, live-provider, reports or future API coverage
is implied by these backend proofs. No PEI-024 implementation tests have run for
this design.

## 22. Approval status and corrected audit decision

**Decisions 1–11 below are approved and remain unchanged.** They are retained as
the numbered approval record, not new approval requests. The five V1 routes,
LedgerAccess boundary, existing schema/FKs/Decimal invariants, PEI-023 primitive
and one resource commit remain authoritative. Item 12 replaces the withdrawn audit
deferral with the required durable design; only its correction is returned for
review. Planning and implementation have not begun.

1. **Public surface and roles (§§3, 9):** viewer list/detail, editor/owner
   create/edit/void; the exact compact Detail/Summary shapes, internal creator and
   allocation provenance/IDs, no-store, 201 create/200 edit/void, no replay-idempotent
   POST or new restore/delete/allocation endpoints.
2. **Complete save/PATCH policy (§§5–6):** required create allocations, no automatic
   remainder; actual amount/direction/currency changes require an explicit full set;
   otherwise omitted allocations are preserved and revalidated. Approve precise
   omission/null rules and exact no-op timestamps.
3. **Manual provenance (§6):** new/amount-changed rows derive user/None/true;
   identical category/amount retains stored provenance, including on explicit full
   resubmission. No public source/confidence/confirmation controls.
4. **Payment eligibility and locking (§7):** new/changed selection active, unchanged
   inactive retention permitted, null clears; Transaction → candidate PaymentMethod
   SHARE → existing UUID-ordered Category SHARE protocol, without changing the primitive.
5. **Wire limits (§§4–5):** strict decimal-string grammar, four-place output,
   exact date/offset formats, text normalization/limits, 64 KiB streaming cap and
   100 explicitly supplied allocations. Existing internal history is not truncated.
6. **Currency catalog (§5):** versioned offline current+historical ISO code set
   derived from SIX, XTS/XXX excluded, no date-range enforcement/FX/fallback/runtime
   network dependency; omitted legacy code can be retained.
7. **List/filter/pagination policy (§10):** the defined structural filters,
   explicit staging of the rest to their future tickets, default status=all,
   summary-only pages, 50/100 limit and dated UUID keyset cursor with unsigned
   context digest and the stated size/stability limitations.
8. **Read and state policy (§§9, 12):** REPEATABLE READ READ ONLY detail, single-
   statement READ COMMITTED summary list; honest legacy reads, no unrelated edit
   committing an invalid retained allocation set, explicit valid corrections and
   the specified fixed state-conflict versus validation mappings.
9. **Void policy (§11):** dedicated bodyless POST, 200 detail; repeated no-op,
   legacy-deficient facts may be voided without changing allocations; otherwise
   voided facts immutable and no restore.
10. **Errors and uncertainty (§§8, 13):** fixed public mapping, rollback before
    domain-error translation and no success before confirmed commit; unavailable
    does not imply no write and grants no mutation replay safety.
11. **Exact test ownership (§15):** operation-correlated generated INSERT keys plus
    actual acknowledged DBAPI commit and independent observation can establish
    cleanup rights even when the HTTP response is corrupt/lost; uncertain commit
    never does. Keep this resource-local and test-only.
12. **Corrected durable audit (§17):** satisfy SECURITY §20/V1 §6.26 using the exact
    nine-column audit_events table and one additive 0006 migration. Each actual
    create/edit/void inserts one minimal server-attributed event on the financial
    owner's Connection before its single commit; audit failure rolls everything
    back. No-op PATCH/repeated void creates no event. Metadata is SQL NULL; no
    payload copies, generalized event/outbox framework or audit HTTP surface.
    Durable audit is already required; review the concrete event/no-op, FK,
    migration and test details as the replacement for the former deferral. No
    SECURITY/V1 amendment is proposed. Before planning/execution preserve §1's
    exact f9ab566 baseline gate; e6f0fd9 remains unaccepted unless separately reviewed
    and explicitly adopted. No PEI-025+ work is authorized.
