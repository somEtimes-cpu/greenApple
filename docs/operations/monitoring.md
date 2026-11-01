# Production monitoring (PEI-104)

`monitor` reuses the pinned backend image and its existing boto3, RQ/Redis and
httpx dependencies. It checks once, then sleeps 300 seconds. No extra observability
stack, ports, Docker API/socket, migration, or financial query is required.
Start it with `make prod-up`; inspect it with `make prod-ps` and
`make monitor-status`. Status prints only fixed names, severities and codes;
exit status 1 means an unhealthy, unavailable or stale report.

| Check | OK | WARN | FAIL |
|---|---|---|---|
| Backup | Successful backup at most 26h old; running after success is allowed | — | Failed last run, missing/invalid status, future timestamp, or success older than 26h |
| PostgreSQL / MinIO filesystem | Free blocks at least 20% | Below 20%, at least 10% | Below 10%, inaccessible mount or invalid thresholds |
| S3 bucket | Both usage measures below 80% of soft quota | Either bytes or count at least 80% | Either at least 100%, API failure, or incomplete bounded scan |
| Evidence worker | Heartbeat at most 600s old and failed count did not increase | — | No fresh heartbeat, increased failed registry count, or Redis failure |
| Backend errors | No new 5xx responses since last sample | — | Any new 5xx or inaccessible/invalid counter |
| Service probes | Backend `/healthz`, frontend `/login`, proxy `/login` each return 200 | — | Non-200 or connection failure |
| Monitor | Valid persisted state and delivered alerts | — | Corrupt state, delivery failure, or report older than 900s |

Disk checks use `statvfs` on **read-only mounts of the actual named volumes**:
available blocks divided by total blocks, equivalent to df's Available/total
(rather than parsing rounded `Use%`). They never open database/object files.
The worker checks only the evidence queue's failed count and heartbeat fields,
without reading jobs or cleaning registries. Backup status is mounted read-only.
PostgreSQL/Redis availability is covered by backend readiness; MinIO by S3;
worker/backup by their probes. Successful one-shot migrate/minio-init containers
are not running services. The frontend and proxy are probed directly as well.

Environment overrides (empty values use Compose defaults):

| Name | Default |
|---|---|
| `MONITOR_DISK_WARN_PERCENT` | `20` |
| `MONITOR_DISK_FAIL_PERCENT` | `10` |
| `MONITOR_OBJECT_QUOTA_BYTES` | `107374182400` (100 GiB) |
| `MONITOR_OBJECT_QUOTA_COUNT` | `1000000` |
| `ALERT_WEBHOOK_URL` | Empty: local health indication only |
| `MONITOR_SILENCED` | `false` |

Disk settings require `0 < FAIL < WARN <= 100`; quotas must be positive.
Set quotas for the host/bucket's actual capacity. The quota is advisory, not an
S3 write limit. Listing uses pages of 1,000 objects, at most 1,000 pages / 60s;
`scan_limit` fails explicitly. Once quota is exceeded, listing stops early.
Only current objects count: version history, incomplete multipart uploads and
provider overhead are excluded. Local filesystem space still covers physical use.

## Delivery and silence

Set `ALERT_WEBHOOK_URL` to an ntfy topic URL: ntfy.sh, a self-hosted ntfy topic,
or another receiver accepting a plain POST body and `Title: PEI monitoring`.
Use HTTPS outside a trusted local network. Treat a capability/topic URL as a
secret. This interface does not add provider-specific auth headers or JSON.
Subscribe to the receiver/topic before testing. Only fixed text is sent, such as
`PEI alert: backup FAIL backup_stale`; URLs, credentials, object keys, job IDs,
exceptions, response bodies and financial data never enter messages or logs.
Redirects are rejected. A 2xx response acknowledges delivery.

For each check: OK → WARN/FAIL sends an alert; severity or code change sends an
update; unchanged non-OK repeats no sooner than six hours; recovery sends
`PEI resolved: <check> OK healthy`. State/acknowledgements survive container
recreation in `monitor_state`. Failed delivery retries at the next check. A
pending failure survives recovery and is sent before the resolved message.
Writes are atomic and checks hold a filesystem lock. Delivery is at least once:
a process crash after receiver acceptance but before acknowledgement can duplicate
one message. Pending state is bounded per check, not an incident history.

`make monitor-test-alert` sends `PEI test: monitor FAIL test_alert` immediately,
without modifying real check state. It fails if no receiver is configured.
It deliberately works while silenced so an operator can verify delivery.
See [local end-to-end commands](../validation/pei-104.md) for an isolated receiver
and a real failure/recovery drill that never contacts an external webhook.

To silence delivery while retaining checks, set `MONITOR_SILENCED=true` and
recreate just `monitor` using the production Compose command. Set it back to
`false` and recreate to resume. Pending notifications are retained. Clear
`ALERT_WEBHOOK_URL` for health-only operation; do not delete `monitor_state` to
silence, since that loses deduplication and counter baselines.

WARN/FAIL makes the monitor container unhealthy **even if delivered or silenced**.
Failed delivery and stale state also make it unhealthy. Docker does not restart
containers merely for being unhealthy; `make prod-ps` is the local fallback.

## Boundaries and limits

The backend's ASGI middleware counts explicit 5xx and uncaught exceptions before
response start, with a process UUID and cumulative count. It keeps no request
paths, headers or bodies. `/internal/metrics/errors` is absent from the public
FastAPI router/OpenAPI, and Caddy explicitly returns 404 for internal paths.
Next only rewrites `/api/v1/*`; backend and monitor have no published ports.
All trusted containers on the service network can read these aggregate counters.
Do not publish the backend directly. Keep the current single Uvicorn process;
multiple API workers/replicas require shared counters or per-instance sampling.

A restarted API can lose errors that were never sampled; the new process's count
is evaluated from zero. Failed-job registry count deltas can miss an addition
balanced by removal/expiry between polls. Recovery means no new failures in the
latest interval, not that an old failed job was retried. Monitor state loss resets
baselines (existing failed jobs then alert). S3 work is bounded; tune capacity or
replace bucket scanning with provider metrics when it reaches the scan limit.
A 240s process deadline bounds stalled runs; stale-state health detects failure.

Same-host monitoring cannot deliver during host/network/power loss. An optional
external uptime check (for example Uptime Kuma) can cover that later. No available
RAM alert is added in this ticket; host memory remains an operator check.
Rollback: stop/remove `monitor`, restore Compose/Caddy/backend/Makefile together;
retain `monitor_state` for later reuse. No application data/schema is changed.
