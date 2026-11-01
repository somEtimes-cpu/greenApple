# Supabase TOTP and account recovery (PEI-101)

The application uses Supabase Auth's native TOTP implementation. It does not store
passwords, TOTP secrets or recovery codes. Keep app login and backend JWT checks
enabled on private XPS/Tailscale deployments too (DEPLOYMENT §8).

## Enable and enroll

1. In the correct Supabase project's Authentication settings, open Multi-Factor
   Authentication and enable TOTP enrollment/verification. Dashboard labels may vary.
2. Apply migration 0026 before deploying the new API/frontend. Drain old API
   processes before enabling MFA: old code cannot enforce the persisted policy.
3. In Account → Security, add an authenticator. Scan the QR code or manually enter
   the secret into the authenticator, then verify the six-digit code. The app uses
   the resulting AAL2 token to set the local MFA requirement before reporting success.
4. Sign out and back in. Verify the challenge before ledger data appears. A direct
   API request with a password-only AAL1 token must also return 401 `mfa_required`.
5. Removal requires a fresh native challenge. Removing the last verified factor
   clears the local flag before provider unenrollment; removing one of several
   keeps it set. Failed removal attempts restore the flag and report errors.
   Enrollment secrets disappear on close; cancel/discard removes incomplete setups.

`AUTH_REQUIRE_AAL2_FOR_ENROLLED=true` is the API default; explicit `false` disables
its persisted-flag enforcement, not the browser challenge or the AAL2 requirement
for changing the flag. Invalid boolean values fail startup. Supply this setting
through deployment environment configuration; never expose privileged provider keys.

## Enforcement boundary

The signed JWT `aal` says `aal1` or `aal2`. AMR records completed methods, not factor
enrollment. `users.mfa_required` is the durable server policy; fresh password tokens,
refresh tokens and AMR without TOTP cannot bypass it while enforcement is enabled.
Ledger authorization, `/me` bootstrap and local-account deletion read that flag.

`POST /api/v1/me/mfa` with `{ "required": true }` or `{ "required": false }` requires
AAL2 in either case, applies only to the authenticated user, uses the write limiter,
and atomically audits policy changes without credentials or financial content.
Same-value retries do not create duplicate audit events. API success is HTTP 204.

The migration defaults existing users to false; it does not query Supabase or guess
enrollment. Existing factors synchronize after the next successful AAL2 challenge,
explicit reauthentication or restored AAL2 bootstrap before workspace publication.
First-time enrolled users are provisioned privately before policy synchronization;
deleted-account tombstones still block provisioning. Complete verification before relying
on server enforcement for a previously enrolled user. Dashboard changes alone do
not update this local policy. Cross-system removal is not atomic: interruption
between clearing the flag and removing the last factor can leave a factor enrolled
with local enforcement off. Retry verification/removal, or reconcile both systems
through the recovery procedure below. Downgrade refuses any true flag.

Offline implementation evidence: installed Supabase auth-js types/implementation
and synthetic signed-token tests. Native contracts:
- <https://supabase.com/docs/guides/auth/jwt-fields>
- <https://supabase.com/docs/guides/auth/auth-mfa>
- <https://supabase.com/docs/reference/javascript/auth-mfa-enroll>

No live provider/dashboard validation was performed in this task.

## Lost authenticator / recovery

Only after verifying the person's identity out of band, an operator resets/removes
the lost factor in Supabase Dashboard → Authentication → Users → the verified user
and revokes existing sessions as appropriate. Record the recovery in the private
operator log. Match the Supabase user ID to the application's `users.auth_subject`;
never select an account from an unverified email claim.

Run this exact parameterized procedure in `psql` against the application database
(not Supabase's `auth.users`). Replace the synthetic UUID with the verified Supabase
user ID. Confirm the SELECT returns exactly the intended local user before UPDATE;
roll back on zero or unexpected rows. The transaction records a non-financial audit.

```sql
\set verified_auth_subject '00000000-0000-4000-8000-000000000000'
BEGIN;
SELECT id, auth_subject, mfa_required
FROM users WHERE auth_subject = :'verified_auth_subject' FOR UPDATE;
WITH recovered AS (
    UPDATE users SET mfa_required = false, updated_at = CURRENT_TIMESTAMP
    WHERE auth_subject = :'verified_auth_subject' AND mfa_required = true
    RETURNING id
)
INSERT INTO audit_events (id, user_id, event_type, resource_type, metadata_json)
SELECT gen_random_uuid(), id, 'account.mfa_policy_updated', 'user',
       '{"required": false, "operator_recovery": true}'::jsonb
FROM recovered;
COMMIT;
```

Then have the user sign in and verify a replacement authenticator to restore the
flag. The app has no recovery secret database or impersonation endpoint. Never ask
for a QR code, secret, password or live one-time code in a support ticket.
Provider-account deletion remains separate; see [account-data.md](account-data.md).
