# Backup and recovery (PEI-093/094)

The daily `backup` daemon creates an encrypted restic snapshot of the PostgreSQL
custom dump, every object in the private evidence bucket, object metadata and a
small manifest plus non-secret Compose sources and this recovery runbook. It has
internal data-network access and a separate outbound
network for S3/B2; it publishes no ports and has no Docker socket or raw MinIO
volume. It reuses the locked backend Python dependencies and PostgreSQL 17.6
client, with restic pinned to 0.18.1. Compose 2.17+ is needed for the image build's
`additional_contexts` dependency on the backend image.

## Configure and start

Use a **dedicated repository for this deployment**. In the protected
`deploy/.env.prod` file, set `RESTIC_REPOSITORY` and `RESTIC_PASSWORD` plus either:

- S3 (including B2's S3 API): `s3:https://endpoint/bucket/prefix`,
  `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, optionally `AWS_SESSION_TOKEN`
  and `AWS_DEFAULT_REGION`.
- Native B2: `b2:bucket:prefix`, `B2_ACCOUNT_ID`, `B2_ACCOUNT_KEY`.
- External USB: `/repository`, and `RESTIC_LOCAL_PATH` set to an **absolute host
  directory on the mounted drive**. The container runs as UID/GID 1000; grant it
  access to that directory. Verify the drive with `mountpoint` before initializing
  or starting backup. Compose can create a missing bind directory; it must not
  silently become an on-host substitute for the drive.

The app's `S3_*` credentials read local MinIO; the `AWS_*`/`B2_*` credentials
authenticate to the offsite repository. They must be separate. The unused default
`backup_repository` volume is only a mount fallback for remote repositories; for
local restores always supply `RESTIC_LOCAL_PATH` so the drill sees the same repo.
An on-host or USB-only repository is useful for testing but does not satisfy the
production requirement for encrypted offsite storage. No repository is initialized
automatically: a missing drive, wrong password or unreachable repo fails the run.

**Keep `RESTIC_PASSWORD` outside the XPS**, in a password manager/offline recovery
record accessible after total host loss. Losing it means losing the backups.
Escrow repository location/credentials, app secret references, approved release
commit/image tags and this runbook separately. Git retains non-secret deployment
manifests and migrations; the backup also carries an allowlisted copy of its
Compose sources and runbook. Restic does not copy `.env` files or identity-provider
secrets. Protect runtime env files with mode 600; never print interpolated config,
tool debug output or production dumps. Do not enable shell tracing.

After `make prod-build`, initialize the new repository once, then start the stack:

```bash
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod \
  run --rm -T --no-deps backup init
make prod-up
make backup-status
```

For an existing repository skip `init`. First start runs immediately. Later runs
start 24 hours after the last attempt; restart preserves that schedule. Failures
exit nonzero, and Docker restarts the scheduler without a tight retry loop. Retry
after correcting a failure with `make backup-now`. Manual and scheduled runs share
an OS lock; overlapping attempts exit nonzero without changing the active status.
`prod-up` stops backup before migrations and starts it after application health
passes; it does not wait for the potentially long first backup. Monitor backup
health separately. Do not run deployments, manual dumps,
drills/prune operations or out-of-band bucket edits concurrently with backup.

## Contents, consistency and capacity

`pg_dump --format=custom --snapshot=…` and manifest row counts use the same exported
repeatable-read PostgreSQL snapshot. S3 listings are paginated and objects are
streamed in 1 MiB chunks. Each object's own `Metadata.sha256` must match its bytes;
the original object's hash must also match `evidence_files.sha256`. The latter
remains the original-upload hash after preprocessing, so it must **not** be used
as a derivative hash. All four referenced variants and all other bucket objects
(including additional PDF processing pages) are copied with their metadata and
content type. Logical keys become hashed local filenames to prevent traversal.

Before publication every evidence-file row must have a recoverable object and all
its non-null references must exist in the staged copy. No app write lock is added.
A concurrent original deletion/replacement can cause a safe failed run; retry in
a quiet capture/processing window. Runbook procedures assume only the application
writes the evidence bucket. The manifest contains format version, UTC timestamp,
release image tag, Alembic revision, transaction/evidence-file row counts and
object count/bytes.

Staging is a private disk volume (`backup_work`), not memory or the MinIO data
volume. Budget space for a full bucket plus custom dump and restic's repository
growth; monitor host/USB free space. Memory is bounded by streaming/pagination,
though restic's own index requirements grow with the repository. Use host disk
encryption. Temporary dump/objects are removed after success or handled failure;
an abrupt kill/power loss can leave staging until the next run removes it. Drill
volumes temporarily contain decrypted data and need the same host protection.

## Retention, checks and failure signals

Only successful restic backup calls receive `pei-complete-v1`. Failed/incomplete
snapshots remain tagged `pei-pending-v1` and are never selected as `latest`.
After backup, `restic forget --prune` retains 7 daily, 4 weekly and 6 monthly
snapshots for this deployment's host/path group. `restic check` runs on the first
success and at least weekly thereafter; it checks repository structure, not a
full read of every data blob. Periodic drills read and hash every evidence object.
Run a drill after first setup, significant upgrades and periodically (monthly).

`backup_status:/status/status.json` atomically records `last_success_at`,
`last_status`, `last_error`, `last_attempt_at` and `last_check_at`. Errors are fixed
codes (`capture_failed`, `restic_backup_failed`, `retention_failed`, `check_failed`,
`cleanup_failed`, `interrupted`), never upstream messages. `make backup-status`
prints safe status and exits nonzero for unhealthy state. The Docker healthcheck
fails when there is no success, the last run failed, or success is over 26h old.
A running job stays healthy only while its previous success is fresh. A terminated
scheduler marks its interrupted run failed on restart. A missing/stopped container
also makes `make backup-status` fail. PEI-104 owns alert delivery; unhealthy status
does not itself restart a container or notify anyone.

Use status to identify the failed stage, check capacity/config/network privately,
then retry. Do not automatically unlock a repository: establish that no process
owns a lock before operator-directed `restic unlock`. Failed candidate snapshots
are deliberately not automatically expired by the successful-snapshot policy;
after diagnosing a failure, inspect pending snapshots privately and explicitly
forget their IDs, followed by prune. Never share listings containing host/path
metadata. This prevents indefinite space growth after repeated partial failures.

## Isolated restore drill

```bash
make restore-drill                         # latest complete snapshot
make restore-drill SNAPSHOT='<snapshot-id>'  # replace with 8–64 lowercase hex digits
```

Use `PEI_IMAGE_TAG` for the release that created the snapshot. The standalone
`deploy/docker-compose.restore-drill.yml` never inherits production networks or
volume names. `scripts/restore-drill.sh` generates a random project and fresh
database/S3 credentials, starts only PostgreSQL/MinIO, and restores into fresh
volumes without published ports. Only the encrypted repository is shared input;
restic requires repository writes for its temporary locks. No backend, worker,
auth, model provider or Redis is started.

The drill restores the selected snapshot, refuses a populated target DB/store,
runs single-transaction `pg_restore`, restores private S3 objects with metadata,
runs `alembic upgrade head`, then verifies:

1. Alembic revision equals the manifest (a different image/head fails).
2. Transaction and evidence-file row counts equal the manifest.
3. Every non-null evidence object reference is present, with original DB SHA-256
   and per-object metadata SHA-256 preserved.
4. Every restored object is read and hashed; total object count/bytes match.

Only counts and pass/fail are printed. Successful verification removes decrypted
staging. The shell removes its own project's containers/networks/volumes on
success, error or catchable signal; cleanup failure is nonzero. SIGKILL/host loss
cannot run a trap: inspect `docker compose ls` for orphaned `pei-drill-*` projects
and remove **that specific drill project only**, with the same standalone file
and temporary credentials. Never apply `down --volumes` to production. A drill
does not test authenticated browser access; complete DR step 8 separately.

## Disaster recovery: DEPLOYMENT.md §19, steps 1–8

Perform recovery with the old host stopped/fenced; never merge restored data into
a running production database. Commands below use a **clean replacement host**
and the approved snapshot release. Preserve old volumes for investigation and
rollback; do not drop databases, overwrite buckets or downgrade schemas.

1. **Provision clean host.** Enable disk encryption, firewall and security updates.
   Recover the approved checkout/images, this runbook, repository location and
   off-XPS restic password. Confirm sufficient staging and restore space.
2. **Install Docker/Tailscale/proxy.** Follow [XPS deployment](xps-deploy.md), keep
   ingress disabled until verification, use no router forwarding/Funnel, and
   build the snapshot's backend/backup/MinIO images. Prepare the complete mode-600
   runtime file from escrow locally now: Compose interpolates required variables
   for all services even when starting only storage. Step 5 verifies/rotates the
   application/provider secrets before starting any app service. New destination
   DB/MinIO credentials can differ from the lost host's credentials.
3. **Restore PostgreSQL.** Do not start `migrate` or `minio-init` before restoring.
   Define the command array and start empty destination services:

   ```bash
   dc=(docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod)
   "${dc[@]}" up -d --wait postgres minio
   "${dc[@]}" run --rm -T --no-deps backup restore latest
   ```

   `restore` first reads/decrypts the snapshot and restores PostgreSQL atomically.
   It refuses nonempty destinations; a failed partial recovery needs another
   explicitly provisioned clean destination, never an automatic drop/overwrite.
4. **Restore object storage.** The same `restore` command then uploads all objects
   and metadata to the new private bucket. No raw MinIO volume copy or public
   bucket policy is used. A failure stops recovery before any application starts.
5. **Restore environment secrets.** Verify the escrowed auth, provider, Redis and
   app runtime configuration prepared in step 2. Keep `PEI_IMAGE_TAG` at the snapshot
   release for verification. Restore/reconfigure auth redirects and tailnet URL.
   Use `"${dc[@]}" config --quiet`, never an interpolated config dump.
6. **Run migrations and verify.** Use the snapshot release first:

   ```bash
   "${dc[@]}" run --rm -T --no-deps migrate >/dev/null 2>&1
   "${dc[@]}" run --rm -T --no-deps backup verify
   ```

   Revision/count/hash mismatch is a stop condition. After this proof, upgrading
   to a newer approved release is a separate normal deployment with its own
   pre-upgrade backup; a newer head cannot satisfy snapshot revision equality.
7. **Start services.** Run `make prod-up`, check health and `make backup-status`.
   Re-enable private proxy/Tailscale Serve only after service verification. Redis
   is fresh: inspect pending/failed processing in the evidence inbox and use the
   normal retry flow; cached queues are not restored or automatically replayed.
8. **Verify authenticated access and evidence download.** Log in through the
   private HTTPS origin, check a known transaction and download evidence as its
   authorized ledger owner. Confirm an unrelated account cannot access it. Run
   `make backup-now` and `make restore-drill` on the recovered deployment. Record
   release, snapshot ID, counts and pass/fail without financial/receipt content.

Rollback of this automation is stopping/removing only `backup`; keep encrypted
repositories and status volumes. No app schema, data migration or downgrade is
introduced. End-to-end synthetic supervisor commands and current validation are
in [PEI-093/094 validation](../validation/pei-093-094.md).
