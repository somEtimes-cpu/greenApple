# PEI-015 Frontend Login and Session Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans or superpowers:subagent-driven-development to execute task-by-task, only after implementation is explicitly authorized. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Connect an existing Supabase account to bearer-authenticated `/me`, an authenticated placeholder shell, and reliable logout without stale-session data returning.

**Architecture:** One browser SDK owns credentials; one root coordinator owns an in-memory auth state union. Session generation owns established MeResponse, while credential revision additionally owns pending requests. Browser requests use a fixed same-origin Next forwarding path to the unchanged FastAPI trust boundary.

**Tech Stack:** Strict TypeScript, Next.js App Router, React, Supabase JS, Zod, React Hook Form, Vitest/Testing Library, Playwright, and the existing Python/PostgreSQL tenant harness. No SSR authentication or financial query cache.

**Spec:** [Approved PEI-015 design](../specs/2026-10-02-pei-015-frontend-login-session-design.md), including the user's required session-generation/credential-revision amendment and all seven approved §19 decisions.

**Baseline:** Accepted PEI-014 `6ad6c979442adffb0b48c50a05775b5e56abcfab`; design initially committed at `25b0593`. Existing frontend uses Next.js 16.3.6.

**Status:** Tasks 1–5 implemented and locally validated sequentially on 2026-10-03. Independent review and its regression-tested corrections are complete; user acceptance remains pending. The required clarification was recorded before execution. No design decisions remain open. PEI-016+ remains excluded. See [actual validation](../../validation/pei-015.md), including the pytest command correction and outstanding live-provider check.

**Required implementation clarification:** A failed proactive refresh preserves session generation, the established MeResponse and the authenticated shell only while the currently held access credential remains usable. If refresh/session acquisition cannot establish a currently usable credential, show `temporarily_unavailable` without the previous private shell; preserve the provider session unless definitively invalidated. Definitive provider session loss becomes `unauthenticated`. Temporary refresh outage does not unconditionally preserve MeResponse. Create synthetic-token fixture files in test-owned temporary storage with restrictive owner-only permissions where supported, and delete them in `finally`.

## Global constraints

- Existing-account email/password only. No signup, password reset, OAuth, magic link, phone, anonymous auth, callback route, financial feature, or membership management.
- FastAPI alone verifies identity and authorizes ledger access. No backend production changes, migrations, CORS changes, client-selected local identity, JWT decoding, or role-based browser authorization.
- Upgrade Next.js to exact **16.3.8**, the current patched 16.3.x release verified on 2026-10-02. Match `eslint-config-next` to 16.3.8. Permit only required Next transitive changes; no unrelated upgrades. New auth dependencies are separate, explicitly scoped additions.
- SDK-owned localStorage credentials are the approved narrow exception to SECURITY.md §12. Application code never copies credentials to React/domain state, logs, URLs, errors, analytics, or persisted MeResponse. Record the exception in an ADR; retain all other storage prohibitions.
- Ordinary same-session refresh advances credential revision, **not session generation**. Keep authenticated MeResponse and the shell intact. Superseded initial-bootstrap credentials cannot establish authenticated state.
- Failed proactive refresh preserves that shell only with a currently usable held credential. Otherwise use `temporarily_unavailable` with no previous private content, retaining the non-invalidated provider session; definitive session loss becomes `unauthenticated`.
- Session changes and logout synchronously clear private application data. Abort is cleanup; ownership checks, including the final publication boundary, establish correctness.
- Provider synchronization/refresh stays SDK-owned. No custom refresh mutex, JWT parser, token rotation/storage scheme, provider abstraction framework, or credential BroadcastChannel.
- Keep the approved non-secret, project-scoped deny-only logout barrier. It can deny restoration, never authorize it. Failed or hanging remote sign-out cannot restore local private data.
- `/me`: `cache: "no-store"`, 20-second UI deadline, at most one controlled current-bootstrap `401 invalid_token` recovery. No generic request replay or automatic 503 polling. Explicit outage retry: default 1-second cooldown, maximum 30 seconds.
- Preserve PEI-011–014 errors, no-store/challenges, provisioning idempotency, and membership freshness. Future success-cache policy remains resource-specific.
- `/login` plus `/` placeholder only; display `/me` metadata and ordered memberships, no active-ledger selection. Frontend membership data grants no permission.
- Public config: `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`. Server/build config: `PEI_BACKEND_ORIGIN`. Browser API prefix: `/api/v1`. No secrets in public configuration.
- Deterministic gates and bounded waits, synthetic identities, real JWT verification and guarded PostgreSQL for backend integration. No authentication overrides in acceptance tests; no production test routes/switches.
- No raw auth traces, HAR, video, storage-state files, or token-bearing failure output. Evidence contains sanitized counts/outcomes only.

