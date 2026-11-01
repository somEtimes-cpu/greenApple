# ADR 0031 — Invite-only signup and access

Status: default chosen by supervisor; user confirmation pending (PEI-103).

V1 defaults to invite-only through an operator-managed allowlist. Public provider
account creation alone must not provision a local account or grant data access.
`SIGNUP_POLICY=public` explicitly restores the previous admission behavior.

The gate belongs to the shared authenticated-request dependency, after signature,
issuer, audience, expiration, role and anonymous-user checks. Both new and existing
users must match a configured subject or a verified email. Membership checks still
determine ledger access; email is not a local user identity or ledger authority
(SECURITY.md §3). This adds admission policy to ADR-0002 without changing atomic
provisioning or its scope.

Email entries are case-insensitive. Subjects remain exact opaque identifiers,
consistent with existing JWT verification and `users.auth_subject` mapping.
Only literal `true` in the signed top-level `email_verified` claim enables email
matching. Existing synthetic Supabase fixtures omit that claim; their
`user_metadata` is profile data, not proof. Operators should use subject entries
when their provider does not emit a trustworthy top-level verification claim.
No live provider shape was inspected for this ticket.

Allowlist parsing happens once at startup; each request uses immutable set lookup.
Invalid policy/entries fail startup with sanitized errors. An empty list is valid
and denies everyone. Operators restart/replace every API process after changes.
Removal blocks subsequent authenticated requests without deleting any data;
in-flight operations already authorized and previously issued short-lived evidence
URLs are not retroactively revoked. Drain old processes before claiming revocation.

Supabase public signups should also be disabled as defence in depth. Backend
policy is independently authoritative. MFA and request limits are unchanged.
The frontend displays a stable invite-only state and sign-out action on denial.

Forward deployment requires configuration plus coordinated API/frontend rollout;
older APIs do not enforce this gate, and older frontends show a generic error.
Rollback to `public` plus API restart restores admission with no migration,
backfill, deletion or reprovisioning. There is no per-user decision cache to evict.
Privacy-safe hashed-subject diagnostics are logs, not a durable audit outbox.

See [design](../specs/2026-10-31-pei-103-signup-policy.md) and
[operator instructions](../operations/auth.md).
