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
