# PEI-101/102 — MFA and account data lifecycle

User-approved FULL scope: backend, frontend, operations, migration and tests.
Authorities: SECURITY §§2–6/24, DESIGN §55.4, engineering auth/storage contracts.

## Existing boundaries and affected callers
- SupabaseIdentityVerifier verifies JWTs; ExternalIdentity feeds auth/ledger services.
- The browser provider/session coordinator owns credentials and gates all data loads.
- Account sheets extend the existing shell/dialog controls; no independent SDK client.
- LedgerMembership owns access; every domain table is deleted only within its ledger.
- EvidenceStorage owns private keys; deletion adds bounded bulk delete/list operations.
- Provisioning must not recreate a deleted local account from an outstanding token.
- Actor references in retained shared ledgers become nullable, including response types.
- Tests/fakes, migration, rate-limit coverage, operational docs and ticket status change.

## Decisions
1. Native Supabase TOTP enroll/challenge/verify/listFactors/unenroll; no app secrets.
2. Gate before `/me` using provider factor status and current assurance level.
   `aal` is assurance; `amr` is completed authentication, not factor enrollment.
   Persist `users.mfa_required`; reject AAL1 while true and policy enabled.
   Set/clear via AAL2-only `POST /api/v1/me/mfa`; audit changes atomically.
3. Recent auth means signed `iat` less than 300 seconds old; it is token recency,
   not proof of password re-entry. UI explicitly reauthenticates through Supabase.
4. Leave/remove access preserves ledger data; a final owner must delete the ledger.
5. Owner deletion requires exact ledger-name confirmation and recent auth.
6. Delete my data requires `DELETE MY DATA`, deletes sole-owner ledgers, removes
   other memberships and the local user; retained shared data loses actor references.
   The provider account remains for operator deletion; a subject-hash tombstone
   blocks automatic local reprovisioning until the operator intentionally resets it.
7. Commit rows, counts-only tombstone and private cleanup keys together; delete
   objects afterwards. Failed deletes retain durable retries (ADR-0030).
8. Enumerate evidence keys in bounded pages for orphan reconciliation, including
   unreferenced derivatives/in-flight uploads; report counts only, dry-run by default.
9. Export opens the existing Account action; no HEAD probe or duplicate export UI.

## Implementation and verification order
1. Expand with default-false MFA flag, tombstone/cleanup tables and nullable actors.
2. Extend JWT identity/policy and storage contracts, then locked deletion services/API.
3. Extend the single browser session coordinator and Account sheets.
4. Test JWT policy, fresh auth, roles/404, confirmation, last owner, shared ledgers,
   every scoped table, storage failure/retry, audit privacy and migration up/down.
5. Test mocked enrollment/challenge gating; type/lint/format/unit checks.
6. Run focused then full backend suite on only the supervisor-assigned DB/Redis.
7. Independent FULL review; record exact deferred desktop/mobile Playwright commands.

## Rollout and rollback
Apply additive migration before new app; no financial backfill or routine deletion.
Deploy API/frontend together; old API cannot enforce the MFA flag or handle null actors.
Drain old API/workers before enabling deletion. Keep cleanup job scheduled thereafter.
Rollback before deletion is reversible; afterwards downgrade refuses null historical
actors, required MFA flags or pending cleanup rather than dropping protection/work.
Explicit data deletion itself is irreversible except operator backup restore.
