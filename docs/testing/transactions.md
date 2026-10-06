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
Merchant/proposal FKs are staged, not abandoned. Allocations belong to PEI-023.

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
