# PEI-022 transaction persistence boundary

Baseline: accepted PEI-021 `2fd1d522afdfedd1ef7e2334b11473c9e1c080f8`.
The unaccepted `8cf1740` correction is excluded. Read the [approved design](../superpowers/specs/2026-10-06-pei-022-transaction-schema-design.md),
[plan](../superpowers/plans/2026-10-06-pei-022-transaction-schema.md) and
[ADR-0007](../adr/0007-pei-022-transaction-schema.md).

## Guarantees and boundaries

Exactly sixteen columns, direct ledger ownership, creator provenance, constrained
lowercase enums and the approved direction/kind matrix apply to both statuses.
Zero is valid; amount is finite non-negative NUMERIC(19,4). Use Decimal with the
TransactionAmount typed ORM/Core column to reject coercion and nonzero excess
fractional scale before driver INSERT, independent of ambient precision/traps.
Raw SQL bypasses that guard: NUMERIC may round, including a tiny negative to zero.

CHAR(3) plus CHECK proves stored ASCII uppercase shape, not exact original input
or ISO catalog membership. Excess trailing spaces and explicit truncating casts
can produce valid stored values. PEI-024 must separately validate wire input,
catalog membership, bounded notes, Unicode/control handling, active payment
selection and real membership authorization. Do not add those services here.

Business DATE is authoritative; optional aware instant and row timestamps are
distinct. No inferred time, date/UTC equality CHECK, automatic updated_at trigger,
void transition enforcement, reporting or transfer pairing is established.
Merchant/proposal FKs are staged, not abandoned. The PEI-023 boundary follows below.

The payment FK checks the immediate same-ledger pair, not a global UUID alone.
Inactive historical references are valid. Referenced parent delete/rekey/ledger
move and creator deletion are restricted; creator membership removal is valid.
Existing authenticated payment API deactivation/reactivation does not change
the complete transaction fact. This is not authorization/isolation proof for
future transaction APIs or universal DLP.

## Test authoring

Use [tenant guidance](tenant-isolation.md) and committed independent A/B graphs.
Nest transactions inside payment ownership inside TenantScenario. The local
Transactions factory validates owned ledger/creator keys and registers only its
generated UUID after confirmed commit. Cleanup deletes exact registered IDs;
rolled-back/failed commits claim no keys, and unexpected references fail closed.
Do not adopt rows by amount, name, reachability or globally truncate a test DB.

Use rollback-only/savepoint raw SQL for database CHECK/FK/typmod evidence; typed
bind rejection is a separate test. Classify actual errors privately using fixed
SQLSTATE/constraint names, never returning raw exception objects. INSERT listeners
retain only a counter and are removed in finally. Snapshot wrappers retain every
selected column and exact row order/equality; redacted repr never omits data.

All financial work and cleanup must finish/unwind before the outer fixed failure.
Unexpected Exceptions remain test failures; BaseException cancellation propagates.
Pytest's own assertion-failure signal is handled explicitly (it inherits from
BaseException), without catching cancellation, skip or exit signals broadly.
Only harmless case labels or redacted fixtures belong in parametrization and
boundary arguments. The transaction-only pytest plugin gives the *transitive*
fixture dictionary a payload-free repr for marked tests, preserving every value
and lookup. This protects full-trace pytest internals without overriding auth,
changing base fixtures, hiding comparisons or redacting stored rows. The outer
failure boundary also clears both pytest log buffers. Hiding frames alone is not
a substitute for safe visible caller values/source.

Native controls invoke the actual unit/ORM-Core/driver/migration/payment HTTP
callers with locally signed JWTs and mocked JWKS. They inspect stdout, stderr,
complete long/full --showlocals traces, logs, passing testcase names and JUnit.
UUID canonical/hex, money representations, descriptive metadata and relevant
auth/URL sentinels are checked. Short monetary constants are matched as Decimal
representations; four-digit metadata uses scalar boundaries, not arbitrary hex
substrings. Capture frames return only fixed classifications. Temporary report/
sentinel files are owner-only and deleted in finally; no child cache/bytecode.

Sensitivity mutates the actual disposable PostgreSQL constraints or mapped binding
function in isolated child processes, then undoes patches and restores exact
schema inventory. Source digests remain unchanged; each original selected target
must pass afterward. Composite-FK removal is detected independently for INSERT,
payment-ID UPDATE and ledger-ID UPDATE. Native boundary removal must disclose an
actual private UUID to count, not just fail for a missing report/fixture/runner.

Two independent connections plus a third PostgreSQL blocking-PID observer prove
child-first and parent-first delete/rekey races before the holder commit. Bounds
and finally joins/rollback/exact key restoration apply; sleep is not overlap proof.
Populated migration tests compare complete predecessor rows and exact relations,
indexes, constraints, column types/nullability/defaults across upgrade, downgrade
and re-upgrade. Downgrade destroys transaction rows; never recommend it as normal
production rollback once financial records exist.

