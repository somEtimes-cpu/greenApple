# PEI-103 signup policy design

Default chosen by supervisor; user confirmation pending.

- Startup parses `SIGNUP_POLICY` (`invite_only` default, or `public`) and
  comma-separated `SIGNUP_ALLOWLIST` into immutable process-local sets.
- Empty allowlist denies everyone in invite-only mode; malformed entries stop startup.
- Email matching ignores case and requires signed top-level `email_verified: true`.
  Missing claims and user-editable `user_metadata` never establish verification.
- `sub:<idp-subject>` matches the verified opaque subject exactly; it is the
  supported invitation mechanism when the provider omits verified-email claims.
- The shared auth dependency checks policy after JWT verification on every request,
  before provisioning, membership lookup, tenant IO or authenticated rate admission.
- Denial is no-store `403 not_invited`, with only a subject hash in a safe log;
  no local user, ledger, membership or default-category rows are created.
- Existing users are subject to the same gate. Removal preserves all stored data.
- Membership authorization, JWT verification, MFA and rate limits remain in force.
- Frontend bootstrap and data denials enter a stable invite-only screen, cancel
  pending work and hide private children. Sign-out remains available; no retry loop.
- Operators supply configuration via environment/secret-managed env file and
  replace all API processes after changes; no hot reload or per-user cache exists.
- Rollout drains old instances before claiming enforcement; rollback changes config
  to `public` and restarts all APIs. Neither direction migrates or deletes data.
- Scope: auth settings/identity/dependency, session/error/view, shared test setup,
  policy/JWT/PostgreSQL/frontend tests, mocked desktop/mobile spec, operator docs.
- Proof: malformed config startup, real signed synthetic JWT admission/denial,
  zero-row denial, removal/reinstatement, public compatibility, stable blocked UI.
- No provider/admin calls, invitation service, schema migration or browser run.
