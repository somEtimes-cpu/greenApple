# Frontend session boundary (PEI-015)

## Configuration

Next loads local configuration from **`frontend/.env.local`**, not the repository
root. The root `.env.example` records names only. Installation needs no auth
configuration; Next development, type generation and production builds require:

| Name | Purpose |
|---|---|
| `NEXT_PUBLIC_SUPABASE_URL` | Project origin, HTTPS in production; loopback HTTP only in development/test. Must match the backend's configured issuer project. |
| `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | Browser-safe `sb_publishable_…` key, never an admin/service-role/secret key or legacy JWT fallback. |
| `PEI_BACKEND_ORIGIN` | Fixed server-only upstream origin. No credentials, path, query or fragment. |

`NEXT_PUBLIC_*` settings are embedded at build time. Build separately for each
environment; changing container variables after the build does not change browser
configuration. Invalid/missing settings fail with fixed sanitized messages.
Never copy signing keys, database URLs or backend secrets into public variables.

Local development uses `http://127.0.0.1:8000` as the backend origin. On XPS, the
browser uses the private HTTPS application hostname, not localhost or a Docker
service name; the server may forward to `http://backend:8000` or a private IP.
Upstream HTTP is limited to loopback, that internal service name, RFC1918 IPv4
and unique-local IPv6. Other upstreams require HTTPS. Cloud deployment retains
the same-origin browser contract. Infrastructure rollout remains a later ticket.
Supabase still needs to be reachable from the browser; local application hosting
does not make the external identity provider offline-capable.

## Sign-in and private data

Only existing-account email/password sign-in is implemented. No sign-up, reset,
OAuth callback, provider administration or financial-resource UI is included.
Passwords go only to the provider SDK and are cleared after submission completes.

The pinned Supabase SDK owns credential persistence, rotation and native tab
synchronization. The approved, project-scoped SDK localStorage exception is
documented in [ADR 0004](../adr/0004-pei-015-browser-session-storage.md). This is
not HttpOnly isolation: same-origin malicious JavaScript can steal credentials.
CSP, escaped React text and no third-party analytics reduce risk, not eliminate it.
Application code does not decode JWTs, read SDK storage keys, distribute tokens
through React state, or persist `/me` data.

One root coordinator restores the provider session and bootstraps `/api/v1/me`.
The shell appears only after the current bootstrap validates that response.
Ledger names and roles are ordered display metadata, not frontend authority or
an active-ledger selection. FastAPI verifies signatures and stored memberships.

Session generation changes on session replacement, logout and document
restoration; credential revision changes on token rotation. Pending requests are
bound to both. Same-session rotation does not clear established account data or
remount its shell. A failed proactive refresh preserves that data **only while
a current credential is usable**. Otherwise the recovery screen hides private
data while retaining a provider session not definitively invalidated. Definitive
session loss returns to sign-in. Recovery is explicit, bounded and never polls.

Only bootstrap can refresh/retry once after a current `401 invalid_token`.
Generic reads and mutations are never automatically replayed. API calls have a
20-second UI deadline including credential acquisition. Indeterminate explicit
provider mutations stay gated until they settle or a document reload establishes
a new lifetime.

## Logout and request usage

Logout synchronously hides private state and writes the non-secret, project-bound
`{revision, blocked}` barrier before calling SDK local sign-out. Tabs read/listen
to that denial barrier. Startup probes storage using a separate disposable key;
restoration never rewrites the denial. Only a newer, explicit successful sign-in
may acknowledge its unchanged captured revision in a separate non-secret
`:reopen` record. Login never overwrites the denial, so an acknowledgement of an
older revision cannot erase or reopen a concurrent newer logout. Readers reject
inconsistent observations and login rechecks before bootstrap. Failed provider
cleanup cannot silently restore the old session on reload. Failed storage writes fail closed locally and
show a cleanup limitation; durable cross-tab/restart denial cannot be claimed
when browser storage is unavailable. This is local application logout, not
provider-wide revocation or a guarantee against already authorized server work.

Future approved resource components use `useAuth().request({path, schema, …})`,
not the SDK or `requestApi`'s private wiring directly. Paths must stay under
`/api/v1/`; the wrapper obtains the current credential, attaches exact Bearer,
omits cookies, rejects redirects and validates JSON with the supplied schema.
It accepts no token, identity, role, headers or ownership override. Callers ignore
`ApiFailure("cancelled")`; other failures contain fixed safe categories, never
provider payloads. `/me` is no-store; other success caching belongs to each
resource contract. No product-resource request is introduced by PEI-015.

