# PEI-015 — Frontend Login and Session Integration

Status: Approved with the session-generation/credential-revision amendment in §6 and refresh-failure clarification in §9.
Date: 2026-10-02.
Baseline: accepted PEI-014 at `6ad6c979442adffb0b48c50a05775b5e56abcfab`.
Deliverable: approved design and implementation plan. Implementation of Tasks 1–5 is authorized after recording the required clarification, now recorded in §9.

## 1. Goal, scope, and authority

Connect provider authentication to the accepted backend boundary:

```text
browser sign-in → provider-managed session → current bearer token
    → GET /api/v1/me → independently verified identity
    → local user and memberships → authenticated placeholder shell
```

The central invariant is: **only work owned by the current session generation,
credential revision, and bootstrap attempt may install authenticated application
data. Established MeResponse belongs to the session generation; ordinary token
refresh preserves it and the authenticated shell.** Logout,
account replacement, and disposal invalidate old work before awaiting anything.
Cancellation helps release resources; ownership checks establish correctness.

PEI-015 includes login, provider session lifecycle, the frontend API boundary,
`/me` bootstrap, route presentation guards, logout, a minimal shell, and tests.
It adds no financial product UI/API, ledger management/invitations, backend
identity or authorization redesign, migrations, persistent audit events, or
PEI-016+ behavior. No Supabase database or storage access is introduced.

Authority: [AGENTS.md](../../../AGENTS.md),
[CODEX_START_HERE.md](../../../CODEX_START_HERE.md),
[DESIGN.md](../../../DESIGN.md) §§29, 38, 56,
[V1_ENGINEERING_SPEC.md](../../../V1_ENGINEERING_SPEC.md) §§2, 11, 24–25, 32–34,
[SECURITY.md](../../../SECURITY.md) §§2–6, 12–13, 19,
[DEPLOYMENT.md](../../../DEPLOYMENT.md) §§1–3, 8, and
[IMPLEMENTATION_PLAN.md](../../../IMPLEMENTATION_PLAN.md), PEI-015.

Reviewed foundations:

- PEI-010 [design](2026-09-28-pei-010-user-ledger-membership-design.md) and
  [plan](../plans/2026-09-28-pei-010-user-ledger-membership.md).
- PEI-011 [design](2026-09-28-pei-011-external-jwt-verifier-design.md) and
  [implemented plan/verification](../plans/2026-09-29-pei-011-external-jwt-verifier.md).
- PEI-012 [design](2026-09-30-pei-012-me-provisioning-design.md),
  [plan](../plans/2026-09-30-pei-012-me-provisioning.md), and
  [validation](../../validation/pei-012.md).
- PEI-013 [design](2026-09-30-pei-013-ledger-authorization-design.md),
  [plan](../plans/2026-09-30-pei-013-ledger-authorization.md), and
  [validation](../../validation/pei-013.md).
- PEI-014 [design](2026-10-01-pei-014-cross-tenant-authorization-test-harness-design.md),
  [plan](../plans/2026-10-01-pei-014-cross-tenant-authorization-test-harness.md),
  [corrected validation](../../validation/pei-014.md), and
  [tenant isolation guide](../../testing/tenant-isolation.md).
- [ADR 0002](../../adr/0002-pei-012-provisioning-scope.md) and
  [ADR 0003](../../adr/0003-pei-013-authorization-diagnostics.md).

There are no separate PEI-010/011 validation files in this checkout; their plans,
tests, and history supply the available evidence. The PEI-014 record still says
renewed acceptance was pending when written; the user's present acceptance of
`6ad6c97` supersedes that historical status. This design does not claim new test
runs. Local `main` was fast-forwarded to that exact accepted commit for this task;
the design is separate on `pei-015-frontend-session-design`.

## 2. Existing frontend baseline

| Area | Actual baseline |
|---|---|
| Runtime | Next.js 16.3.6, React/React DOM 19.3.0; App Router, strict TypeScript 5.9.3, Tailwind 4.3.3. |
| Routes | Only `frontend/app/page.tsx` at `/`, a static development notice. No `/login`, callback, dashboard, or protected routes. |
| Components | `app/layout.tsx` and the page are server components by default. The layout imports CSS and supplies metadata, language, and body; there are no client providers. |
| API/session utilities | None. No auth client, API client, `/me` schema, query cache, session state, route guard, or logout implementation. |
| Configuration | No Next config, API rewrite, frontend env schema, or NEXT_PUBLIC settings. Root `.env.example` contains backend/infrastructure names only. README currently says the frontend needs no auth config. |
| Installed packages | No Supabase/browser auth package, `@supabase/ssr`, Zod, React Hook Form, or TanStack Query. The latter three appear in the engineering spec, not the installed baseline. |
| Unit/component tests | Vitest 4.1.11, jsdom, Testing Library; one home-page test. |
| Browser tests | Playwright 1.63.0; Chromium desktop and Pixel 7 viewport, production build on loopback port 3103, zero retries. One static shell smoke test; failure traces currently retained. |
| Backend transport | FastAPI has `/api/v1/me` and `/health/live` plus docs. No CORSMiddleware or same-origin forwarding exists. |
| Deployment | The deployment spec prefers one origin with `/api` behind a reverse proxy. That application proxy is not implemented by the infrastructure baseline. |

Do not claim an existing authenticated shell, OAuth callback, cookie session,
provider account, backend CORS policy, or reverse proxy is ready to use.

