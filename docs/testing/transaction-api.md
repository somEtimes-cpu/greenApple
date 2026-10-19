# PEI-024 transaction aggregate boundary

Read [ADR-0009](../adr/0009-pei-024-transaction-api-audit.md), the
[approved design](../superpowers/specs/2026-10-07-pei-024-transaction-crud-api-design.md)
and the [PEI-023 primitive contract](transactions.md#pei-023-allocation-owner-contract).
This guide supplements the schema/primitive guide; it does not weaken it.

## Public surface

The ledger-prefixed transaction collection supports GET/POST; its item supports
GET/PATCH and POST to the item's /void suffix. There is no allocation-row, audit,
restore or hard-delete endpoint. Viewer can read; editor/owner can mutate. Handlers
must use explicit require_ledger_role dependencies and services must independently
enforce their minimum role. The internal viewer resolver is not an authorization API.
Real JWT verification and fresh membership precede path/query/body validation.

POST requires direction, transaction_kind, amount, currency, occurred_on and the
complete allocations array. Optional occurred_at/merchant_display_name/source_name/
payment_method_id/notes may be null. PATCH is nonempty and preserves omitted values;
only those five nullable fields accept null. Actual amount/direction/currency
changes require a complete caller-balanced replacement set. At most 100 explicit
wire allocations are accepted; omitted larger legacy sets are revalidated in full.

Use strings for exact nonnegative money (up to 15 integer and 4 fractional digits),
with positive child amounts and no signs, exponent, whitespace or coercion from
numbers. Use strict ISO dates, hyphenated UUIDs and timezone-aware RFC3339 instants.
Labels reject controls before trimming; notes normalize line endings and apply
character and UTF-8 byte limits. New currency inputs use the pinned offline
current/historical code catalog; read DTOs do not falsely invalidate representable
legacy currency/text. Public summaries omit notes/allocations; detail adds those
two fields. Neither publishes ledger/creator/child IDs or internal provenance.

No derived financial arithmetic is delegated to clients or models. The caller
supplies the entire exact set; the backend validates it. Zero requires an empty set.
Unclassified is explicit, never synthesized. New/changed manual rows are user /
null confidence / confirmed. Equal retained category/amount pairs keep all existing
server provenance. Inactive retention still obeys PEI-023's exact-content rules.

JSON is strict UTF-8 object input with no numeric tokens or duplicate nested keys.
POST/PATCH require application/json, optional UTF-8 charset and identity encoding.
Bound Content-Length text before int; its value only permits early rejection.
Always enforce 65,536 actual streamed bytes, stop at overflow and do not drain the
remainder. Raw query bytes are bounded; unknown/duplicate keys are errors. Void
accepts no nonempty body. GET ignores its body. Cancellation must propagate.

## One owner, one commit

Call create_transaction/update_transaction/void_transaction with a fresh clean
Session and real LedgerAccess; do not externally start their transaction. Each
entry owns the root and validates its connection contract before resource SQL.
The owner establishes PostgreSQL READ COMMITTED / READ WRITE, UTC, lock_timeout=5s
and statement_timeout=10s. Parent lock precedes PaymentMethod SHARE/FK assignment
and the unchanged primitive's individually ordered Category SHARE locks.

The structural boundary is:

```python
try:
    with resource_transaction() as connection:
        # Scoped parent work, full-set primitive and required audit use THIS
        # Connection/root. Build the validated, frozen response model; do not publish yet.
        provisional_body = save_complete_aggregate(connection)
except KnownResourceError:
    # Owner/rollback has completed. Map the established fixed error here.
    raise
else:
    # Only an acknowledged outer commit permits Response/Location publication.
    return publish_response(provisional_body)
```

This is structural pseudocode, not a second service/transaction abstraction.
Do not suppress a primitive or audit error inside the owner: a domain/runtime error
can leave PostgreSQL usable while preceding parent changes remain commit-able.
No success Response/Location is constructed before acknowledged commit. Do not
retry or compensate for ambiguous outcomes. A transport/Response failure after
commit is not permission to erase committed financial history.

Use the actual predicate, not field presence:

```python
parent_changed = bool(actual_normalized_parent_changes)
if parent_changed or allocation_result.changed:
    advance_parent_updated_at()
    append_one_transaction_updated_event()
```

Exactly equal PATCHes leave parent/children/timestamps/events unchanged. Allocation-
only changes still require parent timestamp/audit. First void changes only status/
timestamp plus one event; repeated void is stable and all financial data survives.
Voided edit/restore is rejected, including otherwise equal PATCHes.

Audit uses the same resource Connection/root: server-generated UUID, authorized
ledger, acting member (not creator), target, fixed event type and server correlation.
metadata_json must satisfy PostgreSQL IS NULL, not merely deserialize to None.
request_id is nonunique correlation only; never use it for replay, authorization,
idempotency, witness grouping or cleanup ownership. Earlier producers remain
deferred. A populated 0006 downgrade destroys audit records; do not recommend it
as a routine production rollback.

## Reads and failures

Detail's parent and ordered children share one REPEATABLE READ / READ ONLY
snapshot; no unnecessary parent write lock. List is one scoped summary statement,
including independently ledger-scoped category EXISTS. Current ANDed filters:
date_from/date_to/direction/kind/status/category_id/payment_method_id. Status
defaults to all; limit defaults to 50 and ranges 1–100. Ordering is occurred_on DESC,
id DESC, fetching limit+1. The bounded versioned unsigned cursor binds effective
ledger/filters, not limit. It cannot grant access or establish a cross-page
snapshot. Inactive same-ledger Category and PaymentMethod IDs may filter existing
historical references; filtering does not reactivate them. Missing and foreign
filter IDs return the same empty result without disclosing existence. New selection
eligibility is separate from historical filtering. No global anchor lookup reveals
existence. Remaining V1 filters are staged, not deleted from the eventual contract.

All matched application responses are no-store. Authentication 400/401, role 403,
private missing 404, void/state 409, body 413, media 415, validation/eligibility 422,
availability 503 and unexpected 500 use fixed envelopes and empty details. Only
established database availability classes map to 503/Retry-After: 1, including narrow
pool/connection acquisition failures. Arbitrary integrity/programming errors are
not availability. Log neither exceptions nor private arguments, SQL/parameters,
money, notes, metadata, JWTs, request bodies, cursors or resource URLs.

## Real-resource proof and private diagnostics

Follow [PEI-014 tenant author obligations](tenant-isolation.md) for each concrete
resource. Tests use real locally signed JWTs, mocked JWKS and PostgreSQL, not auth
dependency overrides or injected LedgerAccess on acceptance paths. Same-token
shared-role changes/revocation affect the next request. Actual blocking PIDs and
bounded gates prove parent/eligibility locks before FK effects can mask them;
all-field snapshots expose mixed versions even when totals match.

transaction_api_support retains every field of all eight tables in one observer
snapshot. At 0005 use the accepted seven-table helper instead; audit does not exist
yet. Redacted repr must not replace/drop equality data. Creation witnesses retain
only generated entity keys, necessary scope/root identities and fixed outcomes,
not SQL, execution parameters, descriptors, money or response bodies. Actual
driver acknowledgement plus independent observation precedes exact ownership.
Response IDs, pre-commit events, later audit presence and uncertain commits grant
none. Batch reconciliation can explain missing new children only with actual
acknowledged scoped DELETE evidence; removed keys never grant deletion rights.
Unowned references fail closed without broad cleanup. Concurrent witnesses share
refcounted dispatchers but never engine-wide attribution. Remove spies/listeners
in finally after dispatch has unwound.

Protect complete setup/body/teardown boundaries and visible caller/transitive
fixture state, not just assertion messages. Sensitive work and exception chains
must unwind before fixed failures; visible kwargs/locals/containers need payload-
free representations. Preserve cancellation/skip/exit and clear both pytest log
buffers on private failure. Native long/full --showlocals controls scan stdout,
stderr, full traces, logs, passing case names and complete JUnit. Sensitive values
are constructed inside protected work, not parametrized callspecs. Private
temporary directories/files are owner-only and always deleted. The scanner's
own failures must not print its needles. Every sensitivity control requires an
original pass, the intended detector, byte-identical source/catalog restoration
and a restored pass; missing reports/imports/timeouts/fixture failures do not count.

See [sanitized validation](../validation/pei-024.md). PostgreSQL is authoritative;
SQLite only verifies portability/metadata. These tests do not establish universal
DLP, tamper-proof audit, arbitrary-SQL balancing or isolation for future APIs.
They do not repair excluded predecessor fixture findings or establish live
Supabase/browser/manual-entry UI behavior. PEI-025+ is not implemented.
