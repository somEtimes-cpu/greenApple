# PEI-100 rate limiting — design and plan

Scope: HTTP admission only; no schema, financial data, worker or provider changes.
Reuse installed Redis and FastAPI dependencies; no service/dependency additions.
One module owns constants, atomic counters, identity keys and failure policy.

| Route | Key | Fixed windows | Redis failure |
| --- | --- | --- | --- |
| POST evidence/bundles | verified issuer + JWT subject | 60/hour, 300/day | closed: 503 |
| POST evidence/bundles/{id}/process (including retries) | same user | 60/hour, 300/day | closed: 503 |
| POST proposals (text) | same user | 60/hour, 300/day | closed: 503 |
| Every tenant write above and all other POST/PUT/PATCH/DELETE | same user, shared across routes/ledgers | 600/minute | open + warning |
| GET /api/v1/me, before authentication/provisioning | client IP | 60/minute | open + warning |

Cost budgets are separate by operation: 60 captures/hour and 300/day accommodate
heavy personal backlog entry; 600 writes/minute is far beyond interactive editing.
These are admission attempts, including invalid requests and retries; no refunds.
Counters start on first admission and expire without extension on denial. One Lua
script checks all windows then increments atomically; denial consumes none in that
budget (a later cost denial can still consume an earlier write admission).
Fixed windows permit boundary bursts; daily caps bound sustained model admission.
Keys hash issuer/subject or canonical IP; headers, ledger IDs and token rotation
cannot select another user's quota. Logs contain only operation/failure policy.
Default IP is the socket peer; TRUSTED_PROXY=true enables a single validated
X-Forwarded-For IP, overwritten by Caddy from its immediate peer. Disable Uvicorn
proxy-header parsing. Enable trust only on the private, unpublished backend.
Outer proxies/NAT conservatively share one IP budget; never trust arbitrary chains.
Stock Caddy lacks native rate limiting: app limits are authoritative; size cap stays.
429 uses rate_limited, no-store and Retry-After (longest blocked window); Redis
checks have a one-second deadline, no retries. Closed cost routes prevent unmetered
model work; open manual/provisioning routes preserve non-model access during outages.
Health/read/static routes are excluded. Existing role/ledger checks remain required.
Frontend keeps text and shows pause messages; API honors up to one day on 429.
Plan: implement module/lifecycle and route dependencies; configure proxy; test real
Redis concurrency, TTL, identity isolation, spoofing, failures, route coverage and UI.
Run focused then full backend checks, frontend checks and independent security review.
Rollout: Caddy/header configuration, API and frontend together; no data migration.
Old API instances lack limits: finish replacing them before claiming enforcement.
Rollback application/config together; expiring Redis keys need no cleanup or backfill.
