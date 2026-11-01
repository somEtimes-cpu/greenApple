# ADR-0030 — Account deletion, retained ownership and MFA assurance

Status: accepted for PEI-101/102's user-approved implementation.

## Context
SECURITY §24 distinguishes access, ledger, evidence and identity-provider deletion.
Financial void semantics protect history within a retained ledger; they must not
make a user's explicit whole-ledger privacy deletion impossible.

## Decision
| Operation | Authorization and confirmation | Result |
| --- | --- | --- |
| Leave ledger | Current member, recent token | Remove own membership; reject final owner |
| Remove member | Owner, recent token | Remove target membership only; reject final owner |
| Delete ledger | Owner, recent token, exact ledger name | Hard-delete entire ledger aggregate and private evidence; retain counts-only tombstone |
| Delete my data | Current user, recent token, `DELETE MY DATA` | Delete sole-owner ledgers, leave shared ledgers, erase local user and null retained actor references |
| Delete provider account | Supabase operator | Separate provider session revocation and account deletion |

The app never deletes the Supabase account. Shared records remain owned by their
other ledger owners. Nullable actor references represent a deleted account without
inventing a replacement actor or deleting another owner's financial history.
An account tombstone holds only the issuer/subject digest and time to prevent an
old token or automatic `/me` provisioning from recreating the deleted local user.
Ledger tombstones contain only a SHA-256 ledger-id digest, timestamp and row counts;
no names, amounts, evidence content, email or raw identifiers.

Deletion locks the ledger and rechecks membership/ownership inside the transaction.
Account deletion locks affected ledgers in stable order and checks current owners.
FK-safe bulk deletes are scoped by ledger; item provenance is scoped via its parent.
The same commit persists storage cleanup keys outside the deleted ledger. Only
after commit does best-effort storage deletion run in bounded batches. Retries are
idempotent and retained on any failure. This chooses temporarily orphaned private
objects over irreversible missing evidence if the database transaction rolls back.
An operator reconciliation script also scans the private namespace for absent
ledgers, covering detached derivatives and uploads racing deletion. It prints
counts only and defaults to dry-run. Stop/drain workers before a final purge; rerun
afterward. Existing signed URLs can survive until their short TTL expires. Versioned
storage and backups require their separate retention/purge procedures.

## MFA and recent authentication limits
Supabase JWT `aal` is `aal1` or `aal2`; `amr` records methods and authentication
timestamps, not enrolled factors. Reference: Supabase JWT claims reference and
Auth MFA guide (`/docs/guides/auth/jwt-fields`, `/docs/guides/auth/auth-mfa`).
Installed supabase-js types/implementation and existing synthetic JWT tests are
the offline contract evidence; no live provider calls are part of implementation.
The browser checks provider factor/assurance status before any ledger bootstrap.
The local `users.mfa_required` boolean is the server policy authority. With
`AUTH_REQUIRE_AAL2_FOR_ENROLLED=true` (default), ledger authorization, `/me`
bootstrap and account erasure reject AAL1 for flagged users with 401 `mfa_required`,
including fresh password-only tokens with no TOTP history. The flag is read from
the database on each request; token refresh cannot clear it. AMR remains validated
but is not used to infer enrollment. No user metadata is used for policy.

`POST /api/v1/me/mfa` accepts only `{required: boolean}` and requires signed AAL2
for both enabling and disabling, even when the global enforcement switch is off.
It resolves the user from the verified subject, serializes with account lifecycle
operations, and commits the flag and a non-financial audit event together.
Repeated same-value requests are idempotent. Enrollment/challenge verification
sets the flag before success. Last-factor removal clears it while fresh AAL2 is
still available, before native unenrollment can downgrade the session; failed
unenrollment attempts restore it. Removing one of several factors keeps it true.
Provider changes and our database cannot share a transaction: interruption between
the clear and removal may leave a provider factor enrolled with the local flag off.
The next verified challenge synchronizes it; operators must check both systems
when recovering interrupted changes. This ordering avoids a last-factor lockout.
Existing provider enrollments are synchronized after successful AAL2 verification
or during an AAL2 bootstrap, before workspace publication. First-time users are
privately provisioned through `/me` if the policy endpoint returns 404, then the
flag update is retried once; deleted-account tombstones still prevent provisioning.
Enrollment is not guessed or backfilled by migration. Dashboard changes alone do
not update the flag. Lost-factor recovery requires verified out-of-band identity plus provider
reset and the exact SQL procedure in `docs/operations/mfa.md`.

Destructive routes require signed token `iat` in the last five minutes. Supabase
refresh can issue a new token without password entry: this is the requested token
recency check, not a guarantee of credential re-entry. UI reauthenticates explicitly.
Missing/invalid recency fails closed. MFA secrets remain in temporary enrollment UI
state only and are cleared on close; the application persists no TOTP secrets.

## Compatibility and rollback
Migration 20261101_0026 adds a non-null default-false MFA column and makes historical
actor columns nullable; it deletes no existing financial data or rewrites existing
user values beyond the column default. Apply it before new code. Old readers and
writers tolerate the defaulted column, but cannot enforce its policy: drain old API
processes before enabling MFA flags, and old workers before enabling deletion.
Roll back only to an MFA-flag-aware version while any flag is true, and a
null-compatible version after deletions. Downgrade refuses required MFA flags,
pending cleanup, tombstones or null actor rows so it cannot silently destroy privacy
work/audit or fabricate data. Restore backups only as an explicit operator
action, reapply deletion records and reconcile objects before reopening access.
