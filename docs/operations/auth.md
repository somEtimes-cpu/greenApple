# Auth on the private hostname (PEI-092)

Tailscale grants network access; Supabase password sign-in and backend JWT/ledger
checks still control application access. There is no local/offline auth fallback.

In the Supabase project dashboard, Authentication → URL Configuration:

- Set **Site URL** to `https://<host>.<tailnet>.ts.net` using the URL from
  `tailscale serve status`.
- Set the redirect allowlist to that exact origin and
  `https://<host>.<tailnet>.ts.net/login`. Avoid `**`, broad tailnet wildcards,
  production localhost entries, or unowned hosts. Remove obsolete production
  entries. Local development belongs to a separate project/configuration.

The current app calls `signInWithPassword` and refreshes through Supabase JS;
`detectSessionInUrl` is false. **Password login, refresh and logout do not use a
redirect URL or OAuth callback.** Navigation to `/` after login is app navigation.
The allowlist alone does not implement OAuth, magic-link, invite acceptance or
password recovery. `/auth/callback` and `/reset-password` do not exist here.

Supabase confirmation/recovery/invite emails and OAuth flows use redirect settings
when enabled. For password sign-in, provision a confirmed smoke user with a
password through an administrator; disable open signup unless explicitly intended.
Do not send users a password-reset link pointing at this app: there is currently
no recovery UI to consume it and update the password. If a separately approved
recovery client is used, allowlist **its exact HTTPS recovery URL**, set its
`redirectTo`/`emailRedirectTo`, and review Authentication → Email Templates.
Keep Supabase's verification URL/token placeholders intact; ensure the destination
uses the intended `{{ .RedirectTo }}` (or intentional `{{ .SiteURL }}` default),
not a hardcoded old hostname. Test the full email verification/recovery path in
that client before enabling it. Browser email-link destinations on `.ts.net`
require Tailscale on the device. This ticket adds no recovery client.

Configure the XPS protected runtime file locally per [xps-deploy.md](xps-deploy.md):

| Setting | Value |
| --- | --- |
| `NEXT_PUBLIC_SUPABASE_URL` | `https://<project-ref>.supabase.co` (IdP, not app hostname) |
| `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | Browser-safe `sb_publishable_…` only |
| `AUTH_PROVIDER` | `supabase` |
| `AUTH_ISSUER` | `https://<project-ref>.supabase.co/auth/v1` |
| `AUTH_JWKS_URL` | Same issuer plus `/.well-known/jwks.json` |
| `AUTH_AUDIENCE` | `authenticated` |
| `AUTH_ALLOWED_ALGORITHMS` | `ES256,RS256`; configure asymmetric signing keys |

Never substitute a service-role/secret key, disable signature checking, or trust
Tailscale identity headers as application identity. Backend AuthSettings already
rejects HTTP issuer/JWKS values at startup, including loopback. Startup emits
`Invalid authentication configuration` without echoing configuration. Unit tests
use HTTPS synthetic URLs and an injected transport; there is no env bypass.

Frontend production build/config startup now rejects any non-HTTPS provider URL
with `auth_configuration_requires_https`. Development/test still accept loopback
HTTP, and HTTPS synthetic test origins work for production builds. `next.config.ts`,
the SDK and CSP use the same validator. NEXT_PUBLIC values are baked into the
image: rebuild with `make prod-build`, using a new approved image tag, then
`make prod-up`; changing runtime variables alone cannot replace browser settings.
Standalone images must be rebuilt, not patched with an alternate runtime URL.
CSP permits only the configured IdP origin and the application's same-origin API;
no CSP wildcard or auth bypass is added.

A failed login or an expired session during an IdP outage shows “Sign-in is
temporarily unavailable. Please retry.”, hides ledger content and blocks API work.
SECURITY §12 / ADR-0004 intentionally retain a still-unexpired session during a
proactive refresh failure: the backend must still verify its JWT and membership.
This is existing policy, not an outage bypass. The app does not probe the IdP on
every ledger request. Verify failure from a signed-out/expired-session browser by
blocking the IdP with browser DevTools, then unblock and retry; do not disable auth.