## Review focus

1. SDK `TOKEN_REFRESHED` and repeated `SIGNED_IN` notifications must not blank a valid shell or restart `/me`; pending initial bootstrap must still reject old credentials (Task 3).
2. A late initial SDK read, queued state publication, or JSON parse can race logout/account replacement even when fetch abort is ignored (Task 3).
3. Logout can fail before SDK cleanup/events, and an older sign-in may finish later; reload and a second tab must remain denied until a new explicit sign-in succeeds (Tasks 3 and 5).
4. CSP nonces, dynamic HTML, and the Next rewrite must work in the production build, preserve Bearer/error headers, and never expose authenticated server-rendered content (Tasks 4 and 5).
5. Browser test failure artifacts and error causes can leak credentials even when the visible UI is safe; deliberate faults must produce useful sanitized failures (Tasks 2, 3, and 5).

## File map

Paths below are relative to the repository root. New files are planned, not created by this document.

| Files | Responsibility |
|---|---|
| `frontend/package.json`, `pnpm-lock.yaml` | Isolated Next security patch, then exact-pinned required auth libraries. |
| `frontend/lib/auth/config.ts`, `provider.ts` | Public config validation and concrete browser SDK calls; no plugin interface. |
| `frontend/lib/auth/session.ts` | Coordinator, discriminated state, session/credential ownership, logout barrier and bootstrap recovery. |
| `frontend/lib/api.ts` | Owned, current-token fetch, safe JSON/error handling, request deadline. |
| `frontend/lib/me.ts` | Zod MeResponse schema/type mirroring accepted PEI-012. |
| `frontend/app/auth-provider.tsx`, `auth-view.tsx` | Stable client coordinator/context and shared loading/recovery/login/shell presentation. |
| `frontend/app/layout.tsx`, `page.tsx`, `login/page.tsx` | Root provider, neutral server wrappers and the two client-guarded route views. Keep `/` at its existing path; no route-group restructuring needed. |
| `frontend/next.config.ts`, `proxy.ts` | Fixed upstream rewrite, build config checks, security-only nonce CSP. |
| `frontend/tests/unit/auth-config.test.ts`, `auth-provider.test.ts`, `auth-session.test.ts`, `api.test.ts`, `me.test.ts` | Config, concrete SDK adapter, deterministic coordinator/client and schema tests. |
| `frontend/tests/unit/home.test.tsx`, `auth-view.test.tsx` | Replace old development-notice expectation; guard, form, recovery and shell component tests. |
| `frontend/tests/e2e/auth-support.ts`, `auth.spec.ts`, `shell.spec.ts` | Synthetic provider HTTP fixtures, real-SDK flows, two tabs, existing responsive smoke coverage. |
| `frontend/tests/backend/auth-backend.spec.ts`, `frontend/playwright.backend.config.ts` | Explicit real-FastAPI browser suite, separate from ordinary mocked E2E. |
| `backend/tests/frontend_session_e2e.py` | Explicitly invoked pytest test owning real backend/Next/browser integration lifetime. Not collected by the ordinary `test_*.py` glob. |
| `backend/tests/tenant_support.py`, `test_tenant_harness_http.py` | Minimal reserved-subject context for browser-originated first provisioning, reusing existing exact cleanup checks. No auth logic changes. |
| `frontend/playwright.config.ts`, `.github/workflows/ci.yml` | Safe artifact policy, synthetic config, production browser checks and guarded integration job steps. |
| `docs/adr/0004-pei-015-browser-session-storage.md`, `docs/adr/README.md`, `SECURITY.md` | Record approved SDK storage exception and its limits. |
| `docs/testing/frontend-auth.md`, `README.md`, `.env.example`, `CODEX_START_HERE.md` | Short setup, ownership, testing and later-call guidance. Names only in env example. |
| `docs/validation/pei-015.md`, PEI-015 in `IMPLEMENTATION_PLAN.md` | Actual evidence and ticket status after execution; no future-ticket edits. |

Use existing test runners, Tailwind and semantic controls. Do not add MSW, Redux,
Zustand, TanStack Query, `@supabase/ssr`, or a component library for this ticket.
Mock native fetch/SDK module boundaries with Vitest; use Playwright routing for
provider HTTP. Keep fixtures focused on this flow, without a browser test DSL.

