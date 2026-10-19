# ADR-0009 — Transaction aggregate API and atomic durable audit

Status: Accepted design; implementation subject to independent review
Date: 2026-10-08

## Context

PEI-022 stores ledger-owned facts and PEI-023 supplies a caller-owned allocation
primitive. Neither alone establishes a safe public save/read boundary. PEI-024
implements five transaction operations and SECURITY §20 / V1 §6.26's durable audit
requirement together. Earlier deferred audit producers are not retrofitted here.

## Decision

Expose create/list/detail/edit/void only. Every request verifies its external JWT
and resolves current ledger membership. Read handlers explicitly require viewer;
mutations explicitly require editor and their service entries enforce the same
minimum. Ledger, creator and acting audit user come from LedgerAccess, never
client fields, headers, JWT metadata, cursors or a correlation identifier. Foreign
parents and selected foreign children receive the same private 404 as missing rows.

Create accepts the complete manual aggregate. PATCH distinguishes omission from
null; financial amount/direction/currency changes require an explicit complete
allocation set. All desired amounts balance exactly, including an empty set for
zero. No automatic remainder, fallback creation or itemization is introduced.
Unclassified remains a valid explicit selection. New/changed manual rows receive
user provenance, null confidence and confirmation. Exactly retained category/amount
pairs preserve server-held provenance and confirmation. An inactive category may
remain only if all primitive retention conditions remain unchanged.

Inputs preserve original-input fidelity: money is an ASCII decimal string, not a
JSON number; dates/UUIDs/aware instants and text have strict bounded contracts.
Canonical money has four fractional places; timestamps serialize as UTC with six
fractional places and Z. Currency inputs use the packaged current/historical ISO
designation catalog, excluding XTS/XXX. Representable stored legacy currency/text
can still be read; known incompatible stored states produce a fixed 409 rather
than being silently repaired, truncated or fabricated.

Each write owns one fresh PostgreSQL/psycopg Session root transaction, one resource
Connection and one acknowledged commit for Transaction + Allocations + AuditEvent.
Reject dirty/active/failed sessions and autocommit before resource SQL; do not
repair an invalid connection contract. Use READ COMMITTED / READ WRITE, UTC and
transaction-local lock/statement timeouts of 5s/10s. Lock the scoped Transaction
first, select an eligible PaymentMethod FOR SHARE before assigning its FK, then
reuse the unchanged PEI-023 primitive. Its individual Category FOR SHARE queries
complete in ascending UUID order. No ledger-wide lock or generic retry is added.

Every primitive, audit, materialization or commit failure escapes the owner before
HTTP mapping. Pure domain errors must roll back preceding valid SQL too. Build
the validated, frozen response model inside the owner; no successful Response or
Location is constructed until commit returns. HTTP serializes the detached model
without revalidation; no ORM objects or lazy loads escape. Lost acknowledgement is uncertain, not proof of
rollback and not authority to retry POST, adopt IDs or compensate by deleting rows.

An edit advances updated_at and appends exactly one event only when:

```python
parent_changed = bool(actual_normalized_parent_changes)
aggregate_changed = parent_changed or allocation_result.changed
```

PATCH presence alone is not change. Equal normalized values and reordered
equivalent allocations leave every row/timestamp/event unchanged. First void
changes status/time and appends one event; repeated void is a true no-op. Voiding
retains all financial fields and allocations. Editing/restoring voided facts is
not supported. Representable legacy deficient aggregates can still be voided.

Detail uses one REPEATABLE READ / READ ONLY snapshot for scoped parent and ordered
children, with no write locks. List uses one READ COMMITTED / READ ONLY summary
statement, independently ledger-scoped Category EXISTS and tuple keyset order
occurred_on DESC, id DESC. Filters are ANDed; no global cursor-anchor lookup occurs.
Current filters are dates, direction, kind, status, category and payment method;
limit is 1–100 (default 50), status defaults to all. The bounded versioned unsigned
cursor binds effective filters/ledger, not page size. It is navigation, not trust,
and does not promise a snapshot across pages. Eventual merchant/text/amount filters
remain PEI-083 work; evidence/reimbursement filters await their domains.

AuditEvent has exactly id, ledger_id, user_id, event_type, resource_type,
resource_id, request_id, metadata_json and created_at. Nullable ledger/user FKs
are immediate, nondeferrable NO ACTION; two nonunique lookup indexes support those
columns. The polymorphic resource ID is not a Transaction FK. No updated_at,
backfill, outbox, trigger, generic event bus or public audit API is introduced.
This producer supplies server UUIDs, acting user, authorized ledger, transaction
target and created/updated/voided event type. request_id is nonunique correlation
only: it confers no replay, idempotency, authorization or cleanup ownership rights.
metadata_json is actual SQL NULL, with explicit JSON/JSONB none_as_null semantics,
not JSON null or a copy of request/financial data. created_at uses aware SQL types
and PostgreSQL statement_timestamp().

Revision `20261007_0006` follows `20261006_0005`. Migration execution adds the
approved audit schema without intentionally rewriting predecessor tables/data.
Independent migration regression tests on disposable databases verify the accepted
seven-table predecessor inventory/data across upgrade, downgrade and re-upgrade;
the migration does not perform that runtime verification. Downgrade destroys audit
history and owned schema objects only, preserving all seven predecessor tables/data.
It is test/forward-correction tooling, not a recommended production rollback after
audit data exists.

Matched application responses are no-store with fixed payload-free errors:
malformed auth 400, invalid credential 401, insufficient role 403, private missing 404,
voided/incompatible state 409, streamed body too large 413, unsupported media 415,
invalid request/allocation/eligibility 422, narrowly recognized availability 503
(Retry-After: 1), unexpected defect 500. Mapping never logs exception objects, SQL,
financial values, tokens or response bodies. Cancellation/disconnect control flow
is not converted into 500. Raw transport parsing remains after authorization;
Content-Length is bounded before integer conversion and never replaces the
65,536-byte streaming count.

## Consequences

Supported owners establish balance, eligibility, scope, provenance and audit
atomicity. Privileged raw SQL can bypass application-level invariants; there is
no aggregate trigger, universal DLP or tamper-proof audit claim. Original Decimal
typed-write guarantees differ from raw PostgreSQL NUMERIC rounding; stored CHAR(3)
shape does not establish original-input fidelity.

PostgreSQL is authoritative for snapshots, locks, rollback, SQL NULL and aware
round trips. SQLite is portability/metadata smoke only. Test ownership requires
actual operation-specific generated INSERT keys, one root identity, acknowledged
driver return and independent observation. Provisional IDs, response IDs and audit
presence alone cannot authorize deletion. Same-parent batch reconciliation uses
only acknowledged scoped DELETE evidence to explain removed new children; it
never adopts retained/unowned rows. Complete eight-table equality and native
long/full traceback/JUnit controls protect private diagnostics.

## Alternatives considered

Reject independent parent/child commits, row-at-a-time allocation APIs, automatic
remainder filling, optimistic/retry/idempotency machinery, cursor-derived trust,
READ COMMITTED multi-query detail and KEY SHARE eligibility locks. Reject deferred
or post-commit audit, request-ID deduplication, payload metadata and database
updated_at triggers. Their presence would not excuse an invalid owner boundary.
Transaction/allocation UI and PEI-025+ remain outside this decision.