Operator acceptance: valid login on the private HTTPS hostname, invalid password
rejected, signed-out API requests denied, unavailable login never opens ledger
content, and successful refresh after reconnection. Run the dedicated smoke suite.
References for operator verification (no live calls made by this task):
[redirect URLs](https://supabase.com/docs/guides/auth/redirect-urls),
[password auth](https://supabase.com/docs/guides/auth/passwords),
[email templates](https://supabase.com/docs/guides/auth/auth-email-templates).

## Authentication operations and signup policy

JWT verification and current ledger membership remain mandatory in every mode.
The identity provider owns credentials and MFA; PEI does not store passwords.
See [DEPLOYMENT §8](../../DEPLOYMENT.md#8-authentication-on-private-xps).

### Signup and invite policy (PEI-103)

Default chosen by supervisor; user confirmation pending. The backend defaults to
`SIGNUP_POLICY=invite_only`. An empty `SIGNUP_ALLOWLIST` intentionally blocks all
authenticated accounts, including previously provisioned users. Health checks stay
available. Invalid policy names or malformed list entries stop API startup with
`Invalid signup configuration`; values are never included in that error.

| Policy / identity | Result |
| --- | --- |
| `invite_only`, subject listed | Access allowed; `/api/v1/me` provisions if needed |
| `invite_only`, email listed and top-level `email_verified` is boolean `true` | Same |
| `invite_only`, absent/unverified/unlisted email and unlisted subject | `403 not_invited`; no provisioning or data access |
| `public` | Previous behavior: any otherwise valid authenticated identity may provision; ledger authorization still applies |

Supply the two backend-only settings through the process environment or your
secret-managed Compose env file. Do not commit actual invitees or expose the list
in `NEXT_PUBLIC_*`, logs, rendered Compose output, or frontend builds. The production
Compose backend forwards both settings; no additional service is required.

`SIGNUP_ALLOWLIST` is comma-separated. Whitespace around entries is ignored.
Email entries use ordinary ASCII dot-atom syntax with a dotted domain; matching
ignores case and also requires an ASCII token email. Wildcards, display names,
empty entries/trailing commas, quoted or
internationalized addresses are rejected. Use a subject entry for identities whose
email address cannot be represented. Each `sub:<idp-subject>` has a nonempty,
case-sensitive opaque subject (up to 255 visible ASCII characters, no spaces or
commas). Duplicate entries are harmless.

### Add people

1. In Supabase Dashboard → Authentication, disable **Allow new users to sign up**
   in the sign-in/signup settings. Keep anonymous sign-ins disabled. This is
   defence in depth; the backend allowlist is independently enforced.
2. Use the provider's operator invitation/account-creation flow. Obtain the user's
   provider subject from its trusted admin UI and add a `sub:` entry, or add their
   email only if the provider emits a trustworthy top-level verification claim.
3. Restart/replace **all API processes** with the updated environment. With Compose,
   recreate the backend using your existing secret-managed `--env-file`; a plain
   container restart does not pick up changed environment values. No migration is needed.
4. Have the user sign out and back in. `/api/v1/me` creates the local User, Personal
   ledger, owner membership and default categories atomically when needed.

Only signed top-level `email` and literal boolean `email_verified: true` qualify
for email admission. A missing/false/string/numeric verification claim is denied
unless the subject is listed. `user_metadata.email_verified` is user-editable and
is **never trusted**. Existing repository Supabase token fixtures omit the
top-level verification claim, so subject invites are the reliable default.
This ticket makes no claim about a live project's token shape and makes no live
provider/admin calls. A top-level verification claim added by a custom auth hook
must come from provider-controlled verification state, never copied user metadata.

### Remove people

Remove every matching email and subject entry, then replace all API processes and
drain old instances before claiming revocation. Policy sets are parsed once at
startup and checked on **every authenticated request**; no JWT expiry wait or
per-user decision-cache expiry is needed after replacement. Changing only the file
does not affect already running processes. A token containing an older verified
email remains valid until expiry, so remove that address too when revoking access.

Removal blocks `/me` and data read/write/delete/download routes without deleting
users, memberships, ledgers, evidence or financial records. Previously authorized
in-flight work and already issued short-lived evidence URLs can finish/expire.
This is admission revocation, not account deletion or cancellation of queued jobs.
Re-adding the person restores access to their existing data.

Denials emit `signup_access_denied` with a SHA-256 hash of issuer plus subject,
never email, raw subject or token. Hashes are correlatable identifiers; protect
log access. These diagnostics are not a durable audit outbox. The frontend hides
private content and shows “This app is invite-only” with sign-out and no retry
loop. Re-entry after a new invite requires sign-out/sign-in or document reload.

### Switch to public later / rollback

After the operator has completed SECURITY.md §23 and deliberately approved public
admission, set `SIGNUP_POLICY=public` and replace all API processes. If provider
self-signup is desired, also re-enable the Supabase signup setting; PEI's UI still
only signs in existing accounts. Existing MFA and PEI-100 rate limits remain in
place, including `/me`'s per-IP admission limit and authenticated write limits.
Do not disable them as part of this switch. Malformed allowlists still fail startup
in public mode; clear an unused list rather than leaving invalid entries.

Both directions are reversible configuration changes with no data migration.
Deploy the frontend and API together; old APIs do not enforce the new gate and
old frontends show a generic error. Prefer configuration rollback to `public` over
rolling back code. See [ADR 0031](../adr/0031-invite-only-signup.md).