## Transport, rendering and tests

Next rewrites only `/api/v1/:path*` to the configured origin. It adds no identity
headers and performs no authentication or cookie session handling. Backend
statuses, no-store, Retry-After and Bearer challenges must survive forwarding.
No backend CORS change is needed for this same-origin path.

The security-only Next proxy adds a fresh script/style nonce and restricted CSP
to `/` and `/login`. Both pages render dynamically so their framework scripts
receive the request nonce. Server HTML/RSC stays neutral; this is not SSR auth.
These HTML pages cannot use ordinary static/CDN caching. Development-only eval
and WebSocket allowances are absent from production. See [Next's CSP
guide](https://nextjs.org/docs/app/guides/content-security-policy).

For deterministic build/browser validation, export synthetic public settings:

```sh
export NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co
export NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only
export PEI_BACKEND_ORIGIN=http://127.0.0.1:8103
make check-frontend
pnpm --filter frontend exec playwright install chromium
pnpm --filter frontend test:e2e
```

Browser tests use the installed SDK and intercept provider HTTP, not application
state or authentication dependencies. Normal tests/CI never contact Supabase.
Trace, video, screenshots, HAR, storage-state files, HTML reports, raw console/
request dumps and payload-bearing failure output are disabled. The pinned runner
also suppresses page snapshots and uses public `preserveOutput: "never"` to remove
per-test artifacts after worker teardown, including asynchronous callback and
teardown failures. The shared error sanitizer is best-effort diagnostics, not the
artifact boundary. Explicit acceptance inspects generated files, permits only
strict payload-free native `.last-run.json` metadata, and deletes its owner-only
temporary output directory in `finally`, even on child or API teardown failure.
Deliberately failing synchronous/callback/teardown controls verify both console
and files without converting failures to passes. Changing Playwright requires
rechecking failure-artifact behavior. Assertions
compare sensitive values as booleans, never print them as expected/actual values.
Retain only sanitized counts and source locations. Never use real accounts or
receipts in normal CI fixtures.

Production browser tests cover desktop/mobile, accessible controls, neutral
server rendering, nonce execution, the actual forwarding boundary and SDK races.
Authoritative acceptance also requires these separate invocations, each with
`PEI_TEST_DATABASE_URL` pointing to a different fresh, guarded local `pei_*_test`
database:

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests -q
# Set PEI_TEST_DATABASE_URL to the second fresh database before this command.
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_session_e2e.py -q
```

Do not combine the directory and explicit file arguments: pinned pytest selects
only the explicit file in that combination. The directory run is the complete
backend regression, including SQLite smoke and PostgreSQL constraints/timeouts.
The explicit entry point also runs the six deliberately failing privacy controls
(three failure paths in both viewports); their parent assertion passes only when
the child fails as intended without retaining private output/artifacts. Its real
backend flow owns a loopback FastAPI server, locally signed synthetic
JWTs, mocked JWKS transport, production Next build, desktop/mobile browsers and a
component role-tampering probe. It has no identity dependency overrides. It fails
when PostgreSQL, frontend tools or browsers are absent, never substitutes a skip.
Its token fixture stays in test-owned temporary storage, is owner-only on POSIX,
and is deleted in `finally`; committed graphs use exact scenario cleanup. The
POSIX runner tags each command with a unique, test-only inherited ownership marker;
it cleans ordinary and detached descendants before fixture/graph cleanup on
success, failure, timeout or interruption. Native process-table inspection is
captured privately, never logged. Shutdown is graceful first, then bounded force;
only matching owners are signaled. Interruption propagates, and timeout/launch
failures have fixed payload-free errors without exception chaining. Tests cover
uncooperative descendants and preserve an unrelated process.
The test rebuilds Next for its temporary upstream, so rebuild with ordinary settings
before subsequently running the ordinary browser suite or starting the frontend.

See [sanitized PEI-015 evidence](../validation/pei-015.md).
Live-provider validation requires a separately supplied non-production account;
synthetic acceptance must not be described as a live Supabase test.
