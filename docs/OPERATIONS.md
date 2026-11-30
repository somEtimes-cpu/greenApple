# Operations

Production runs on one private host (a Dell XPS running Ubuntu LTS) with Docker
Compose, reachable only over Tailscale. This file is also baked into the backup
image as the recovery runbook, so it has to stand on its own.

Never print interpolated Compose config, env files, tokens or logs that contain
private data. Use `config --quiet` to validate.

## 1. Host and private access

1. Use Ubuntu LTS with disk encryption, security updates, a firewall and key-only
   SSH. Install Docker Engine with the Compose plugin, plus git, make and openssl.
   Never expose the Docker socket. Do not forward router ports and do not use
   Tailscale Funnel.
2. Install Tailscale and run `sudo tailscale up`. In the admin console, enable
   MagicDNS and HTTPS certificates. Pick a non-sensitive device name, because it
   shows up in certificate-transparency logs.
3. Caddy listens on `127.0.0.1:8080`, and Tailscale Serve terminates HTTPS:
   ```sh
   sudo tailscale serve --bg --https=443 http://127.0.0.1:8080
   tailscale serve status        # use this exact https://<host>.<tailnet>.ts.net URL
   ```
4. Add a policy grant that allows only the owner's devices to reach `tag:pei` on
   `tcp:443`, and remove any broader rule.
5. Run `bash scripts/check-exposure.sh`. It must show PostgreSQL, Redis and MinIO
   (5432/6379/9000/9001) with no non-loopback listeners.

Turn off access without touching data: `sudo tailscale serve --https=443 off`.

## 2. Auth (Supabase)

- Under URL Configuration, set the Site URL to the Serve URL. The redirect
  allowlist should hold exactly that origin and `/login`, with no wildcards.
- Disable "Allow new users to sign up" and anonymous sign-ins. The backend
  enforces `SIGNUP_POLICY=invite_only` independently.
- Email allowlist entries need a top-level `email_verified` claim, which Supabase
  does not issue by default. Run `deploy/supabase/custom_access_token_hook.sql` in the
  SQL editor and select it under Authentication → Hooks → Custom Access Token.
- To add a person, create the account in Supabase. Then add `sub:<subject>` (or an
  email, but only if the token carries a top-level `email_verified: true`) to
  `SIGNUP_ALLOWLIST` and **recreate** the backend container. The user then signs in
  and `/me` provisions them. To remove a person, delete their entries and recreate
  the backend; their data is kept.
- Enable TOTP under Authentication → MFA. Users enroll in Account → Security, and
  from then on their API calls require AAL2 (`users.mfa_required`).
- **Lost authenticator.** First verify the person out of band. Remove the factor in
  Supabase (Users → that user) and revoke their sessions. Then clear the local flag
  in the app database, after checking that the SELECT returns exactly one user:
  ```sql
  \set sub '<verified Supabase user id>'
  BEGIN;
  SELECT id, mfa_required FROM users WHERE auth_subject = :'sub' FOR UPDATE;
  WITH r AS (UPDATE users SET mfa_required = false, updated_at = CURRENT_TIMESTAMP
             WHERE auth_subject = :'sub' AND mfa_required RETURNING id)
  INSERT INTO audit_events (id, user_id, event_type, resource_type, metadata_json)
  SELECT gen_random_uuid(), id, 'account.mfa_policy_updated', 'user',
         '{"required": false, "operator_recovery": true}'::jsonb FROM r;
  COMMIT;
  ```
  The user then signs in and enrolls a new authenticator. Never ask anyone for
  codes, secrets or passwords.
- Only the two `NEXT_PUBLIC_SUPABASE_*` values go to the frontend, and they are
  baked in at build time. Never use a service-role key anywhere.

## 3. Configure and first boot

```sh
umask 077
cp deploy/.env.prod.example deploy/.env.prod && chmod 600 deploy/.env.prod
openssl rand -hex 32          # one per secret; keep DB/Redis passwords hex
```

Fill in `deploy/.env.prod`. Set `PEI_IMAGE_TAG` to the approved commit
(`git rev-parse --short HEAD`). Choose `gemini` providers with their model and key,
or `mock` for synthetic smoke runs. Leave `DECISION1_SHADOW` off. Set the restic
variables (section 5).

```sh
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod config --quiet
make prod-build
# once per NEW backup repository:
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod run --rm -T --no-deps backup init
make prod-up && make prod-ps
```

`migrate` and `minio-init` must exit 0. Only the proxy publishes a port. Then sign
in from the phone over cellular with Tailscale on, upload a synthetic receipt,
open its evidence and run the smoke suite (section 7).

## 4. Upgrade and rollback

Record the current commit, `PEI_IMAGE_TAG` and Alembic revision, and take a backup
(`make backup-now`) before any schema change. Then:

```sh
git pull --ff-only           # set a new PEI_IMAGE_TAG in deploy/.env.prod
make prod-build && make prod-up && make prod-ps
```

