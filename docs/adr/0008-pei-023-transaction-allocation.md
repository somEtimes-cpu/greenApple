# ADR-0008 — Canonical allocation sets and caller-owned transactions

Status: Accepted design; implementation subject to independent review
Date: 2026-10-06

## Context

PEI-023 establishes an internal composable allocation primitive, not transaction
CRUD or an HTTP API. The approved design tightens V1 §6.15's non-negative row
amount and resolves DESIGN §13.2's conceptual source spelling. Existing positive
Transaction facts must survive the additive migration without fabricated history.

## Decision

Use exactly ten child columns: id, ledger_id, transaction_id, category_id, amount,
source, confidence, user_confirmed, created_at and updated_at. Direct ledger
ownership and immediate nondeferrable MATCH SIMPLE composite Transaction/Category
FKs enforce same-ledger references; NO ACTION prevents erasure or retargeting of
referenced history. One unique ledger/transaction/category row is canonical.

Allocation amounts are finite positive NUMERIC(19,4), bounded by the predecessor
money precision. Transaction zero remains valid and requires an empty allocation
set. The unchanged TransactionAmount binder guards supported typed Decimal writes;
raw PostgreSQL NUMERIC can still round before CHECK. Confidence is optional finite
Decimal in [0,1], exactly representable at four places in supported inputs; raw
NUMERIC(5,4) has its own narrower stored-value boundary. Floats, strings and lossy
fractional scale are not supported input coercions.

Source is explicitly user/model/learned_rule/item_rollup/default_unclassified,
without inference or a database default. Confirmation is also explicit caller
input. The source label is provenance, never authorization. A selected Unclassified
must satisfy the existing SYSTEM_FALLBACK identity properties. Do not create or
repair a missing/malformed fallback, merge duplicate inputs, fill a remainder,
rescale amounts or silently drop unmatched money.

`replace_allocations_in_transaction` requires editor-minimum LedgerAccess and a
caller-supplied active root PostgreSQL/psycopg Connection: READ COMMITTED, READ
WRITE, UTC, lock_timeout=5s, statement_timeout=10s, no savepoint/autocommit. Real
driver transaction state is checked before executing SQL. Logical begin alone is
insufficient; an invalid connection is rejected, never reconfigured into compliance.

Lock the scoped Transaction FOR UPDATE before reading authoritative parent values
or changing its allocation set. Complete individual scoped Category FOR SHARE
queries in ascending UUID integer order, independent of caller permutation. SHARE
permits overlapping selections but excludes Category mutation while validating.
New/changed allocations require active direction-compatible categories. Inactive
retention is permitted only when amount/source/confidence/confirmation are all
exactly unchanged; scope and fallback checks still apply. No global/ledger lock,
unordered IN-lock assumption or retry loop is introduced.

Validate the exact entire requested total using a fresh Decimal context. Apply a
whole-set scoped diff, preserve retained UUID/created_at, leave unchanged rows
untouched, and timestamp changes with statement_timestamp(). Reload and compare
all child fields and independently verify the stored total. Return immutable,
detached, UUID-ordered **provisional** results only.

The caller owns transaction settings, lifecycle, rollback, commit and publication.
Every failure, including a pure validation error that does not abort PostgreSQL,
must escape the outer transaction. Catch errors only after that transaction has
ended. Do not edit parent amount/direction afterward without another replacement.
No IDs, cleanup ownership or successful public response follow from provisional
return; require acknowledged outer commit. Lost acknowledgement is an uncertain
outcome, not proof of no writes or authorization for compensating deletion.

The primitive is kind/status-neutral for legal predecessor combinations. Voiding
retains allocations; a user-facing voided-edit policy belongs to PEI-024. Revision
20261006_0005 follows 0004 without backfill. Its populated downgrade destroys
allocations and owned objects only; exact predecessor rows/schema survive. Treat
downgrade as test/forward-correction tooling, not ordinary production rollback.

## Consequences

Database constraints enforce row shape and references, not aggregate balancing,
active selection, provenance truth or membership authorization. Supported writes
establish those service guarantees under the documented caller contract. Arbitrary
raw SQL, swallowed domain errors or later parent edits can bypass them: there is
no aggregate trigger, rollback-only framework or universal DLP claim.

PostgreSQL is authoritative for round trips, locks, rollback, FK races and exact
schema/data preservation. SQLite is portable migration/metadata smoke only.
PEI-024 must prove its concrete HTTP owner, raw-input validation, scoped aggregate
reads, fresh authorization and A/B isolation before exposing transaction operations.
No transaction/allocation route, UI, standalone committing service or reader is
part of PEI-023.

The connection and lock assumptions follow SQLAlchemy's
[DBAPI autocommit contract](https://docs.sqlalchemy.org/en/20/core/connections.html#understanding-the-dbapi-level-autocommit-isolation-level)
and PostgreSQL's [row lock modes](https://www.postgresql.org/docs/17/explicit-locking.html).

## Alternatives considered

Reject row-by-row CRUD, single-category Transaction fields, implicit balancing and
cascading history deletion. Reject KEY SHARE for selection: it does not exclude
non-key Category updates. Reject an internally committing wrapper or generic unit
of work: a future Transaction operation must compose parent and set atomically.
Reject aggregate triggers and hidden rollback-only machinery for this ticket;
their complexity would not excuse an invalid caller transaction boundary.