## Execution and validation rules

Read the spec and repository authority documents before execution. Work on a
dedicated branch; preserve unrelated changes. Tasks below are sequential because
later tasks consume earlier interfaces. Suggested commits are future actions.

For every PostgreSQL pytest invocation, use a fresh empty, locally owned
`pei_*_test` database through the accepted URL/empty-schema/migration guards.
Follow [PEI-013 validation](../../validation/pei-013.md) and
[the tenant guide](../../testing/tenant-isolation.md). Teardown leaves Alembic
metadata: provision a fresh database for another invocation rather than dropping
unknown tables. Do not print URLs, weaken guards, or share cleanup registries.

Red tests must fail on their intended assertion, not missing tools/configuration,
unreachable PostgreSQL, or an unavailable browser. Run the focused green checks
once; broaden at final acceptance or when a new failure warrants it.

## Task 1: Patch Next.js before adding auth

**Files:** `frontend/package.json`, `pnpm-lock.yaml` only unless the focused patch
exposes a necessary documented compatibility correction. No auth work in this commit.

**Interface:** The existing scripts and routes remain operational under 16.3.8.

- [x] **Verify the security target and baseline.** Read the
  [official 16.3.8 release](https://github.com/vercel/next.js/releases/tag/v16.3.8),
  dated September 30, 2026. Confirm the current patched 16.3.x at execution time;
  if a newer security patch exists, use that exact 16.3.x patch and matching
  ESLint package, recording the reason. Do not jump release lines. Run
  `make check-frontend` and `pnpm --filter frontend test:e2e` against the static
  baseline; retain only sanitized outcomes.
- [x] **Update only the paired Next packages.** Use
  `pnpm --filter frontend add --save-exact next@16.3.8` and
  `pnpm --filter frontend add --save-dev --save-exact eslint-config-next@16.3.8`
  (substitute only a verified newer security patch as above). Inspect the lockfile
  diff: other direct dependency versions must not change. Necessary transitive
  Next changes are expected; do not run a broad update or audit-fix command.
- [x] **Verify the patch.** Run `pnpm install --frozen-lockfile`,
  `make check-frontend`, and `pnpm --filter frontend test:e2e`.
  Require lint, strict types, existing unit test, production build and desktop/
  mobile smoke to pass, without hydration or browser errors. This reversible
  package patch needs existing regressions, not a test that merely asserts a
  package-version string. Record resolved versions and the diff scope.
- [x] **Commit** as `fix: patch Next.js 16.3 security release`.

## Task 2: Establish config, SDK ownership and the /me payload boundary

**Files:** Config/provider/me modules, their three unit test files, package and
lockfile, approved ADR/index/SECURITY clarification, `.env.example` names.

**Interfaces:**

- `readPublicAuthConfig(): Readonly<{ url: string; publishableKey: string }>`
  in `config.ts`; uses statically referenced NEXT_PUBLIC variables so Next can
  embed them. Validation errors carry fixed codes, never input values.
- `createProviderSession()` in `provider.ts` returns the concrete adapter with
  `subscribe(listener)`, `readCredential()`, `signIn(email, password)`,
  `refresh()`, `signOut()`, and `dispose()`. Infer its type from the factory;
  no extensible provider protocol. One SDK client per live browser runtime.
- `readCredential()` returns a private nullable record with opaque access token,
  provider-principal hint and credential revision. It reconciles changed tokens;
  callers never parse JWTs. Refresh token stays in the SDK. Adapter observations
  delivered to the coordinator are credential-free; subscription returns cleanup.
- `MeResponseSchema` and inferred `MeResponse` in `me.ts`: strict objects matching
  PEI-012, UUID user/ledger IDs, nullable email (320) and display name (255), ledger
  name 1–120, timezone 1–64, currency `[A-Z]{3}`, owner/editor/viewer, nonempty
  unique ledger IDs in backend order. Unknown fields and duplicate IDs fail.

- [x] **Write focused failing tests.** `auth-config.test.ts`: missing/malformed
  values fail without echo; reject URL credentials/query/fragment, non-HTTPS
  provider except loopback, secret/service-role keys, and absent publishable key.
  `me.test.ts`: nullable metadata and several ordered memberships pass; wrong
  shape/UUID/role, duplicate/empty ledgers, bounds and unexpected private fields
  fail. `auth-provider.test.ts`: options are `persistSession: true`,
  `autoRefreshToken: true`, `detectSessionInUrl: false`; logout scope is `local`;
  event callbacks perform no awaited SDK call; disposal unsubscribes. Provider
  errors containing token/password sentinels yield only sanitized application
  failures with no raw cause/context. Same-token observation keeps its revision;
  a changed token advances it without publishing credentials.
- [x] **Run the red checks:**
  `pnpm --filter frontend test -- tests/unit/auth-config.test.ts tests/unit/auth-provider.test.ts tests/unit/me.test.ts`.
- [x] **Implement these boundaries and record the approved ADR.** Add only exact-
  pinned compatible stable `@supabase/supabase-js`, `zod` and `react-hook-form`.
  Verify the selected SDK's public event, refresh, storage and sign-out behavior
  in its official docs/versioned source; record versions, not assumptions about
  a moving branch. No unrelated upgrades. Validate current publishable-key
  format; do not accept arbitrary JWT-shaped admin credentials as a fallback.
  Keep `SECURITY.md`'s general prohibition, link the narrowly approved exception,
  XSS/CSP obligations and deny-only barrier. No credentials in server rendering.
- [x] **Run the focused tests green**, plus
  `pnpm --filter frontend lint` and `pnpm --filter frontend typecheck`.
  Inspect package/lock diff separately from Task 1.
- [x] **Commit** as `feat: establish browser provider and me boundaries`.

## Task 3: Implement session ownership and the authenticated API client

**Files:** `session.ts`, `api.ts`, `auth-session.test.ts`, `api.test.ts`.

**Interfaces:**

- `createSessionCoordinator()` constructs one coordinator lifetime. Its public
  surface is `start(): void`, `subscribe(listener): () => void`,
  `getSnapshot(): AuthState`, `signIn(email, password): Promise<void>`,
  `retry(): void`, `signOut(): Promise<void>`, `dispose(): void`, and
  `request<T>(options: ApiRequest<T>): Promise<T>`. React receives only the state
  and safe actions; SDK Session/credential records are never exposed.
- `AuthState` is the design's discriminated union: `initializing`,
  `unauthenticated`, `authenticating`, `bootstrapping`, `authenticated`,
  `temporarily_unavailable`, `provisioning_conflict`, `auth_error`.
  Only `authenticated` contains `me: MeResponse`. Recovery tags contain fixed
  reason/cooldown information, not raw errors or stale private data.
- Internal `SessionOwner = { lifetime: symbol; generation: number }`;
  `RequestOwner = SessionOwner & { credentialRevision: number }`;
  `BootstrapOwner = RequestOwner & { attemptId: number }`. Established MeResponse
  stores only SessionOwner. Provider-principal hints only invalidate ownership.
- `ApiRequest<T>`: application-authored relative `/api/v1/` path, method, optional
  JSON, `schema: z.ZodType<T>`, optional caller signal and explicit success-cache
  choice. No caller token, headers override, user/role authority or owner ID.
  `requestApi<T>` in `api.ts` is the internal implementation used by the
  coordinator, with private current-credential/owner callbacks; ordinary callers
  use `coordinator.request`. These callbacks are module wiring, not a plugin API.
- API failure exposes only safe kind, status/allowlisted code and bounded retry
  information. Stale/aborted work has a distinguishable cancellation result,
  never a raw SDK/fetch/Zod/HTTP error, Request, headers or exception cause.

### Ownership decisions to implement exactly

| Observation | Session generation | Credential revision | Established MeResponse | Pending work |
|---|---|---|---|---|
| Explicit sign-in begins; restoration takes ownership | Advance | Reconcile observed credential | Clear | Invalidate old work |
| Provider principal changes/account replaced | Advance | Reconcile | Clear | New identity bootstraps |
| Logout intent/session loss/disposal | Advance or invalidate lifetime | Invalidate credential use | Clear synchronously | Abort/invalidate all |
| Same-session changed access token | Unchanged | Advance | Keep same object and shell | Supersede affected work; restart eligible initial bootstrap once |
| Duplicate same-credential SDK confirmation | Unchanged | Unchanged | Keep | Join existing bootstrap; no extra request |
| Explicit retry within current session | Unchanged | Use current revision | No stale data restored | New attempt; old callbacks inert |

Explicit same-principal re-login still starts a new generation. Repeated
SIGNED_IN events without a new application sign-in/restoration intent are
reconciliation signals, not automatic new generations. Subscribe before the
initial SDK read and stamp that read with an observation sequence; a late read
or INITIAL_SESSION cannot replace a newer observed sign-out. Lifetime identity
prevents a disposed Strict Mode coordinator from matching a remount's counters.

The decisive distinction is:

```text
render established MeResponse iff current(lifetime, sessionGeneration)
accept pending response iff current(lifetime, sessionGeneration, credentialRevision)
accept bootstrap additionally iff current(attemptId) and logout barrier is open
```

Check after credential acquisition, network completion, parsing, final SDK/barrier
reconciliation and at state publication. A queued result rechecks at publication.
Never bind an old session's request to a replacement account. A credential read
that refreshes can reconcile before request dispatch; once a request is bound,
old-revision completion is stale. Auth callbacks synchronously invalidate, then
defer SDK reads/network work outside the callback to avoid SDK lock reentrancy.

- [x] **Write the session/refresh race tests first.** Use deferred promises and
  a fetch stub that deliberately ignores AbortSignal. Required named cases:

  - `refresh_keeps_authenticated_me_and_shell`: same object, generation unchanged,
    revision advanced, no extra `/me`, no intermediate bootstrapping snapshot.
  - `refresh_supersedes_initial_bootstrap`: resolve old success after refresh;
    it cannot authenticate, one current attempt can, recovery budget unchanged.
  - `old_revision_api_success_and_401_are_inert`: retain shell, deliver neither
    stale result nor auth error; next request sends the new credential.
  - `logout_and_account_replacement_reject_late_me`: all permutations of success,
    failure, delayed JSON and queued publication leave the current owner intact.
  - `same_principal_explicit_login_changes_generation`: old responses are rejected
    even though provider-principal metadata matches.
  - `initial_read_cannot_reverse_signout`, `disposed_lifetime_cannot_publish`,
    `duplicate_events_join_attempt`, `superseded_retry_timer_is_inert`.
  - `logout_denies_before_sdk_completion`: local data disappears synchronously;
    reject/hang sign-out, reload and old sign-in completion cannot restore it.
    Only a newer explicit successful sign-in with unchanged captured barrier
    revision may clear that barrier and begin its own `/me`.
  - `bootstrap_recovery_is_bounded`: at most two wire `/me` attempts for one 401
    recovery, at most one explicit SDK refresh, event/promise coalescing, no new
    retry budget on token events; second 401 stops. A refresh-induced stale
    request is never processed as another current 401.
  - `outage_and_conflict_do_not_loop`: 503 preserves provider session, 409 remains
    stable, refresh events do not automatically dismiss recovery screens.
    Definitive session loss becomes unauthenticated. Failed proactive refresh
    with a usable held credential preserves the exact MeResponse, generation and
    continuously mounted shell. Expired/unavailable current credentials instead
    show temporarily_unavailable without previous private data, preserving the
    provider session unless definitively invalidated. Test all three outcomes
    deterministically; outage preservation is conditional, not a blanket rule.

- [x] **Write API boundary tests.** Assert exact current Bearer attachment,
  `credentials: "omit"`, `redirect: "error"`, `referrerPolicy: "no-referrer"`,
  JSON headers/body, `/me` no-store, absent-session zero requests, rejected
  absolute/scheme-relative/escaping paths and redirects, and no user/role headers.
  Test the 20-second deadline during SDK acquisition as well as fetch/JSON;
  expiry makes late callbacks inert and releases listeners/timers. Generic reads
  and mutations are never automatically replayed. Exercise every design §10
  status/code, malformed JSON/envelopes, default/max Retry-After, raw error
  sentinels, and cancellation without user-facing errors. Do not infer a universal
  success caching policy from `/me`.
- [x] **Run red:**
  `pnpm --filter frontend test -- tests/unit/auth-session.test.ts tests/unit/api.test.ts`.
- [x] **Implement the coordinator and API client.** One coordinator starts `/me`;
  components/guards never duplicate it. Stable errors need explicit recovery.
  Consume the one bootstrap recovery budget before awaiting refresh, carry it
  across credential revisions and coalesce refresh event/promise notifications.
  Session replacement cannot inherit old work or its pending redirects.
  Persist only the non-secret logout barrier metadata, scoped to the configured
  project. The acceptance-review correction in
  [ADR-0004](../../adr/0004-pei-015-browser-session-storage.md) separates the
  `{revision, blocked}` denial from a captured-revision acknowledgement; login
  never rewrites denial and restoration probes a disposable key. This is a
  physical representation refinement, not new credential persistence.
  Listen/read it for denial; keep credential synchronization
  with the SDK. Serialize per-tab explicit sign-in/sign-out intents, not SDK
  refresh. Timed-out indeterminate auth mutations stay recovery-gated until they
  settle or a document reload establishes a new lifetime. A storage failure
  cannot be silently treated as a durable logout barrier: fail closed locally,
  block local resumption, and surface the sanitized cleanup limitation. Reject
  startup when required storage/synchronization is unavailable; do not claim
  persistent/shared cleanup or cross-restart guarantees if storage writes fail.
- [x] **Run focused tests green**, lint and typecheck. Add the additional
  owner-check negative control described in Task 5 against this exact module;
  no alternate model of coordinator behavior is an acceptance substitute.
- [x] **Commit** as `feat: guard frontend session and credential ownership`.

## Task 4: Connect the two routes and secure same-origin transport

**Files:** Auth provider/view, layout/pages, Next config/proxy, component tests,
existing home/shell tests, initial `auth-support.ts` and `auth.spec.ts` login smoke,
Playwright config, CI synthetic config, frontend guide and README/start links.

**Interfaces:**

- `AuthProvider({children})` owns and disposes one coordinator. Use React's
  external-store subscription support with a stable initializing server snapshot;
  no SDK/browser storage construction during SSR. `useAuth()` supplies AuthState,
  signIn/retry/signOut and the current-session request action, no token or owner
  override. Root placement survives normal route changes.
- `AuthView({route: "login" | "app"})` renders the design's state/route table.
  Both existing root page and new login page remain neutral wrappers. Fixed
  `router.replace("/login")` / `router.replace("/")` only; no arbitrary return URL.
- Next config validates both public settings and `PEI_BACKEND_ORIGIN` at build/
  config load. Rewrite only `/api/v1/:path*` to a fixed validated backend origin.
  Reject upstream userinfo/query/fragment/path and insecure non-local origins
  where deployment policy requires TLS; private server-to-server origins follow
  DEPLOYMENT.md. Never derive the upstream from request input.
- Security-only `proxy.ts` supplies fresh nonce/CSP request and response headers
  for the HTML routes, paired with explicit dynamic rendering. No auth decision,
  provider refresh, private RSC data, cookies-as-authority or API route handlers.

- [x] **Write failing component/browser expectations.** Loading/initialization
  never renders private children; unauthenticated `/` replaces once to login;
  authenticated login redirects only after `/me`; temporary/conflict/error stays
  put. Controlled deferred bootstrap proves no private flash/redirect loop.
  Password form has labels, appropriate autocomplete, keyboard submit, disabled
  pending state, no duplicate submission and cleared password after completion.
  Recovery has safe fixed text, retry cooldown and usable logout. Multi-ledger
  shell preserves order without selecting/inferring Personal. Refresh keeps the
  visible shell continuously mounted. Logout clears before its promise settles;
  back/forward/pageshow must revalidate rather than reveal a restored stale shell.
- [x] **Run red:**
  `pnpm --filter frontend test -- tests/unit/home.test.tsx tests/unit/auth-view.test.tsx`.
- [x] **Implement minimal UI and transport.** Use semantic Tailwind controls,
  visible focus, accessible busy/live/error messaging and React Hook Form.
  Do not add financial navigation. Reconcile page lifecycle safely: a restored
  document takes fresh restoration ownership; ordinary navigation or same-session
  refresh does not blank the shell. Never store MeResponse in child state.
  Add production CSP per design §13 (self/provider connect sources, script nonce,
  object/base/frame restrictions). Verify actual styles; keep HMR/eval exceptions
  development-only. Preserve API status/body/no-store/Bearer challenge through
  rewriting. API proxy adds no identity headers or token logging.
- [x] **Update safe runner/config documentation.** CI/build uses synthetic public
  values and a loopback test backend origin, never hosted credentials. Explain
  `frontend/.env.local` versus root names-only `.env.example`, build-time public
  variables, local/XPS/cloud origin distinctions, selected sign-in, SDK exception,
  session generation versus revision, logout limitations and current-session API
  usage. Disable Playwright trace/HAR/video and unsafe screenshots for auth
  flows before running them; no storage-state persistence or raw request dumps.
- [x] **Run green component tests and `make check-frontend`.** Verify missing/
  invalid config fails build with a fixed sanitized message. Run production
  `pnpm --filter frontend test:e2e` with a minimal real-SDK login/logout smoke
  and provider HTTP interception added in this task (Task 5 expands them);
  retain desktop/mobile responsive/focus/no-overflow checks from the old smoke.
  Require nonce-protected scripts to execute without CSP/hydration errors and
  neutral HTML/RSC to contain no private data. Check an upstream redirect cannot
  forward Bearer to a different origin. Do not weaken CSP to pass tests.
- [x] **Commit** as `feat: connect login and authenticated shell` once its
  component/build and production smoke checks pass. Task 5 expands those flows.

## Task 5: Prove browser, backend, race and privacy acceptance

**Files:** E2E support/specs, dedicated backend Playwright config/spec,
`backend/tests/frontend_session_e2e.py`, minimal tenant helper extension/tests,
CI integration steps and validation/ticket records.

**Interfaces and ownership:**

- `auth-support.ts` supplies provider HTTP interception for the installed SDK,
  deferred `/me` gates, and safe response/log/DOM assertions. It never injects
  coordinator state, patches app globals, bypasses signatures or creates
  production test switches. Helpers accept synthetic actor/session fixtures;
  no captured values in their error messages.
- Add `TenantScenario.reserve_personal_provisioning() -> ContextManager[str]`
  only to support a browser making the first real `/me`. It reserves a fresh
  absent synthetic subject and reconciles its committed graph on exit, including
  when the browser fails, using the existing reserved-subject exact-key capture
  and ambiguity checks. The existing `commit_personal_via_me` reuses that small
  context while retaining response validation and engine checks. No general
  adoption of arbitrary existing user graphs or broad cleanup is introduced.
- `frontend_session_e2e.py` explicitly runs `test_browser_backend_session_flow`.
  It consumes existing guarded PostgreSQL, signing, clock, scenario and settings
  fixtures; starts a test-created real FastAPI app with mocked JWKS transport and
  the existing test-local role probes; binds a loopback socket and waits for
  readiness with a bounded event. No identity/dependency override.
- This pytest test owns an ephemeral private fixture file containing locally
  signed synthetic tokens and expected actor data for Playwright. Pass its path,
  never token contents, to the test process; never put tokens in command lines,
  URLs, NEXT_PUBLIC config, reports or logs. Delete it and stop child processes in
  `finally`. Create it in test-owned temporary storage with restrictive owner-only
  permissions where supported; verify those permissions and final deletion.
  Only test runner code reads it; production Next code has no fixture
  path handling. Do not print assertion payloads containing that data.
- Build Next with the test-owned backend origin, then run
  `pnpm --filter frontend exec playwright test --config playwright.backend.config.ts`.
  That config targets `tests/backend`, uses the real production server, both
  existing viewport profiles and safe artifacts. Align browser/provider expiry
  with the accepted backend test clock. Token verification and membership/
  provisioning queries remain real PostgreSQL operations.

- [x] **Write real-SDK browser tests.** `auth.spec.ts` covers login → bearer `/me`
  → shell → logout; persisted session reload; invalid credentials; 503 preserves
  provider state with explicit retry; stable 409; definitive refresh loss;
  same-session token refresh preserves the shell with no extra `/me`; initial
  bootstrap refresh supersedes old credentials. Use two pages in one context
  for login/logout/refresh synchronization and stale `/me` after another tab
  logs out. Reject/hang provider logout to prove barrier persistence after
  reload; storage/barrier failures are explicit, sanitized and never sign the
  UI back in. Test foreground/pageshow and root disposal, not sleeps to imply
  overlap. Record exact call counts and gate order.
- [ ] **Run each new browser case red** against the production build with
  synthetic configuration. Finish the small network/gate helpers and run green;
  do not replace the actual SDK with a browser-global fake to make tests pass.
  Execution note: some Task-5 regressions were initially green against completed
  Tasks 2–4. This literal red-first item is not claimed complete; actual fixture
  failures and the three required production sensitivity controls are recorded
  in validation, without manufacturing defects to force every first run red.
- [x] **Write and run reserved-subject helper tests red/green.** Cover absent
  subject/no request, successful real `/me`, response failure after commit,
  ambiguous graph rejection, and another scenario surviving cleanup. Run
  `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_tenant_harness_http.py -q`
  against a fresh guarded database. Preserve existing PEI-014 regression cases.
- [x] **Write the browser-to-backend acceptance test.** Reserve a fresh subject,
  prove no local User before browser login, then observe exactly one local user,
  Personal ledger, owner membership and 21 categories after the browser's `/me`.
  Reload preserves the same returned local IDs; logout clears the browser only.
  A/B sessions, including deliberately colliding display metadata, receive their
  own `/me`; switching accounts rejects the deferred old result. Direct committed
  fixtures supply shared viewer/editor/owner memberships for role probes.
  Changing displayed/local role data cannot change real 403/404; authenticate
  and invoke the real client from a component test with edited display state,
  and exercise the same unchanged bearer through the real backend probe path.
  Missing/invalid signatures yield 401, authorization denials have no Bearer
  challenge, and Next preserves required error/no-store headers. Assert production
  app routes/OpenAPI still lack test probes. No new production API is added.
- [x] **Run real integration red/green:**
  `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_session_e2e.py -q`
  with a new guarded database, installed frontend dependencies and Chromium.
  The Python test must fail, not skip/pass, if its child browser run fails or the
  precise integration prerequisites are absent. Tests outside the ordinary glob
  are still mandatory acceptance and CI checks.
- [x] **Add mutation/sensitivity evidence.** In a disposable copy or a temporary
  source patch always restored in `finally`, remove the actual coordinator's
  response-owner predicate. Run the ignored-abort late-A-result test and require
  failure for stale state, not an unrelated error. Separately omit actual Bearer
  attachment and require the real-backend bootstrap test to fail with 401.
  Also make an ordinary refresh advance generation/clear MeResponse and require
  `refresh_keeps_authenticated_me_and_shell` to fail. Restore the exact sources
  before final green validation; no mutation hooks or weaker branches remain.
- [x] **Verify privacy on failures.** Inspect DOM text/attributes/HTML, captured
  console errors and thrown application errors/causes for access-token,
  refresh-token and password sentinels. Assert absence using booleans/counts so
  failures themselves do not print them. Capture only sanitized runner output;
  no automatic failed-page HTML, provider payload or request dump attachments.
- [x] **Wire CI and run final checks below.** Keep existing tool/action pins.
  Add PostgreSQL 17 using the repository's pinned image to the integration run,
  an explicitly created empty `pei_*_test` database, existing uv/backend tooling
  and the explicit Python/browser command. Keep portable backend checks; add
  full PostgreSQL regression without weakening guards. Use separate fresh
  databases for separate pytest invocations. No hosted provider credentials or
  new deployed infrastructure service is required.
- [x] **Write actual sanitized validation evidence and commit** as
  `test: prove frontend session and backend integration`. Link the auth guide,
  approved design/plan and validation from PEI-015/start docs. Mark implemented/
  awaiting acceptance only when accurate; do not mark user acceptance yourself.

## Final acceptance checks and handoff

Run after the last code change, with synthetic frontend configuration and a fresh
guarded database for the PostgreSQL invocation:

```sh
pnpm install --frozen-lockfile
make check-frontend
pnpm --filter frontend test:e2e
make lint-backend
make typecheck-backend
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests -q
# Set PEI_TEST_DATABASE_URL to a second fresh guarded database before this run.
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_session_e2e.py -q
git diff --check
```

Require frontend unit/component tests, production build and both Playwright
viewports to pass. The two final PostgreSQL commands include all PEI-011–014 tests and
the explicit real-browser integration test: **zero required skips/xfails**.
Record actual results; the historical PEI-014 count is not new evidence. Recheck
the final dependency diff: only the security patch, its required transitive
changes and the three approved new auth libraries/dependencies may be present.

Record the mutation failures and restored green results separately. Verify
production routes remain the two frontend views and accepted backend APIs, with
no test probes, new financial endpoints, authentication overrides or raw
credential artifacts. Review the implementation against each design §15–17
acceptance obligation, particularly the two different ownership checks.

Live-provider acceptance is distinct: with an available nonproduction Supabase
account, manually verify password sign-in, reload, refresh and logout using the
configured issuer/audience/JWKS and frontend origin. Do not copy credentials into
the repository or evidence. If unavailable, explicitly report live-provider
validation as outstanding; mocked-provider and real-FastAPI tests do not prove
hosted provider/project configuration or private-device connectivity.

The resulting acceptance report must demonstrate both:

```text
login → provider session → real bearer /me → shell → logout → no private state
persisted session → reload → fresh /me → same backend local user/ledger state
ordinary token refresh → same session generation + same MeResponse + uninterrupted shell
superseded session/credential response → discarded before publication
```

No additional design decision needs approval. The user authorized implementation
of Tasks 1–5 after recording the required clarification above. Stop after PEI-015;
no PEI-016+ work or automatic merge/push is authorized.