`prod-up` stops the writers, lets the worker finish its current job, runs the
migrations and starts the app again. It then runs `make prod-convert-evidence`,
which rewrites any receipt images still in the older three-copy layout as one plain
JPEG plus preview. It is idempotent and does nothing once every receipt is converted;
a failed file keeps its older copies and is retried on the next run. This is a short
maintenance window, not a rolling deploy. If it fails, the app stays stopped: read `logs migrate minio-init`,
fix the cause and rerun.

Roll back to the previous checkout and tag with `make prod-up` only when the
Alembic revision is unchanged. For releases that change the schema, ship a forward
fix or restore from backup. Never auto-downgrade.

Data lives in Docker volumes `pei-prod_{postgres,redis,minio,caddy}_data`.
`make prod-down` keeps them. **Never** run `down -v` or prune volumes in production.

## 5. Backup and restore

The `backup` daemon takes a daily encrypted restic snapshot. It contains a
consistent `pg_dump`, every evidence object with its metadata, a manifest
(revision, row counts, object count and bytes) and a copy of the Compose files and
this runbook. Retention is 7 daily, 4 weekly and 6 monthly snapshots, and
`restic check` runs weekly.

Set `RESTIC_REPOSITORY` and `RESTIC_PASSWORD`, plus one repository target:
- S3/B2-S3: `s3:https://endpoint/bucket/prefix` with `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`
- B2: `b2:bucket:prefix` with `B2_ACCOUNT_ID` and `B2_ACCOUNT_KEY`
- USB (testing only, not offsite): `/repository` with `RESTIC_LOCAL_PATH=/abs/mounted/dir`

**Store `RESTIC_PASSWORD` somewhere other than the XPS.** Without it the backups
cannot be decrypted. Keep the offsite credentials separate from the app's `S3_*`
(MinIO) credentials.

```sh
make backup-now               # run now (shares a lock with the schedule)
make backup-status            # exits nonzero if unhealthy (no success within 26h)
make restore-drill [SNAPSHOT=<id>]   # isolated restore + full verification
```

The drill restores into a throwaway project with fresh credentials and no ports.
It reads the same repository as production: without `RESTIC_LOCAL_PATH`, that is
the `pei-prod_backup_repository` volume, which the drill never removes. It checks the Alembic revision, the row counts, every evidence hash and the
object totals. Run it after setup, after significant upgrades and monthly.

### Disaster recovery

Fence or stop the old host. Never merge restored data into a running database.

1. Provision a clean host (section 1) and recover the checkout for the snapshot's
   release, the repository location and the escrowed `RESTIC_PASSWORD`. Keep
   Tailscale Serve off for now.
2. Prepare `deploy/.env.prod` from escrow. The new DB and MinIO credentials can
   differ from the lost host's. Run `make prod-build`.
3. Restore into empty services (this refuses non-empty targets):
   ```sh
   dc=(docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod)
   "${dc[@]}" up -d --wait postgres minio
   "${dc[@]}" run --rm -T --no-deps backup restore latest
   "${dc[@]}" run --rm -T --no-deps migrate >/dev/null 2>&1
   "${dc[@]}" run --rm -T --no-deps backup verify     # any mismatch: stop
   ```
4. Run `make prod-up` and check `make backup-status`. Redis comes back empty, so
   retry pending items from the evidence inbox.
5. Turn Serve back on. Sign in, open a known transaction and download its evidence.
   Confirm an unrelated account is denied. Then run `make backup-now` and
   `make restore-drill`.

## 6. Monitoring

The `monitor` service checks every 5 minutes: backup freshness, volume free space
(warn below 20%, fail below 10%), bucket soft quota, worker heartbeat and failed
jobs, new backend 5xx responses and the `/healthz` and `/login` probes.

```sh
make monitor-status
make monitor-test-alert
```

Set `ALERT_WEBHOOK_URL` to an ntfy topic URL (treat it as a secret). Alerts contain
fixed codes only, never data. `MONITOR_SILENCED=true` mutes delivery.

## 7. Smoke test and maintenance

The smoke suite runs against the live stack with a dedicated smoke account that
owns exactly one ledger. Enter credentials interactively; never put them in files
or command arguments:

```bash
set +x
read -r -p 'Origin: ' SMOKE_BASE_URL; read -r -p 'Ledger UUID: ' SMOKE_LEDGER_ID
read -r -s -p 'Email: ' SMOKE_EMAIL; echo; read -r -s -p 'Password: ' SMOKE_PASSWORD; echo
export SMOKE_BASE_URL SMOKE_LEDGER_ID SMOKE_EMAIL SMOKE_PASSWORD
make smoke; unset SMOKE_EMAIL SMOKE_PASSWORD SMOKE_LEDGER_ID SMOKE_BASE_URL
```

Evidence for deleted accounts or ledgers is cleaned up after commit. Reconcile
it regularly:

```sh
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod \
  exec -T backend python /app/scripts/purge_orphaned_evidence.py --dry-run   # then --delete
```
