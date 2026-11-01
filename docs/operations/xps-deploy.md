# Private XPS deployment (PEI-090)

Use an approved checkout on Ubuntu LTS. Enable disk encryption where practical,
security updates, a firewall and key-only SSH for a non-root administrator. Install
Docker Engine and the Compose plugin using [Docker's Ubuntu instructions](https://docs.docker.com/engine/install/ubuntu/),
and GNU Make, Git and OpenSSL. Docker access is root-equivalent; never expose its
socket/TCP API. Do not forward router ports. This stack requires no public listener.

Install Tailscale using its [Ubuntu instructions](https://tailscale.com/download/linux),
then join the host and operator devices to the tailnet:

```sh
sudo tailscale up
tailscale ip -4
```

Enable MagicDNS/HTTPS certificates for the tailnet. Keep the proxy bound to its
default `127.0.0.1:8080` and let Serve terminate trusted HTTPS:

```sh
sudo tailscale serve --bg --https=443 http://127.0.0.1:8080
tailscale serve status
```

Use the HTTPS URL reported by Serve; do not use Funnel. If an operator needs
direct tailnet access to Caddy, set `PEI_BIND_ADDRESS` to this host's Tailscale IP.
Use loopback for the Serve recipe above; never use a wildcard bind.
The shipped Caddyfile deliberately serves HTTP; `tailscale cert <full-tailnet-DNS-name>`
is an alternative for an operator-managed TLS proxy configuration, with certificate
renewal then owned by the operator. Do not add Caddy public ACME to this setup.

From the repository root, prepare the runtime file locally (never share its output):

```sh
umask 077
cp deploy/.env.prod.example deploy/.env.prod
chmod 600 deploy/.env.prod
git rev-parse --short HEAD
openssl rand -hex 32
```

Edit `.env.prod` in a local editor. Set `PEI_IMAGE_TAG` to the approved commit;
generate each secret independently with the OpenSSL command. The template lists
required inputs, defaults and derived variables. Keep database/Redis passwords
URL-safe (hex); use a new tag for any rebuilt image, including public auth changes.
Choose `gemini` and model/key values for real processing, or explicitly `mock` for
synthetic smoke tests. Leave Decision-1 shadow off unless intentionally configured.
Only the two `NEXT_PUBLIC_*` values enter frontend build args; never use a secret
or service-role key there. `.env.prod` is ignored by Git and Docker build contexts.
Do not print interpolated Compose config with production secrets; use `--quiet`.

Follow [private access](tailscale.md) for owner-device grants and the exposure
checker, and [auth configuration](auth.md) for the exact Supabase Site URL and
redirect settings for the Serve HTTPS origin. App login and backend JWT checks remain mandatory behind Tailscale.
Before real evidence, review [the MinIO maintenance decision](../adr/0028-pei-090-private-production-runtime.md)
and configure the [encrypted backup and restore runbook](backup-restore.md).
Set the restic runtime variables, escrow its password off the XPS and initialize
the repository after building, before the first `prod-up`.

First boot:

```sh
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod config --quiet
make prod-build
# Once per NEW repository; skip for an existing repository.
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod run --rm -T --no-deps backup init
make prod-up
make prod-ps
```

The eight daemons use `unless-stopped`; `migrate` and `minio-init` must exit 0.
API and worker wait for database, Redis, MinIO, migrations and the private bucket.
Only the proxy publishes a port. Postgres 5432, Redis 6379, MinIO 9000/9001 and
application ports remain unpublished. Frontend has no data-network membership.
Backend/worker can reach hosted auth/model providers through the app network.

Verify container health, HTTPS login, capture/upload and evidence download from
the phone/Mac. Check the supervisor commands in [PEI-090 validation](../validation/pei-090.md)
for readiness and CSP; run `bash scripts/check-exposure.sh` for exposure and
[the production smoke suite](smoke.md) for the user flows. `make prod-logs` tails bounded local logs;
do not publish logs/config containing private data. A later unhealthy status does
not itself restart a running container; inspect dependencies and failures.

For each approved upgrade, record the current commit, image tags and migration
revision; take a tested backup before schema changes. Pull the approved release,
set a new `PEI_IMAGE_TAG`, then:

```sh
git pull --ff-only
make prod-build
make prod-up
make prod-ps
```

`prod-up` stops backup, the proxy and app writers, allows the worker up to 21 minutes to
finish its current job, removes only the two one-shot containers, then reruns
initialization/migrations before app startup. Failure leaves the app stopped;
inspect `docker compose ... logs migrate minio-init`, correct the cause, retry
`make prod-up`. Do not run overlapping deployments or start replicas independently.
This is a short maintenance-window deployment, not rolling/zero-downtime.

Rollback to the recorded previous checkout and `PEI_IMAGE_TAG`, then `make prod-up`
without rebuilding only if the recorded Alembic revision is unchanged and the
schema is compatible. An older migration image may not recognize a newer revision,
even for an otherwise compatible schema. For schema-changing releases, prefer a
forward fix or a separately tested rollback/backup-restore procedure; never
automatically downgrade. Keep old images until the release is verified.

Docker-managed volumes are `pei-prod_postgres_data` (PostgreSQL),
`pei-prod_redis_data` (Redis AOF), `pei-prod_minio_data` (evidence) and
`pei-prod_caddy_data` (Caddy state). Inspect their paths with `docker volume inspect`;
do not edit live volume files. `make prod-down` preserves all volumes. Never use
`down -v` or volume pruning on production. Volume persistence is not a backup.
Changing POSTGRES_PASSWORD in the env file does not rotate an existing DB password;
credential rotation needs coordinated database/application changes.

Backup adds `pei-prod_backup_work` (temporary private staging),
`pei-prod_backup_status` (machine-readable health) and an unused local repository
fallback volume for offsite configurations. Use `make backup-now`,
`make backup-status` and `make restore-drill`; see the backup runbook before
repository/volume maintenance. Backups have dedicated outbound access, with no
published port or production Docker socket mount.
