# Tenant isolation tests

PEI-014 supplies fixtures, not isolation proof for future APIs. Every applicable
resource ticket must test its own real routes, services, SQL and side effects,
following [the approved design §10](../superpowers/specs/2026-10-01-pei-014-cross-tenant-authorization-test-harness-design.md#10-required-pattern-for-every-future-resource-ticket).

## Start with committed A/B data

`tenant_scenario()` creates independent, function-scoped ownership state.
`commit_pair()` returns immutable A/B records only after commit. Their subjects
and IDs differ even though email, display name and ledger name match. Neither
record is an authorization context or stores a permission expectation.

This executable pattern uses the existing **test-only** owner probe:

```python
from tenant_support import (
    assert_no_foreign_ids, assert_private_not_found, assert_valid_access,
    auth_headers, ledger_path,
)
from test_ledger_access_http import add_ledger_probes

with tenant_scenario() as scenario:
    pair = scenario.commit_pair()
    with tenant_client(attach_routes=add_ledger_probes) as client:
        # Actor A; target A; explicit server requirement: owner.
        token = token_for(subject=pair.a.subject)
        allowed = client.get(
            ledger_path(pair.a.ledger_id, "owner", prefix="/_test/ledgers"),
            headers=auth_headers(token),
        )
        assert_valid_access(allowed, expected_status=200)
        assert allowed.headers["cache-control"] == "no-store"
        assert allowed.json() == {
            "user_id": str(pair.a.user_id),
            "ledger_id": str(pair.a.ledger_id), "role": "owner",
        }
        assert_no_foreign_ids(
            allowed.json(), forbidden=[pair.b.user_id, pair.b.ledger_id]
        )
        denied = client.get(
            ledger_path(pair.b.ledger_id, "owner", prefix="/_test/ledgers"),
            headers=auth_headers(token),
        )
        assert_private_not_found(denied)
```

Use actual product routes in resource tickets, not this probe as their proof.
Low-level factories accept an active `scenario.engine.begin()` connection;
they never commit for you. Finish that transaction before issuing HTTP requests.
Use a new observer connection when proving committed state or denied writes.
`commit_role_change` and `commit_membership_removal` affect only an exact owned
pair and return after commit; removal then relinquishes ownership of that key.
Start the scenario before SQLAlchemy setup transactions/savepoints. Registrations
remain provisional until the caller ends setup: rollback discards that scope's keys;
savepoint release merges them into its parent, not into independent ownership.
Active or uncertain transaction outcomes block cleanup and membership changes.
An uncertain outcome does not block another scenario's setup or cleanup.

## Real identity and setup

`token_for(subject=...)` signs a fresh synthetic token using existing keys and
claims. `tenant_client()` creates a new actual app lifespan, engine and verifier,
with mocked JWKS transport. There is no live Supabase requirement. Neither
helper provisions users. Optional profile metadata is not identity/permission.
Use `verify_token(client, token=...)` for real-verifier service tests only;
never inject its result or a manufactured LedgerAccess into HTTP acceptance.

Direct committed setup is the default. Only provisioning-dependent tests call
`scenario.commit_personal_via_me(client, token_for=token_for)` explicitly. It
reserves a fresh subject, checks client/scenario database agreement, executes
real `/me`, then observes and records only that new private graph's exact keys.
Request failure remains failure, even if reconciliation finds committed rows.
Malformed `/me` responses produce a fixed sanitized failure after reconciliation,
without retaining payload-bearing exception causes or contexts in that failure.
Do not share that reserved subject or mutate its graph until capture completes.
Ambiguous ownership or unavailable observation fails closed, without guessing.
The response-loss regression is cleanup sensitivity, not a replacement for
PEI-012's actual uncertain-commit/concurrent-provisioning tests.

## Ownership and cleanup

Each scenario tracks successful creation keys, not everything reachable from a
user. Category cleanup uses exact IDs; membership cleanup uses exact composite
pairs, then ledger and user IDs. Borrowing a ledger never adopts its owner or
other memberships. A failed duplicate insert does not acquire ownership.
Rolled-back registrations are discarded: another scenario may reuse exactly
the same membership pair or UUID, and must not lose that row during cleanup.
Unexpected unowned FK references roll back the whole cleanup; fix your own
reference explicitly before retrying. Never truncate or clean the whole DB.

Future resources must track their own exact created keys and remove their child
rows/storage/jobs **before** the base scenario exits. Register only rows you
created, including on partial setup failure; do not broaden the base cleanup.
Do not combine new scenarios with the older `owned_rows` reachability cleanup.

## Mandatory per-resource checklist

- AA and BB succeed with the exact expected data; AB and BA deny privately.
- Compare unauthorized and missing targets with `assert_same_private_not_found`.
  A foreign **child ID under the actor's own authorized ledger** must also have
  the missing-ID contract. A wrong-ledger path check alone is insufficient.
- Lists contain exactly the expected IDs, nested data and counts. Use
  `assert_exact_ids` and `assert_no_foreign_ids`; separately prove ordering,
  pagination, filters, financial correctness and other resource semantics.
- UUID-like whole JSON scalars are normalized, including alternate casing,
  compact/braced/URN representations and object keys. The forbidden-ID helper
  is **not** an arbitrary substring scanner: resource-specific URLs and embedded
  identifiers need their own checks. Privacy helpers inspect decoded JSON and
  headers for explicitly supplied private-value sentinels.
- Cover detail, create/update, delete/void, related IDs, evidence downloads,
  object storage and jobs wherever those surfaces exist. Independently observe
  unchanged rows and absence of external side effects after denied writes.
- Test the literal role matrix. Known insufficient members get 403; nonmembers
  get private 404. Optional `shared_roles=("viewer", "editor")` creates S with
  exactly those roles; permissions on A/B do not grant permissions on S.
- Include a small same-app/token regression after committed revocation and
  downgrade. Do not wait for JWT expiry, replace the token or call `/me` to
  refresh permissions. For overlap tests use bounded events/observers, not sleep.
- HTTP dependencies must declare `require_ledger_role(...)`; service entries
  still enforce their minimum role and SQL must include the authorized ledger.
  Never override PEI-011/013 dependencies, fake membership success or inject a
  LedgerAccess into an acceptance request.
- Generic `assert_valid_access` is cache-policy neutral. Test-local probe
  successes explicitly require no-store; product successes follow their approved
  resource/global specs. Error assertions always require no-store.
- Run complete acceptance on **fresh guarded PostgreSQL with zero required
  skips/xfails**, plus unit tests, Ruff and mypy. SQLite is only migration smoke.
  Record sanitized commands/counts: no tokens, subjects, IDs, database URLs,
  secrets, real receipts or raw request/SQL logs in committed evidence.

The SQL sensitivity witness is test-local: removing its ledger predicate yields
a real 200 with B's row, and both ID assertions fail before the safe function is
restored. It demonstrates assertion sensitivity, **not** production category
API isolation. Every future resource still owes all applicable checks above.
