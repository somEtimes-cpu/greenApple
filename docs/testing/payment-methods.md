# PEI-021 payment-method boundary

Baseline: accepted PEI-020 `c7b52052ad031c444c9d4e8f14639c23f02511a6`.
See the [approved design](../superpowers/specs/2026-10-05-pei-021-payment-method-schema-api-design.md),
[plan](../superpowers/plans/2026-10-05-pei-021-payment-method-schema-api.md),
[ADR-0006](../adr/0006-pei-021-ledger-payment-methods.md), and
[sanitized validation](../validation/pei-021.md).

## Contract

Only ledger-scoped Cash/card metadata is supported. Zero methods is valid. Cash
is an optional singleton including inactive rows, explicitly created through POST.
There is no required/default/system Cash, reserved nickname, seeding, backfill,
read-time initialization or `/me` repair. A card nicknamed Cash is ordinary card
metadata. Duplicate cards with identical metadata are separate UUID resources.

Collection: `/api/v1/ledgers/{ledger_id}/payment-methods`. Item adds
`/{payment_method_id}`. GET requires viewer; POST/PATCH/DELETE require editor or
owner. Every handler uses an explicit role dependency, fresh real JWT/membership,
and a separate service transaction with ledger-scoped SQL. Unsupported authority
fields/headers cannot choose a user, ledger, role or resource ownership.

POST Cash accepts type/nickname only. POST card accepts type, required last_four,
and optional nullable network/nickname/institution. Type and last_four are immutable;
replacement/correction means creating another card and deactivating the old one.
PATCH permits explicitly supplied nickname/network/institution/active. Descriptor
null clears; omission preserves. active is strict/non-null. Cash rejects supplied
network/institution even null, only after scoped target resolution.

Descriptors are trimmed, nullable, nonblank strict strings bounded to 32/100/120
Unicode code points respectively. Retained control/surrogate characters fail.
Card last_four must full-match exactly four ASCII digits: no trim, coercion,
cast-to-fit or suffix extraction. Count Unicode decimal digits across the merged
descriptors under the row lock; twelve or more fail, excluding structured last_four.
No Luhn exception, Unicode normalization or silent field dropping.

The supported contracts exclude PAN/CVV/secret-style and arbitrary metadata keys,
and reject the specified PAN-like inputs. This is finite defense, not universal
DLP/PCI certification: arbitrary text can encode secrets. Direct SQL structural
constraints do not implement the application descriptor-digit classifier.

Responses expose id/type/network/nickname/last_four/institution/active and aware
UTC created_at/updated_at only. Nullable values appear explicitly; no ledger/user
authority fields or ORM objects. All matched successes/errors, including 204,
are no-store. GET defaults to active; status=active/inactive/all is the sole query
key. Order: active first, Cash first, database lower(coalesce(nickname,network,type)),
last_four NULLS LAST, UUID. No pagination, search, default selection or detail route.

DELETE soft-deactivates; PATCH active=true reactivates the same row. No-op changes
and repeated DELETE preserve updated_at. No hard-delete API or mutation replay.

## Failures and commit boundary

Authorization precedes raw item/query/body validation. Invalid/foreign/missing
child IDs are the same private 404. Known insufficient membership is 403. Cash
singleton conflict is 409, byte overflow 413, unsupported media/encoding 415,
invalid JSON/fields/merged metadata 422. Fixed envelopes contain no rejected input,
IDs or SQL details. Only existing auth errors carry Bearer challenges. Resource
availability failures are narrowly classified 503 with Retry-After 1; unexpected
defects remain sanitized 500.

POST/PATCH check each received chunk before appending, with a 4096-byte limit.
Declared length is only an early hint. Duplicate JSON/query keys, non-JSON numeric
constants and invalid UTF-8/deep JSON fail safely; no decompression. DELETE rejects
its first nonempty chunk. Cancellation/disconnect signals are not converted to500.

Services reject caller-owned transactions/dirty Sessions. Resource transactions
use READ COMMITTED, read-only GET/read-write mutations, UTC and local 5s lock/10s
statement bounds. PATCH/DELETE lock only the scoped row; both SELECT and UPDATE
contain id and ledger_id. Validated, frozen response models are built inside the transaction;
no result or success Response/ASGI start escapes before confirmed commit. Failed
confirmation may mean a whole write committed: return safe failure, never replay
or compensate by deleting a candidate.

## Migration and acceptance authoring

Revision `20261005_0003` adds only payment_methods, its FK/checks/lookup index and
partial Cash unique index. Upgrade preserves predecessor data and creates no Cash.
Downgrade to `20260930_0002` removes only the table and its owned objects; exact
relation/index/constraint/column inventory and predecessor rows are compared.
Downgrade destroys payment metadata and is test/forward-correction tooling, not
recommended production rollback once payment data exists.

Follow [tenant isolation guidance](tenant-isolation.md). Use real JWTs/mock JWKS,
committed A/B graphs and guarded fresh owned PostgreSQL, not auth/access overrides.
This resource's matrix covers both wrong ledgers and foreign child IDs under an
authorized ledger, active/inactive card/Cash, all filters/roles and next-request
revocation. Real `/me` and twenty first logins prove no payment initialization.
PostgreSQL blocking observers, bounded gates and real timeout SQLSTATEs prove
index/row-lock races; SQLite proves portability/metadata only.

Setup/cleanup is resource-local. Direct inserts register UUIDs after confirmed
commit. HTTP creation requires an operation-correlated generated UUID witnessed
in the actual INSERT, matching completed201 receipt, and independently committed
same-ledger row. The witness stores only its UUID/counters with redacted repr;
raw SQL/parameters/descriptors/last_four/other authority IDs are inspected only
transiently, never retained. Client-local markers are not sent as headers. Join
requests, remove listeners/spies/hooks in finally, and clean only proven keys
before predecessor scenario cleanup. Labels/digits never establish ownership;
wrong receipts, definitive rejection or uncertainty cannot adopt another row.

Snapshots retain complete rows with exact equality and redacted repr. A dedicated
test-only signal and outer boundary let HTTP work/cleanup frames unwind before
fresh fixed failure; hiding frames alone is insufficient under full traceback.
Controls inspect stdout/stderr, rendered long/full tracebacks and JUnit, including
actual callers, witness/receipt, logs and uncertain commits. UUID canonical/hex
and longer sentinels are exact scans; four-digit metadata is scanned as a scalar,
not an incidental fragment of a framework hex address/date. Both pytest log
buffers are cleared on disclosure. Capture/scanners return only fixed diagnostics
before parent assertions. Reports/sentinel files are owner-only and removed.

Disposable actual-path mutations must fail for their intended contract and restore
source digests/schema inventory in finally. List-mutation reports are independently
scanned for foreign UUIDs; caller-boundary removal must reveal the privacy defect.
This is no isolation proof for later resources and adds no payment UI or PEI-022+.