The approved implementation plan must upgrade Next.js from 16.3.6 to the current
patched 16.3.x security release, 16.3.8 as verified on 2026-10-02. Include the
matching Next ESLint configuration and necessary Next transitive changes only;
do not bundle unrelated dependency upgrades. Verify the existing frontend before
adding auth and the completed flow afterward. See the
[16.3.8 security release](https://github.com/vercel/next.js/releases/tag/v16.3.8).

## 3. Identity and sign-in method

Supabase Auth is the specified V1 provider. `SECURITY.md` §2 permits Google OAuth
and email/password or passwordless email if configured. It does **not** select
one required initial method or require all of them. No configured live provider
project or enabled method was established by reading this repository.

**Approved: email/password sign-in for existing provider accounts only.**
It exercises the complete session boundary without a redirect flow.
Supabase receives credentials through its supported sign-in API; FastAPI never
receives passwords. Existing-account setup remains provider administration, not
an application signup/invitation API. No signup, password reset, anonymous/phone
auth, magic links, or Google/GitHub buttons are included. Supabase documents the
[password flow](https://supabase.com/docs/guides/auth/passwords).

Google is already an allowed option, but selecting it would require a separately
reviewed PKCE/callback/redirect allowlist section before implementation. The
engineering spec's `/auth/callback` route is reserved for a selected redirect
flow; do not implement an unused callback that accepts URL credentials.

Keep the mechanism separate from session coordination. A small Supabase adapter
owns provider calls; the bootstrap controller needs session-change notifications,
current credentials, and logout. Changing the sign-in mechanism must not change
local user mapping or membership semantics. Do not build a provider plugin system.

Only FastAPI verifies the bearer token for application identity. Browser provider
user metadata and decoded JWTs cannot select a local user or authorize anything.
Do not parse JWT payloads in application code. Provider-supplied user information
may help invalidate a browser session observation; agreement is never proof of
identity. The UI displays only validated `/me` metadata after bootstrap succeeds.

## 4. Session architecture and the storage decision

| Approach | Assessment |
|---|---|
| Browser-managed provider session; client API calls | Recommended architecture: matches bearer-based FastAPI, mobile application use, and no authenticated SEO requirement. The browser obtains credentials; Next renders no private server data. Persistent storage needs the explicit security decision below. |
| Provider cookie session via `@supabase/ssr` | Viable alternative if server rendering needs identity. Adds browser/server clients, cookie refresh propagation, and server response-cache obligations. Provider browser access still matters; cookies do not automatically make refresh tokens HttpOnly. |
| Server-only HttpOnly session/BFF | Stronger separation from browser-readable credentials, but changes the requested browser-owned bearer architecture and introduces server session/CSRF/token-forwarding responsibilities. Requires a separate architecture decision. |
| Memory-only browser session | Avoids persistent credentials, but cannot meet restore-after-reload/restart and shared-tab persistence expectations. Do not silently choose this fallback. |

Supabase's standard browser client persists its session in localStorage when
`persistSession` is enabled. Server-readable provider sessions use cookies
instead. These are provider mechanisms, not evidence that either storage medium
is safe from same-origin XSS. See
[client initialization](https://supabase.com/docs/reference/javascript/initializing)
and the [SSR guidance](https://supabase.com/docs/guides/auth/server-side/advanced-guide).

**Approved narrow exception:** `SECURITY.md` §12 says, “Do not store long-lived secrets in
`localStorage`.” A persistent provider refresh token is a long-lived credential;
the separate instruction to prefer provider machinery does not override that
prohibition. The user explicitly approved the following exception; record it in
an ADR and link the clarification from SECURITY.md during implementation.

**Approved ADR scope**, accepting the documented XSS tradeoff:

> Permit only the selected provider SDK's own browser session persistence,
> including its access/refresh credentials, in its project-scoped localStorage
> entry. PEI application code must not copy those tokens into domain storage,
> implement token rotation/storage crypto, or persist `/me`, memberships, or
> application permissions. The exception requires the session-race, privacy,
> logout, and browser-security controls in this design.

Approval covers only this SDK-owned persistence. All other long-lived-secret
storage remains prohibited. Do not claim HttpOnly protection for tokens the
browser reads.

Under the approved option, one browser Supabase client uses supported
persistence and auto-refresh, with URL session detection disabled for password
login. Tokens live in SDK storage/memory and transiently in the adapter/API fetch
closure. They never enter React context, reducer payloads, component props,
rendered markup, URLs, analytics, domain caches, errors, or application logs.
The SDK necessarily reads/writes its refresh token; only its public API does so.

Use provider synchronization and refresh machinery. No application refresh timer,
JWT parser, refresh-token rotation algorithm, custom cookie encryption, or
credential BroadcastChannel. Install and pin a supported SDK version during
authorized implementation and verify its exact session/race behavior; no SDK is
currently installed. Moving upstream source is not a version-pinned guarantee.

## 5. Frontend ownership and state model

Use one small client AuthProvider/coordinator at the stable root layout boundary.
React context exposes a discriminated state union and actions, **not Session or
tokens**. The root layout can remain a server component wrapping that client
provider. Zod validates boundary payloads; use the specified React Hook Form for
the password form. Do not add Redux, Zustand, or TanStack Query for this single
bootstrap document; introduce server-resource caching only when useful later.

| State | Meaning and allowed presentation |
|---|---|
| `initializing` | Provider/storage configuration and initial session unresolved; neutral loading shell only. |
| `unauthenticated` | No usable session, or local sign-out barrier active; login, possibly a fixed expired/sign-out notice. |
| `authenticating` | One current explicit sign-in operation; disabled submit, no private data. |
| `bootstrapping` | A current provider credential exists; current `/me` or its one recovery attempt is pending. |
| `authenticated` | Validated MeResponse owned by the current generation; only this state carries local user/membership data. |
| `temporarily_unavailable` | Provider/network/backend unavailable; sanitized reason, owned retry action. Retain provider session where it remains valid, but expose no old private shell. |
| `provisioning_conflict` | Current `/me` returned 409; stable explanation, explicit retry/sign-out, no polling or automatic repair. |
| `auth_error` | Terminal login/bootstrap authentication or contract/config error; safe explanation and appropriate explicit recovery. No private data. |

Derive loading, submit-disabled, and “has authenticated content” from the tag;
do not store contradictory booleans. An ephemeral pending logout operation
disables duplicate logout/sign-in actions but does not retain authenticated data.
Bad public configuration produces a stable configuration error before SDK/API
work, not a fake unauthenticated session that repeatedly retries initialization.

Typical transitions:

```text
initializing → unauthenticated | bootstrapping | temporarily_unavailable | auth_error
unauthenticated → authenticating → bootstrapping | unauthenticated | temporarily_unavailable
bootstrapping → authenticated | temporarily_unavailable | provisioning_conflict | auth_error
authenticated → authenticated on ordinary same-session token refresh (retain MeResponse)
bootstrapping → bootstrapping on credential revision (supersede the old attempt)
retryable state → bootstrapping only through its current owned retry
any state → unauthenticated on sign-out/terminal session loss
any live session → new generation + bootstrapping on session replacement
```

The final transition is subject to recovery gates: a terminal authentication
error, provisioning conflict, or explicit outage-retry screen does not retry
itself merely because tokens refresh. Such events still invalidate old work and
update the private credential observation; a current explicit Retry/sign-in
action starts recovery. A logout barrier always takes precedence. This prevents
the general session-change rule from defeating bounded retry or stable errors.

Invalid-credentials feedback can be a fixed reason on `unauthenticated`; it need
not be a second stored authentication truth. A network refresh failure is
temporary; definitive invalid/revoked refresh credentials or no session require
unauthenticated state. An outage alone must not destroy a valid provider session.

Separate ownership explicitly:

- Provider SDK: credential/session persistence and refresh.
- Coordinator: session generation, credential revision, pending operations,
  validated current `/me`.
- Active ledger: separate future UI selection, not an authorization capability.
- Resource cache: absent in PEI-015; future caches must be partitioned and cleared
  on session changes and must apply the same response-ownership rule.

## 6. Session generations and stale async work

Maintain a coordinator lifetime identity, monotonically advancing session
generation, credential revision, and bootstrap attempt ID. These are ephemeral
operation ownership, not credentials or backend permission state.

Advance session generation for explicit sign-in/session restoration ownership,
logout intent, observed sign-out/session loss, account replacement/provider-
principal change, or coordinator lifetime replacement. A same-principal explicit
new sign-in still establishes new ownership. Repeated SDK SIGNED_IN confirmations
are not new explicit sign-in intents. No JWT parsing is used to classify events.

Advance credential revision when the opaque access token changes within that
session, including ordinary TOKEN_REFRESHED events. Successful same-session refresh never advances
session generation, clears an established MeResponse, blanks the shell, or
triggers an unnecessary `/me`. Duplicate observations of the same credential do
not advance revision. Compare credentials only inside the adapter; never log,
serialize, hash into cache keys, or expose the comparison value.

On session-generation advancement: clear MeResponse and any future active selection/resource cache,
invalidate retry callbacks, abort old fetches, and publish a neutral state before
awaiting provider/network work. A disposed lifetime cannot later become current,
even if a React Strict Mode remount starts its counters at the same number.

On credential-revision advancement: invalidate/abort affected in-flight work.
If initial bootstrap is pending, start one replacement attempt under the current
revision, retaining its logical recovery budget. If already authenticated, keep
MeResponse owned by `(lifetime, generation)` and render it continuously; only
pending credential-bound work becomes stale. Generic API work is not replayed
automatically. Stable conflict/error/outage screens still require explicit retry.

Each bootstrap captures `(lifetime, generation, credentialRevision, attemptId)`.
Success, error,
refresh completion, retry timer, and redirect callbacks all check that ownership
and the sign-out barrier **before changing state**. The reducer/update boundary
checks again; an already-queued stale state update cannot repopulate cleared data.
Views render established private data only when its lifetime/session generation
is current; they must not compare its old credential revision. Children never
copy `/me` into independently retained local state.

Auth event handling is synchronous and short: record observation/invalidation,
then schedule reconciliation outside the callback. Do not await SDK calls or
fetch `/me` inside `onAuthStateChange`. Supabase documents session events and
SDK refresh/callback reentrancy hazards; using a deferred callback avoids relying
on a particular version's locking behavior.
[Auth events](https://supabase.com/docs/reference/javascript/auth-onauthstatechange)

Subscribe before initial restoration. An initial `getSession()` result is tagged
with the observation revision at its start. If any later auth event was observed,
discard that result and reconcile current SDK state; a late INITIAL_SESSION or
initial-read completion cannot overwrite a later SIGNED_OUT. Events are signals
to reconcile, not authority to directly populate user data.

Only the coordinator starts `/me`; login completion, event callbacks, guards, and
components must not each fetch it. Identical triggers join the current attempt.
An explicit retry supersedes it with a new attempt ID and aborts it. Component
unmount cancels its operations; provider disposal removes subscriptions and
invalidates the lifetime. Shared root-provider work need not be restarted on
ordinary navigation, but route-local callbacks must be detached on unmount.

Before accepting a response, reconcile that its captured credential is still the
SDK's current credential outside the auth callback, then perform the synchronous
owner/barrier check. This catches cross-tab storage changes whose notifications
have not yet been processed. A refreshed/replaced credential discards the old
response. Schedule a replacement only for an eligible pending bootstrap; do not
clear or refetch an already authenticated shell just because a token refreshed.
It does not authorize from provider metadata.

Required race outcomes:

| Ordering | Required outcome |
|---|---|
| A `/me` pending → logout → A success/error | Drop A's result entirely; stay signed out. |
| A pending → B session current → A result | Drop A; only B's own verified `/me` can supply B's shell. |
| A session replaced by another A session → old result | Drop old generation even though account IDs happen to match. |
| Attempt 1 → explicit attempt 2 → result 1 arrives last | Only attempt 2 can commit. |
| Credential refresh → old-token 401 arrives | Old error cannot clear the new session or trigger its own retry/sign-out. |
| Initial bootstrap at revision 1 → refresh to revision 2 → old success | Drop revision 1; only the replacement attempt can establish authenticated state. |
| Authenticated shell → same-session refresh | Keep the same MeResponse and rendered shell; revision advances, generation does not, no extra `/me`. |
| Authenticated shell with pending API work → refresh | Keep the shell, discard stale API results, dispatch subsequent work with the new token. |
| Root disposed/remounted → old callback completes | Old lifetime is inert. |
| Sign-out barrier changes while response parsing waits | Discard after parsing; no authenticated transition. |

No browser scheme can make separate tabs receive events simultaneously. The
guarantee is fail-closed after observing logout/change, plus rechecking shared
barrier/current credentials before issuing requests and committing responses.
It is not instant revocation of an already accepted backend operation.

## 7. Provider lifecycle, logout, and multiple tabs

Restore session through the SDK on reload, then fetch `/me` afresh. Restarting
the browser restores only if provider persistence remains valid and no sign-out
barrier applies. Never restore a cached MeResponse. Supabase's browser refresh
machinery is visibility-aware; recheck on foreground/pageshow rather than trusting
data left in a suspended tab or browser back-forward cache.
[Browser auto-refresh](https://supabase.com/docs/reference/javascript/auth-startautorefresh)

On pagehide, invalidate the local work owner and synchronously hide the private
region before the page is eligible for restoration. A restored page starts with
neutral content until current-session reconciliation and `/me` complete. Test
this separately from ordinary client navigation; do not assume an AbortController
or a React unmount always runs when a browser freezes a page.

Use SDK cross-tab auth notifications for normal login, refresh, and sign-out;
each tab performs its own `/me` bootstrap. Do not transmit MeResponse or roles
through a tab bus. A `SIGNED_IN` confirmation can repeat without a new login;
deduplicate current credentials rather than incrementing/reloading on every event.
No new SIGNED_IN event alone enters `authenticated`.

Logout is local-first:

1. Synchronously record sign-out intent, advance generation, clear private state,
   invalidate redirects/retries, and abort pending requests.
2. Render the unauthenticated presentation immediately and replace to `/login`.
3. Invoke supported `signOut({scope: "local"})`; local means this provider session,
   including tabs sharing it, not all the user's other devices.
4. On success, the SDK removes its session and distributes sign-out. On failure,
   keep the frontend blocked and show a fixed sign-out-cleanup notice with retry.
   Do not restore the old shell to compensate for a failed remote call.

Provider logout revokes refresh capability as applicable; it does not retroactively
revoke every issued JWT before expiry. FastAPI's accepted token validation and
in-flight behavior stay unchanged, and no PEI User/Ledger is deleted.
[Supabase sign-out contract](https://supabase.com/docs/reference/javascript/auth-signout)

### Failed cleanup and late provider work

Generation checks alone are in-memory; they do not prevent a failed logout from
restoring persisted credentials after a reload. Recommend one **non-secret,
project-scoped persistent sign-out barrier** containing a random intent revision
and blocked flag, with no user/ledger/token data. Set it before the SDK call.
Other tabs observe it through the native storage event, and requests/state commits
read it directly. This is a deny-only safeguard for incomplete logout, not a
replacement credential/session bus or an authorization source.

SDK cleanup behavior depends on the failure path and installed version. Current
upstream source has paths that return before session removal; do not assume every
failed initialization/sign-out emits SIGNED_OUT. Test the pinned version and
keep the barrier even if common remote-error paths clean up successfully.
[Provider implementation](https://github.com/supabase/supabase-js/blob/master/packages/core/auth-js/src/GoTrueClient.ts)

Keep the barrier across reload/browser restart until an explicit, newer sign-in
operation succeeds. That operation captures the barrier revision; it may clear
only that unchanged revision. A later logout invalidates its permission to clear
the barrier. SDK refresh/restore events and old sign-in completions never clear
it. Clearing the barrier is not permission to show data: a current provider
session and verified `/me` are still required in every tab.

Acceptance-review implementation refinement: localStorage has no cross-tab
compare-and-swap. [ADR-0004](../../adr/0004-pei-015-browser-session-storage.md)
records separate non-secret denial and captured-revision acknowledgement keys.
Only logout writes denial; startup/restoration never rewrites it. Reopening means
acknowledging that unchanged revision, not clearing/overwriting the denial.
An old acknowledgement cannot reopen a newer logout. This preserves the approved
logical barrier, SDK-owned credentials and deny-only boundary.

Serialize explicit login/logout actions in a tab and disable new submissions
until pending SDK operations settle. Do not implement a refresh mutex. A timed-out
sign-in operation remains fenced from UI/bootstrap; a late completion cannot
remove a newer logout barrier. If an SDK operation cannot be cleanly cancelled,
keep recovery gated or reload the document before a new explicit sign-in; never
reuse an indeterminate old operation as success. Concurrent deliberate sign-ins
in different tabs converge to SDK session state; this design does not choose an
account-winner policy, but always clears old data before bootstrapping that state.

Use only SDK public APIs for credential removal, not localStorage.clear, guessed
SDK keys, private methods, or handwritten rotation. No custom BroadcastChannel.
If required browser storage/synchronization is unavailable, show a sanitized
unsupported-session error rather than silently downgrading persistence/security.
Storage failure during logout still clears this tab immediately; report that
persistent/shared cleanup could not be confirmed and block local resumption.
Do not claim cross-restart guarantees when the browser refuses persistence.

## 8. Authenticated FastAPI client

Provide one frontend boundary used by `/me` and later API calls. Its small inputs
are a fixed relative API path, method, optional JSON body, schema, AbortSignal,
and an internally captured operation owner. Callers cannot supply an auth token,
user identity, role, arbitrary absolute URL, or Authorization override.

For each call:

1. Check current owner and sign-out barrier; obtain the SDK's current session
   through the adapter. No session means no backend request. `getSession` can
   refresh when needed; it is credential retrieval, not backend identity proof.
   [SDK getSession](https://supabase.com/docs/reference/javascript/auth-getsession)
2. Reconcile ownership after credential retrieval. Never send old-generation work
   under a new account. Bind the request's credential revision before dispatch;
   once bound, revision changes invalidate it. Restart an affected pending
   bootstrap through the coordinator; generic calls return stale cancellation.
3. Send exactly one `Authorization: Bearer <current access token>` header, JSON
   Accept, and JSON Content-Type only when a body exists. Use `credentials: "omit"`,
   `redirect: "error"`, and `referrerPolicy: "no-referrer"`. No provider apikey,
   refresh token, local user ID, or permissions accompany the FastAPI request.
4. Read JSON safely, validate success with Zod, classify the approved error
   envelope, and discard raw bodies/exceptions. Do not expose parsed raw errors,
   `Request` objects, headers, validation input, stack causes, or arbitrary server
   messages through application errors.
5. Recheck ownership after each awaited boundary and before delivering data or
   causing auth/error state changes. A stale result becomes silent cancellation,
   never a login redirect or visible error for the new session.

Only relative `/api/v1/` paths authored by application code are allowed. Reject
scheme-relative/absolute paths and redirects so credentials cannot be forwarded
to an arbitrary host. No automatic mutation replay, background offline queue, or
service-worker caching is introduced.

For `/me`, use `cache: "no-store"` and retain its response no-store contract.
Do not invent a universal success caching policy for all future resources;
their approved specs select it explicitly. Existing auth/error no-store behavior
remains mandatory.

Use a 20-second UI request deadline with AbortController, including token
acquisition/bootstrap waiting; combine caller cancellation with the deadline.
The deadline invalidates the attempt even where SDK work cannot be cancelled.
It is a browser responsiveness limit, not proof that provisioning rolled back.
Clear timers/listeners on every outcome. Explicit retry may safely call the
idempotent `/me` again after a timeout; never infer a second local user/ledger.

## 9. Refresh and retry policy

Required implementation clarification, approved on 2026-10-02:

- A failed proactive refresh while the held access credential remains usable
  does not advance session generation, clear MeResponse or blank the shell.
- If refresh/session acquisition cannot establish a currently usable credential,
  transition to `temporarily_unavailable` and do not render the previous private
  shell. Preserve the provider session if not definitively invalidated.
- Definitive provider session loss transitions to `unauthenticated`.

Thus temporary refresh-outage preservation of MeResponse is conditional on a
currently usable credential, not a blanket rule. Credential usability uses the
SDK's supported current-session/expiry observations, never application JWT parsing
or browser claims as backend authorization.

Let the SDK proactively refresh and synchronize credentials. `getSession` is
used at dispatch, never a token cached when a component mounted. Generic API
requests never refresh-and-replay themselves. Future mutations return a typed
failure/cancellation and need operation-specific recovery.

For the idempotent bootstrap only, recommend **at most one controlled recovery**
after a current-owner 401 `invalid_token`:

- Mark the bootstrap's logical recovery budget consumed before awaiting anything.
- Ask the SDK for current session state; if it has already advanced, use that
  current state. Otherwise invoke its supported `refreshSession()` once outside
  auth callbacks. Do not rotate or reuse refresh tokens in application code.
- Proceed only if a genuinely fresh credential is current and there has been no
  logout, account replacement, or superseding login/retry intent. Start a new
  owned attempt; the stale request itself is never revived.
- The refresh event and refresh promise completion are two notifications of the
  same recovery. Coalesce them into one attempt, carrying the consumed budget
  across the resulting credential-revision change within the same generation.
  Do not reset the budget on every
  TOKEN_REFRESHED/SIGNED_IN event.
- A second 401, no fresh credential, or definitive invalid refresh session ends
  recovery. Show authentication-required/error state and require explicit action.
  Repeated confirmations of that session cannot automatically restart the loop.
- A temporary provider/network refresh failure becomes temporarily unavailable,
  without deliberately erasing a still-valid persisted session. If the SDK
  definitively invalidates the provider session, clear state and require sign-in.
  Unavailability without a usable current credential instead uses the temporary
  presentation above, without restoring private data or deleting a valid session.

The SDK owns concurrent refresh coordination; the coordinator merely owns the
single bootstrap and its retry budget. Requests from an old owner never adopt
new-account credentials. A new explicit login is a new flow; repeated events,
timeouts, route renders, or a 503 are not new budgets.
[Supported refresh API](https://supabase.com/docs/reference/javascript/auth-refreshsession)

No automatic 503 retry loop. Present an explicit Retry action, honoring a valid
bounded Retry-After interval before enabling it. Missing/malformed/excessive
Retry-After uses a short fixed UI cooldown, never an arbitrary timer from an
untrusted body. Recommend 1 second default and a 30-second maximum UI cooldown;
a capped countdown does not promise server recovery. Signing out remains usable.

## 10. `/me` bootstrap contract and error presentation

Validate the accepted response shape, without deriving identity from JWT fields:

| Field | Validation/meaning |
|---|---|
| `user.id` | Backend local UUID; retained only in current in-memory MeResponse. |
| `user.email`, `user.display_name` | Nullable bounded strings; display metadata, escaped as text. |
| `ledgers[]` | Ordered membership summaries with unique UUID IDs. |
| Ledger fields | `name`, role enum owner/editor/viewer, three-uppercase-letter base_currency, timezone string, matching PEI-012 contract. |

Reject malformed payloads, duplicate ledger IDs, unexpected sensitive fields,
and an empty ledger list as a bootstrap contract failure; do not fabricate a
ledger or reinterpret such failures as an approved backend 409. Preserve backend
membership ordering. There is no frontend `/users` insert or separate seed step.

First login and repeat login use the same GET. Backend atomic provisioning and
idempotency handle races/overlap, including separate tabs; frontend deduplication
reduces redundant work but is not the provisioning correctness mechanism.

| Response/condition | PEI-015 behavior |
|---|---|
| Invalid provider login credentials | Fixed “Unable to sign in. Check your details.” No provider exception/account-existence details. |
| 400 `invalid_request` from FastAPI | Stable integration/auth-request error; no token refresh loop. This is not a password-validation message. |
| 401 `authentication_required` | Clear application data; sign-in-required/integration error. With a purported bearer present, do not blindly retry a header-wiring defect. |
| 401 `invalid_token` | Only current bootstrap may use §9's one recovery; then “Your session could not be verified. Sign in again.” |
| 403 / 404 on `/me` | Unexpected integration/access failure; no automatic sign-out, repair, role escalation, or resource-existence explanation. No product-resource UX is assigned here. |
| 409 `provisioning_state_conflict` | “Your account setup needs attention.” Stable conflict state, sign out or explicit retry after correction; no automatic /me polling. |
| 503 `identity_provider_unavailable` | “Sign-in verification is temporarily unavailable.” Preserve valid provider session; explicit retry. |
| 503 `provisioning_unavailable` | “Account setup is temporarily unavailable.” Same bounded explicit-retry behavior. |
| Other 503/network timeout | Generic temporary-unavailability state, not evidence of bad credentials. |
| Other 5xx or malformed success/error JSON | “Something went wrong loading your account.” Sanitized error state; explicit retry, no raw payload. |
| Abort/disposed/stale owner | No visible error or redirect; current state remains authoritative. |

Do not turn generic 403/404 handlers into ledger-resource policy yet. The API
client preserves typed status/code for future callers while exposing only safe
user messages. An outage cannot authorize access or bypass `/me`.

## 11. Routes and minimal authenticated shell

Recommended routes: `/login` and `/` only. A route group may organize the latter
as `app/(authenticated)/page.tsx` without changing its URL. Keep one root auth
provider across both. No financial navigation, empty CRUD pages, or unused OAuth
callback is added.

| Location/state | Presentation/action |
|---|---|
| `/`, initializing or bootstrapping | Neutral accessible loading page; no cached profile or private children. |
| `/`, unauthenticated | Replace to `/login` after resolution; no flash of private content. |
| `/login`, unauthenticated/authenticating | Login form/current pending state. |
| `/login`, authenticated after `/me` | Replace to `/`; do not redirect merely because a provider token exists. |
| Either route, temporary/conflict/auth error | Stable recovery screen for that state; avoid bouncing between routes. |
| Logout | Clear locally, then replace to `/login`; browser back cannot restore private UI. |

Use fixed destinations for PEI-015, not an arbitrary `next` URL/open redirect.
Route guards are presentation only. FastAPI authentication and membership checks
remain mandatory, including when a user edits browser state or calls APIs directly.

The shell contains an application heading, approved current display name/email
as useful, available ledger names with optional role labels, and Sign out. It
does not display token claims, local IDs as diagnostics, financial totals, or
buttons for nonexistent features.

**Recommend no active-ledger selection yet.** `/me` and this placeholder shell
need no ledger-scoped API call. Display all returned ledger summaries in backend
order. Do not equate the first ledger, an owner role, or the name Personal with
permanent personal-ledger identity. The spec's eventual LedgerProvider can be
introduced when a real resource needs selection. If a selector is requested now,
that is an approval change: propose memory-only selection of the first returned
ID, validated against each current `/me`, never persisted permission or inferred
Personal identity. The recommended scope avoids that unused state entirely.

## 12. Configuration and same-origin transport

Proposed new names; none exist in the baseline:

| Setting | Visibility and contract |
|---|---|
| `NEXT_PUBLIC_SUPABASE_URL` | Public configured project origin; HTTPS except explicit loopback test/local-provider cases. Must correspond to the backend's single configured issuer. |
| `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | Public browser publishable key, never a service-role/secret key. Use the provider's public-key mechanism; do not silently accept admin credentials. |
| `PEI_BACKEND_ORIGIN` | Server/build-side fixed upstream origin for Next API forwarding; no credentials, query, fragment, or arbitrary browser override. Never NEXT_PUBLIC. |

Prefer a publishable key over inventing an application secret. Supabase
distinguishes browser-safe publishable keys from privileged secret/service-role
credentials. [Provider API keys](https://supabase.com/docs/guides/getting-started/api-keys)

The browser API base is fixed relative `/api/v1`, so it needs no public backend
hostname. Add a narrow Next rewrite to forward this prefix to the configured
FastAPI origin; it is transport only and must preserve Bearer and no-store/error
headers. It performs no token decoding, identity injection, or cookie session
authorization. External rewrites are a supported Next capability, but acceptance
must test this project's actual header/response forwarding.
[Next rewrites](https://nextjs.org/docs/app/api-reference/config/next-config-js/rewrites)

This implements the missing development transport without adding a backend CORS
change. Do not assume a proxy already exists. A deployed single-origin reverse
proxy can instead route `/api` directly to FastAPI, as DEPLOYMENT.md recommends.
Private/cloud proxy rollout itself remains PEI-090 work.

- Local development: frontend and backend can retain loopback ports; browser
  requests its frontend origin, Next forwards to the configured local backend.
- Phone accessing XPS: browser uses the XPS HTTPS/private hostname, never
  localhost or Docker service names. Server-side upstream can be an internal
  backend hostname. Supabase's configured project remains externally reachable.
- Later cloud: same-origin browser contract remains; TLS and deployment routing
  supply the actual origin. No public Internet exposure of XPS is required.

Validate public settings without echoing values; fail the production build for
missing/invalid required configuration. Independently guard browser initialization
so malformed configuration produces a stable sanitized screen. Validate the
upstream at config load; never default to a production host. CI uses synthetic
public settings and its own test upstream, not live provider credentials.

NEXT_PUBLIC values are embedded at build time; changing a container environment
after build does not rewrite them. Document builds per environment instead of
claiming runtime switching. Next app env files belong in `frontend/`; the root
example records names only, and local values must be loaded into the frontend
process explicitly. [Next environment variables](https://nextjs.org/docs/app/guides/environment-variables)

Never expose database URLs, backend secrets, JWT signing/private keys,
provider admin/service-role keys, or infrastructure credentials to the browser.
Changing the backend issuer on an existing database remains the separate PEI-011
identity migration decision.

## 13. CSRF, XSS, CSP, and server rendering

FastAPI uses explicit bearer headers, with fetch credentials omitted. No browser
session cookie authenticates its API. Ambient-cookie CSRF is therefore not the
backend authentication model; do not add a cookie-session CSRF mechanism or send
cookies to FastAPI for convenience. CORS is not authorization and does not protect
against same-origin XSS. A stolen bearer can be replayed outside the browser.

With the recommended same-origin API path, backend CORS changes are unnecessary.
If deployment instead requires direct browser-to-different-origin FastAPI calls,
that is an explicit scope decision: exact allowed frontend origins, required
methods/Authorization headers, no wildcard credentials, and preflight tests.
Do not silently enable `*` to make development work.

The approved SDK localStorage exception increases the consequence of same-origin
XSS. Require escaped JSX text, no `dangerouslySetInnerHTML`, no third-party
analytics/session replay, dependency pinning, HTTPS outside loopback, and disabled
SDK auth debug logging. Password form inputs remain credentials sent only to the
provider; clear them after completion and never log them.

Recommend a production nonce-based CSP for `/` and `/login`, with script nonces,
`object-src 'none'`, `base-uri 'none'`, `frame-ancestors 'none'`, and connect sources
restricted to self plus the configured provider origin. Align styles with actual
Next/Tailwind output; do not claim production protection from a development-only
policy or silently allow unrestricted inline scripts. Development HMR allowances
must not reach production.

Next's nonce support may require a narrowly scoped Next `proxy.ts` (the current
middleware facility) and dynamic HTML rendering. That proxy handles security
headers only, never session cookies, provider refresh, redirects based on JWTs,
or authenticated API calls. This is not SSR authentication. Verify the production
build under the actual policy and document the rendering tradeoff.
[Next CSP guidance](https://nextjs.org/docs/app/guides/content-security-policy)

Server components render static/neutral layout, not `/me`, tokens, or personalized
RSC payloads. No `@supabase/ssr`, authenticated server actions, or auth middleware
is needed for the recommended V1 flow. If persistent credential exposure is
unacceptable even with CSP, decline the storage exception and revisit §4 rather
than pretending CSP makes localStorage equivalent to HttpOnly isolation.

## 14. Accessibility and error UX

Use the existing simple responsive layout. Provide labeled email/password fields,
appropriate autocomplete/input types, visible keyboard focus, a real submit
button disabled only while its owned operation is pending, and no duplicate
submissions. Keep passwords masked. Announce progress with an accessible status
region and errors with associated text; move focus sensibly after transitions.

Loading, unavailable, conflict, and expired-session screens expose clear Retry,
Sign in, or Sign out actions as appropriate. Do not display provider messages,
JWT contents, account identifiers, raw backend errors, SQL, or stack traces.
An outage message must not tell a user their password was wrong. Test keyboard
use, responsive mobile/desktop layouts, and no protected-content flash.

## 15. Tests: ownership first, form second

### Unit and component tests

Use Vitest/Testing Library with a mocked provider adapter and controlled network
promises. Test the actual reducer/coordinator and API client, not another model
of their logic. Resolve deferred operations in explicit order; fake timers only
for deadlines/cooldowns, no arbitrary sleeps as race evidence.

Required cases:

- No session initial load; existing session restore; successful explicit login;
  no private children until current `/me` succeeds; no redirect loops.
- Exact Bearer header, omitted cookies, permitted relative URL, JSON/schema
  handling, redirect rejection, and no local user/role authority in requests.
- First and repeat `/me`; 503 retains valid provider session; 409 is stable and
  non-looping; malformed JSON/unknown fields fail without leaking raw input.
- Every race in §6, including ignored AbortSignal, delayed JSON parsing, stale
  failure/redirect callbacks, same-user session replacement, and Strict Mode
  unmount/remount. Aborting fetch alone must not make these tests pass.
- Same-session refresh after authentication preserves the exact MeResponse and
  uninterrupted shell, advances only credential revision, and makes no extra
  `/me` call. Pending initial bootstrap rejects the old revision and restarts
  once; later API calls use the new credential, while old errors are inert.
- One controlled invalid-token recovery, already-refreshed session, duplicate
  refresh notifications, second 401 termination, definitive refresh loss, and
  temporary refresh outage. Assert exact backend request/refresh counts.
- Logout clears data before provider signOut resolves; signOut rejects/hangs,
  reload with old persisted provider session stays blocked, old sign-in cannot
  clear a newer barrier, and explicit newer sign-in may resume only via `/me`.
- Repeated SDK confirmations do not cause `/me` storms. Superseding explicit
  retry has a new attempt ID; old retry timers cannot act on a new session.
- Multiple ledgers preserve order and display without inventing active/Personal
  identity. Manipulated display roles do not change token or request authority.
- Tokens/refresh tokens/passwords absent from captured console/app logs and
  thrown application errors under all tested failure paths. Inspect DOM/text,
  attributes, rendered HTML, and error causes for token sentinels.

### Real SDK browser tests, mocked provider network

Run the actual installed SDK and frontend in Playwright at production build,
desktop and mobile. Intercept only provider HTTP boundaries with synthetic valid
responses; do not replace window auth state or add production test switches.
Use two pages in one browser context to exercise the SDK's real shared storage
and cross-tab events. Gate `/me` responses to prove logout in A blocks stale
bootstrap in B, login/refresh reconciliation, and failed-logout barrier behavior.

Separate browser contexts do not share storage and are not a substitute for
same-origin tab tests. Test reload/restoration and foreground/pageshow recovery.
Control credential expiry consistently with backend/browser clocks. Check SDK
refresh persistence and invalid-session removal for the exact pinned release;
provider behavior cannot be claimed from an adapter mock alone.

### Actual frontend-to-FastAPI integration

Include a test-owned loopback FastAPI app using real PEI-011 verification, mocked
JWKS transport, and the guarded PEI-014 PostgreSQL fixtures. Mint locally signed
JWTs for synthetic A/B subjects. The browser uses the actual SDK (mock provider
network), actual API client, and actual Next forwarding path to call real `/me`.
No `get_external_identity` override, injected LedgerAccess, or mocked provisioning.

Prove initial creation and reload converge on the same backend user/ledger IDs,
and that A/B sessions obtain their own data. The real backend accepting the
request proves bearer forwarding; also observe exact header construction in the
frontend network-level test without writing tokens to evidence. Missing/wrong
signatures must fail. For the local-role-manipulation proof, attach an existing
test-local PEI-013 role probe only to that test-created backend and confirm its
403/404 despite edited frontend display state. No probe enters production apps.

Use the corrected PEI-014 ownership rules for transaction rollback and exact
cleanup. Test servers, ports, migrations, and synthetic rows belong to the test
run; no normal route exposes setup controls or test JWTs.

### Live-provider limitation and regression

Mock-provider browser tests do not prove hosted Supabase account configuration,
real credentials, delivery/redirect flows, provider outages, or internet access
from XPS. Before acceptance, record a bounded manual test with a nonproduction
provider account for sign-in, reload, refresh, and sign-out, or explicitly report
that live-provider validation is outstanding. Never claim a mocked login as live
Supabase evidence. OAuth/magic-link flows remain untested and out of scope under
the password recommendation.

Run frontend lint/type/unit/build and both Playwright viewports. Run full backend
PEI-011–014 regression against guarded PostgreSQL with zero required skips plus
Ruff/mypy; frontend-only changes do not justify dropping those acceptance checks.
Existing success caching contracts remain explicit, not globally inferred.

## 16. Mutation/sensitivity and test privacy

Require at least two scoped negative controls, restored after the test:

1. Disable the coordinator's owner check in a test-only substitution, let A's
   deferred `/me` resolve after logout/B login, and require the stale-data test
   to fail. Configure the transport to ignore cancellation so the generation
   assertion, not network abortion, detects the defect.
2. Omit Bearer attachment in a test-local client mutation; the real-backend
   bootstrap acceptance must fail with 401 rather than entering the shell.

A role-display mutation is an additional useful control: changing “viewer” to
“owner” cannot change a backend denial. Do not retain weakened production code,
test-mode bypasses, or a dependency override as the accepted path.

The baseline Playwright configuration retains failure traces, which can contain
network auth headers, form passwords, and storage snapshots. Auth tests must
disable raw trace/HAR/video/request dumps or use an explicitly scrubbed collection
mechanism; screenshots must not expose credentials. Do not commit browser storage
state files. Use ephemeral synthetic secrets, collect boolean/count observations,
and scan sanitized error/log/DOM captures for sentinels without echoing them in
assertion failures. Synthetic-token fixture files use test-owned temporary
storage, restrictive owner-only permissions where supported, and deletion in
`finally`. No live credentials or generated tokens in validation records.

## 17. Documentation and acceptance boundary

Add a short frontend auth guide during implementation, linked from README/start
instructions. Cover public/private config, rebuild requirements, local `/api`
forwarding, selected sign-in method, SDK ownership, `/me` state machine,
session-generation versus credential-revision guards, logout/barrier behavior,
approved storage ADR, and the rule
that frontend roles are display/navigation only. Future API authors need one
example of current-session requests and stale-result handling, not a second
copy of the security spec.

Acceptance must demonstrate:

```text
no session → login → provider session → actual Bearer /me
    → backend local user/ledgers → authenticated shell
    → logout → no authenticated local data or stale-response resurrection

valid persisted session → reload → provider restore → fresh /me
    → same backend local user/ledger state
```

Also prove multi-tab invalidation, stable outage/conflict UX, bounded recovery,
privacy, responsive accessibility, and unchanged backend identity/authorization.
Report mocked, actual-backend, and live-provider evidence separately. This
ticket does not prove isolation for future financial resources or finish XPS
deployment. No such features may be added to make the shell appear complete.

## 18. Deliberate limits

The browser remains an untrusted UI. Its generation/barrier protects against
accidental stale display and requests, not malicious same-origin JavaScript or
a user calling FastAPI directly. Backend signature/membership checks remain the
security boundary. A completed/in-flight `/me` may have committed after the
browser cancels; retry resolves that state idempotently. Logout does not erase
backend data or promise immediate JWT revocation.

No SSR-authenticated content, cookie-authorized FastAPI, financial query cache,
active-ledger selector, OAuth callback, account signup/reset, or offline/PWA
credential mode is proposed. These need concrete later requirements. The narrow
storage exception and implementation plan are approved; implementation is now
authorized within the plan's boundaries.

## 19. Approval record and implementation boundary

All seven decisions below were approved by the user on 2026-10-02. The required
amendment separates session generation from credential revision as specified in
§6; ordinary refresh preserves established authenticated data. The Next.js
security patch requirement is recorded in §2. No design decisions remain open.
The user authorized Tasks 1–5 after recording §9's required refresh-failure and
§16's fixture-file clarification. Do not begin PEI-016+.

1. **Sign-in method:** approved email/password for existing Supabase accounts only,
   as recommended, from the methods allowed by SECURITY.md. No signup/reset or
   redirect authentication is included. Selecting Google/passwordless instead
   requires the matching callback/flow design before implementation.
2. **Session architecture and storage:** approved client-managed SDK sessions and
   the explicit, narrow ADR exception to SECURITY.md §12 for SDK-owned
   localStorage credentials, with the documented XSS/CSP tradeoff, and the
   nonce-CSP-only Next proxy/dynamic-rendering scope; no SSR auth.
3. **State and logout ownership:** approved the single coordinator/context union,
   separate generation/revision/lifetime/attempt checks, SDK-based tab synchronization, local-first
   session-scoped logout, and the non-secret persistent deny-only sign-out
   barrier for incomplete cleanup. It never supplies authorization.
4. **API recovery:** approved current-session Bearer attachment, the 20-second UI
   deadline, at most one coordinated bootstrap recovery after invalid-token 401,
   no generic replay/mutation retry, and explicit bounded Retry-After recovery
   for outages. Raw SDK/backend errors never become user messages.
5. **Ledger awareness:** approved a read-only list of `/me` memberships with no
   active-ledger selection in PEI-015. Neither first position nor Personal name
   establishes permanent ledger identity.
6. **Transport/config scope:** approved fixed same-origin `/api/v1` forwarding and
   the three specified settings, with no FastAPI CORS change. Direct cross-origin
   API access would require separate explicit-origin CORS approval/tests.
7. **UI boundary:** approved only `/login`, neutral loading/recovery states, and
   `/` as the authenticated placeholder with display metadata, ledger awareness,
   and logout. No financial navigation, unused callback, or product features.
