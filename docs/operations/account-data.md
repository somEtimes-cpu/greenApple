# Export and explicit data deletion (PEI-102)

Account → Data & account opens the existing Account Export action. No availability
probe or second export implementation is used. Export is not tied to model
availability. Take any desired export **before** deletion; evidence archive export
has its own delivery scope. The integration trigger is `account-export` (hash fallback
`#account-export`); PEI-085's component is absent from this worktree, so the supervisor
must connect that ID/import at integration.

| Action | Data retained | Data removed |
| --- | --- | --- |
| Leave / owner removes a member | All ledger and evidence records | That membership only |
| Owner deletes ledger (exact name required) | Minimal hashed-ID/time/row-count audit | Entire ledger, including transactions and evidence |
| Delete my data (`DELETE MY DATA`) | Shared ledgers with other owners; Supabase account | Sole-owner ledgers, all own memberships and local user |
| Operator deletes Supabase account | Existing local ledgers unless separately deleted | Provider account and provider sessions, through Supabase tools |

A last owner cannot leave or remove themselves without deleting the ledger. Sole
owner means only owner, even if editors/viewers are members: deleting that ledger
removes their access too. Shared records authored by a deleted user remain with
other owners, with historical actor references cleared. This does not scrub text
that other owners retain in their ledger records. Ordinary transaction deletion
still uses void semantics. Whole-ledger hard deletion is an explicit privacy action,
never a routine migration or transaction edit.

The API requires a signed token issued less than five minutes ago; the UI requests
explicit provider reauthentication. Token refresh can also issue a recent token,
so this check is token recency, not backend proof of password re-entry (ADR-0030).
A successful request can leave private evidence cleanup pending. The database
commit removes data/access, writes the minimal tombstone and saves cleanup keys
atomically; storage deletion runs afterwards. No keys/content appear in tombstones.

## Pending cleanup and orphan reconciliation

The backend image includes the command. Use the existing production Compose
environment and run inside its backend container (no new service):

```sh
docker compose -f deploy/docker-compose.prod.yml exec -T backend python /app/scripts/purge_orphaned_evidence.py --dry-run
docker compose -f deploy/docker-compose.prod.yml exec -T backend python /app/scripts/purge_orphaned_evidence.py --delete
```

For a source checkout, run with DATABASE_URL, default ledger timezone and S3
credentials supplied by the environment. The script never loads an environment
file. It will not create a missing bucket. Preview (the default) prints counts:

```sh
uv run --no-sync --project backend python scripts/purge_orphaned_evidence.py --dry-run
```

After reviewing counts, the operator explicitly purges:

```sh
uv run --no-sync --project backend python scripts/purge_orphaned_evidence.py --delete
```

Schedule the `--delete` command regularly on the existing host scheduler; no new
service is needed. Monitor exit status and `evidence_deletions` count/attempts. Delete mode reports
remaining pending rows and exits nonzero while cleanup remains outstanding.
Repeated storage errors preserve queue entries; retries can safely repeat deletes.
The scan checks private object keys in pages of at most 1,000 and keeps objects
whose ledger exists. Stop/drain uploads and workers for a final privacy purge, then
rerun after they finish: in-flight uploads may leave additional orphan objects.
Detached PDF derivatives are covered by both manifest cleanup and namespace scan.

Short-lived signed URLs can remain usable until their existing expiry. For bucket
versioning, delete historical versions through the provider's retention tools; the
app deletes current objects only. Backups, object versions and exported copies
follow their separate retention/deletion policy. Do not claim these are erased by
the app's data deletion response.

## Provider account and rollback

Delete my data signs out the browser locally. The Supabase account itself remains.
An operator should revoke sessions and delete that user in Supabase Authentication
when provider account removal is desired. The app keeps an issuer/subject SHA-256
tombstone to refuse automatic `/me` reprovisioning. An intentional later return
requires operator review/removal of that marker, or a new provider identity.

Apply migration `20261101_0026` before deploying the new API. Stop old processes
before enabling destructive operations: old response schemas may reject null
historical actors. The migration deletes no financial rows. Its downgrade refuses
pending cleanup, tombstones or erased authors; do not remove those guards to make a
rollback pass. Deletion itself requires an explicit backup restore to undo. Reapply
deletions before exposing restored backups. See ADR-0030 for the ordering decision.
