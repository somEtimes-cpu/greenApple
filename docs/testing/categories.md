# Category API boundary (PEI-020)

These four production operations are backend-only. There is no category UI,
detail route, hard delete, bulk operation, version/ETag, direction filter or
automatic mutation retry.

| Route | Minimum role | Result |
|---|---|---|
| GET `/api/v1/ledgers/{ledger_id}/categories` | viewer | 200, `{categories: [...]}` |
| POST collection | editor | 201, created category |
| PATCH collection `/{category_id}` | editor | 200, updated category |
| DELETE collection `/{category_id}` | editor | 204, deactivation only |

Owners include editor permissions. Every request verifies the real external JWT
and resolves current stored membership using `require_ledger_role(...)`. A role
or ownership in another ledger grants no access. `/me` is not an authorization
cache. Service entries repeat their minimum-role check.

POST requires a name and `direction_scope` (`outflow`, `inflow`, `both`); optional
strict int32 `sort_order` defaults to zero. Creation is active and non-system.
PATCH permits only non-null name, strict int32 sort_order and strict boolean
is_active; at least one field is required. Omitted fields are unchanged; direction
is creation-only. Unknown/identity/system/timestamp fields are forbidden.
Names are trimmed, then limited to 1–100 Unicode code points, with remaining
controls/NUL/surrogates rejected. Case, accents and internal whitespace survive;
there is no Unicode normalization or Python casefold namespace.

GET accepts only one optional `status=active|inactive|all`, default active.
Order is PostgreSQL `is_active DESC, sort_order ASC, lower(name) ASC, id ASC`.
The ledger/lower-name unique index covers inactive rows and all directions.
Only the exact index's SQLSTATE 23505 maps to name conflict. The manifest-derived
fallback name is reserved even if its row is missing. Every system-row mutation,
including no-op ordering changes and repeated deactivation, conflicts.

POST/PATCH use JSON with an optional charset and no unsupported content encoding.
After authorization, `Request.stream()` checks actual bytes before each append:
4,096 bytes are permitted; 4,097 yields fixed 413 without consuming the remaining
stream or opening a resource Session. Content-Length is only an early hint.
Transport allocation of an oversized chunk is outside the application buffer
guarantee. DELETE stops at the first nonempty chunk and yields fixed 422.
Raw category IDs and duplicate-preserving query entries are validated only after
authorization. UUIDs require the 36-character hyphenated hexadecimal form.
Item OpenAPI operations declare both required path parameters explicitly;
documentation metadata does not enable pre-authorization category parsing.

Public categories contain only id/name/direction_scope/is_active/is_system/
sort_order/created_at/updated_at; timestamps are aware UTC. Responses are
no-store. Errors use fixed messages and empty details, never input, SQL or driver
exceptions. Missing/foreign child IDs have identical private 404s. Availability
errors use Retry-After 1; existing auth challenges are preserved. Cancellation
and disconnect propagate rather than becoming category 500s.

Services require an inactive, clean Session (and inactive bound Connection),
own one READ COMMITTED transaction, and establish read-only/read-write, UTC,
5-second lock and 10-second statement settings through the driver before queries.
No caller work is autoflushed, committed or rolled back. All SQL is ledger-scoped;
target reads lock only that row and updates include both category and ledger IDs.
Only supplied changed fields advance updated_at using statement_timestamp();
no-op PATCH/repeated DELETE preserve timestamps. Validated, frozen response models are prepared
inside the transaction but returned only after confirmed commit. HTTP response
construction and emission both follow worker completion. Uncertain commit returns
failure without replay or compensating deletion; observers may find the entire
mutation committed.

Repeat `/me` preserves ordinary customization in accepted existing owner graphs,
checks only a usable system fallback, and never repairs an established fallback.
New Personal/owner creation still seeds exactly 21. Structural checks, topology
branches, ownership and non-owner skipping remain unchanged. See
[ADR 0005](../adr/0005-pei-020-customizable-defaults.md).

## Acceptance tests and ownership

Use the existing [tenant isolation harness](tenant-isolation.md), locally signed
JWTs and mocked JWKS, with no dependency overrides or injected access contexts.
The category matrix separately proves wrong-ledger paths and foreign child IDs
inside an authorized path, exact active/inactive/all IDs/order, roles and next-
request membership changes. Independent connections observe denied mutations.
Real `/me` is explicitly invoked only in compatibility tests.

