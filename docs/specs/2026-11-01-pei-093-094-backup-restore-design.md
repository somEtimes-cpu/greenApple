# PEI-093/094: encrypted backup and restore proof

- Scope: deployment, operations scripts and tests; no app/schema changes.
- Owners: backup reads PostgreSQL/S3; app remains their sole business writer.
- Reuse the backend's locked boto3/psycopg runtime and PostgreSQL 17 client.
- Copy restic from version-pinned `restic/restic:0.18.1`; no new scheduler package.
- Backup joins internal data + dedicated outbound network, with no ports/socket.
- Offsite S3/B2 credentials and password enter only through runtime environment.
- `/repository` supports an operator-mounted USB path using the same repository env.
- Operator keeps the restic password and release/secret recovery notes off XPS.
- One Python sleep loop starts a run daily; manual runs share an OS file lock.
- Export a repeatable-read snapshot; pg_dump custom format and counts share it.
- No app locks: verify all snapshot DB references against staged bytes before publish.
- Concurrent deletion/replacement can fail a run safely; retry in a quiet window.
- Do not overlap releases or out-of-band S3 writes with a backup.
- Page S3 listings, stream bodies, retain content type/metadata and verify SHA-256.
- Store objects under hashed local names; retain logical keys only inside encryption.
- Original hashes match evidence_files.sha256; derivatives use S3 metadata.sha256.
- Verify every DB reference before publishing a single restic snapshot containing
  dump, objects, metadata and manifest (release, UTC, revision, counts and bytes).
- Include allowlisted non-secret Compose sources and recovery runbook; no env files.
- Temporary private staging uses a disk volume; remove it after success/failure.
- Retain 7 daily / 4 weekly / 6 monthly; check weekly, including first run.
- Atomic status stores safe fixed error codes, last success/attempt/check times.
- Failed runs exit nonzero; health fails on failed/missing success or age >26h.
- Drill selects latest/tagged or explicit snapshot into a unique Compose project.
- Fresh DB/S3/work volumes, private network, no ports/app/worker/auth/provider calls.
- Restore dump and objects, run existing Alembic head, compare revision/counts
  and stream/hash every restored object; original DB hashes are also authoritative.
- Use the snapshot's release image: a newer head deliberately fails revision equality.
- Always remove only the drill project's containers/volumes, including on failure.
- Forward path: build, initialize dedicated repo, backup, drill, enable daily daemon.
- Rollback: stop/remove backup service; preserve app data, status and encrypted repo.
- No mixed-version app change; prod-up stops backup before running migrations.
- Static/unit proofs here; supervisor owns Docker end-to-end and offsite credentials.