## Validation

Supply PEI_TEST_DATABASE_URL privately to a fresh guarded disposable local test
database for **each** independent invocation. Missing PostgreSQL/CREATEDB blocks
acceptance; SQLite is not a substitute. No live Supabase/browser run is claimed.

```sh
uv lock --check
make lint-backend
make typecheck-backend
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests -q
```

Focused portable smoke: test_transaction_models.py and test_migrations.py.
Focused privacy/sensitivity: test_transaction_privacy.py and
test_transaction_sensitivity.py. See [sanitized evidence](../validation/pei-022.md)
for actual results, limitations and validated implementation commit.

## PEI-023 allocation owner contract

Read [ADR-0008](../adr/0008-pei-023-transaction-allocation.md) and the
[approved plan](../superpowers/plans/2026-10-06-pei-023-transaction-allocation.md).
The single internal entry is `replace_allocations_in_transaction`, accepting a
fresh real editor-minimum LedgerAccess, one already-active PostgreSQL/psycopg
Connection, a UUID Transaction key and the complete tuple of AllocationInput.
There is no standalone committing wrapper or public allocation reader.

The owner sets READ COMMITTED / READ WRITE, UTC, local lock_timeout=5s and local
statement_timeout=10s before resource SQL. SQLAlchemy logical begin without a real
driver transaction, autocommit and active savepoints are rejected, not repaired.
Lock the scoped parent before editing amount/direction. The primitive locks that
parent before each Category FOR SHARE in ascending UUID order, one query at a time.
Do not replace this with an unordered IN query or a weaker KEY SHARE lock.

Caller inputs must balance exactly. Zero means an empty set; positive rows never
encode a zero placeholder. Explicitly supply Unclassified when appropriate; no
automatic remainder, fallback creation or repair occurs. New/changed selections
must be active and scope-compatible. An inactive selection survives only if its
amount, source, confidence and confirmation are exactly unchanged; direction and
fallback checks remain mandatory. Parent voiding preserves children; future UI
policy is not inferred from the primitive's status-neutral behavior.

One correct illustrative owner boundary (not an additional production service):

```python
try:
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE"
        )
        connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        connection.exec_driver_sql("SET LOCAL lock_timeout='5s'")
        connection.exec_driver_sql("SET LOCAL statement_timeout='10s'")
        # Lock/edit the scoped parent here if needed, before Category locks.
        provisional = replace_allocations_in_transaction(
            access=fresh_access, connection=connection,
            transaction_id=target_id, allocations=complete_desired_set,
        )
        # Any materialization failure must also escape this block.
except Exception:
    # The owner has ended. Map only established error classes; never log
    # exception objects, parameters, financial locals or credentials.
    raise
else:
    # Only acknowledged commit permits publication/registration of NEW IDs.
    publish_committed_result(provisional)
```

Do not catch/suppress validation inside the `with` block: domain failures do not
necessarily abort PostgreSQL, so preceding valid edits could commit. Do not edit
amount/direction after validation without another replacement. Provisional rows
and IDs never confer committed cleanup ownership. If commit acknowledgement is
lost, preserve the uncertainty and fail closed; do not adopt/delete by reachability.

Allocation-local snapshots retain every field of all seven tables in one
REPEATABLE READ snapshot. Protected work/cleanup frames finish before fixed pytest
failures; visible arguments/locals/callspecs have redacted representations or safe
case labels. Native controls inspect passing names, stdout/stderr, both log buffers,
long/full --showlocals traces and complete JUnit in owner-only temporary storage.
Disposable sensitivity requires original green → intended defect detection →
exact source/catalog restoration → restored green. Its exclusive child-database
cleanup after an intentionally premature-commit mutation is not an example of
ordinary provisional-ID adoption.

PEI-024 must establish real HTTP raw-input validation, fresh membership checks,
scoped aggregate reads in one consistent snapshot, parent/set atomic rollback and
post-commit publication, API-specific A/B proofs, stale authorization behavior and
the voided-edit decision. Those obligations remain unimplemented. These internal
proofs do not establish isolation for future APIs or live Supabase/browser behavior.
See [sanitized PEI-023 evidence](../validation/pei-023.md) for executed validation.

PEI-024 now supplies those concrete aggregate API obligations; read its
[owner/audit author guide](transaction-api.md) and
[ADR-0009](../adr/0009-pei-024-transaction-api-audit.md). The preceding PEI-023
description records that ticket's boundary, not a claim that internal primitive
tests alone prove HTTP isolation. PEI-025+ remains deferred.