Creation tracking stays local to these tests. Preserve the submitted name in the
request, but reserve/check its API-normalized `str.strip()` value in this
scenario's owned ledger. Absence is only a namespace check, not ownership.
A temporary HTTPX response hook captures the completed request's status and 201
UUID, correlated by an opaque client-local request extension that is never sent
as an HTTP header or consumed by production. Verify that exact UUID against the
owned ledger and normalized name before yielding; the returned response must
match it. Remove the hook in finally. Normal use is one synchronous operation per
client; no asynchronous in-flight work is treated as completion evidence.

Definitive creation rejection grants no cleanup authority, even if another
operation wins the name after reservation. A lost/corrupted outer response may
be reconciled only with its already captured 201 receipt and exact ID. A missing,
invalid or ambiguous receipt cannot authorize name-based deletion; if a candidate
row exists, fail cleanup with a fixed message and leave it intact. No conflict or
foreign row is adopted. Malformed response failures suppress payload-bearing
exception chaining, while known owned creations still receive exact-ID cleanup.
Release gates, join workers and remove listeners before reconciling.

Privacy assertions fail with fixed messages rather than pytest-rewritten payload
comparisons. On a detected log disclosure, the test-only helper clears both
pytest fixture and failure-report log buffers before raising. Disposable controls
exercise response, actual captured-log and commit-error output, inspect stdout,
stderr and JUnit reports, and delete their report in finally. This protects the
normal configured pytest reporting path; it does not claim to sanitize arbitrary
external log sinks or opt-in local-variable dumps.

Category list assertions use a payload-free exact-ID/order helper. It suppresses
delegated assertion chaining and hides payload-bearing helper arguments from
pytest's full traceback; fixed exception text alone is insufficient. Related
state/content comparisons likewise fail without rendering private rows.
Isolation snapshots keep the complete original rows in a redacted wrapper with
exact list equality. The `unchanged()` frame is hidden, and visible callers hold
only the wrapper, never an unwrapped snapshot. Other caller locals can still
contain private IDs or credentials. Every isolation test calling `unchanged()`
therefore uses `@private_state_failures`: the dedicated state-mismatch signal
unwinds the work frame and its cleanup before a fresh fixed assertion is raised
outside the exception handler. Unrelated assertion failures propagate normally.
This boundary does not rely on traceback hiding.

The direct-helper state-failure control mutates
real PostgreSQL category state and scans stdout/stderr, the complete rendered
traceback and JUnit for foreign user/ledger/category IDs, with untruncated
arguments/locals in both long and `--full-trace` modes. The latter ignores frame
hiding, so redacted representations remain necessary. The parent privacy check
raises only after payload-bearing capture/scan frames have returned.
The HTTP caller control additionally invokes the existing foreign-child isolation
test for PATCH/DELETE and ordinary/inactive/system categories. It commits a
mismatch immediately before that test's real state check, then verifies that the
ID-bearing work frame is absent from the rendered report and all foreign
sentinels are absent from output and JUnit in both traceback modes.
An automated isolation diagnostic control removes the actual production list
predicate only in a disposable child process, runs the real service/JWT/membership
test, and independently scans stdout, stderr and JUnit output for the foreign
fixture UUID. The child uses the unchanged database guards and migrations on a
fresh random local `pei_*_test` database; the accepted disposable/CI test role
needs `CREATEDB`. Only its successfully created exact database is dropped, never
an existing target and never with FORCE. Receipt/report files are owner-only and
deleted in finally. Production files, guards and authorization are not changed.

Concurrency tests gate actual INSERT/UPDATE execution and observe
pg_blocking_pids, not elapsed sleeps. They cover unique arbitration, leader
rollback, independent ledgers, same/disjoint fields, rename collisions and
deactivation/reactivation. Timeout tests use shorter transaction-local values,
real SQLSTATEs and observer rollback checks, separately from production setting
assertions. Source negative controls cover actual list/target SQL, system guard
and streaming count; restore exact production source and rerun green.

Set `PEI_TEST_DATABASE_URL` to a different fresh, guarded local `pei_*_test`
database for each invocation; never target the demo or a populated database.

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests -q
# Change to another fresh database before explicit browser acceptance.
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_session_e2e.py -q
```

The existing migration smoke and model parity tests remain authoritative for
the unchanged schema head `20260930_0002`. These tests prove this category API,
not isolation for future resource tickets. See [sanitized evidence](../validation/pei-020.md).
