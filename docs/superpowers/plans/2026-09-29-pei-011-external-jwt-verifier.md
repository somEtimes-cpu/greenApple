# PEI-011 External JWT Verifier Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task, only after explicit implementation authorization. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Establish the backend authentication boundary from an untrusted bearer
token to a verified, provider-neutral external identity.

**Architecture:** One Supabase verifier and asynchronous JWKS cache per application
process, with PyJWT/cryptography handling signatures and httpx handling bounded
retrieval. A reusable HTTP dependency extracts credentials and translates typed
failures; no database or provisioning behavior is involved.

**Tech Stack:** Repository Python `>=3.12,<3.13`, FastAPI, Pydantic v2,
PyJWT with cryptography, async httpx, uv, pytest, Ruff, strict mypy.

**Spec:** [Approved PEI-011 design](../specs/2026-09-28-pei-011-external-jwt-verifier-design.md),
including the 2026-09-29 zero-eligible-key amendment.

**Authorization:** Design APPROVED. Design decisions remaining NONE.
Implementation AUTHORIZED on 2026-09-29 for Tasks 1–5 only. The approved
clarification requires Retry-After 1 for in-flight waiter timeout without a
completed cooldown, continued shared refresh without refetch, and propagation
of task/request cancellation (never HTTP 500).

**Execution status:** Tasks 1–5 implemented in order. Full backend verification
with disposable PostgreSQL after review corrections: 181 passed; Ruff lint/format
and strict mypy passed.
See delivery report and git history for final review corrections and commit.

## Global constraints

- Implement PEI-011 only; no `/me`, provisioning, ledger authorization, frontend
  sessions, categories, product endpoints, database access, or migrations.
- Single immutable issuer/audience/JWKS trust tuple; issuer changes require an
  explicit identity migration because PEI-010 has globally unique `auth_subject`.
- ES256/RS256 only. HS256 fallback is intentionally unsupported.
- Require exp/iat, validate optional nbf, default 30-second skew;
  `role=authenticated` and boolean `is_anonymous=false`.
- Default local TTL 300 seconds; cooldown 30 seconds after every completed
  attempt; no stale-after-expiry; one refresh task per process.
- Zero eligible keys is a provider/configuration failure, never a successful
  empty snapshot. Do not replace or extend a previous snapshot on failure.
- Malformed request → 400; invalid credential → 401; unavailable verification
  → 503; unexpected defect → 500. Invalid configuration fails initialization.
- No tokens, sensitive claims, raw kid, or exception input values in logs.
- No live Supabase, credentials, network, Redis, or database required by new auth
  tests. Existing PostgreSQL acceptance stays authoritative for PEI-010.
- Approved design §§2–10 supply all exact field, algorithm, claim, URL, cache,
  timeout, size, setting, logging, and response rules; they are not optional.

## Review focus

1. A fresh cached key survives a failed refresh, but never its original expiry;
   test empty and entirely ineligible JWKS as failures (Task 2).
2. Cancellation of the request that initiated a fetch must not strand or cancel
   the shared task; all-waiters-gone failures must also be observed (Task 2).
3. Clock changes or a long JWKS wait must not turn an expired token into an
   identity or change monotonic cache deadlines (Tasks 2–3).
4. Duplicate raw Authorization fields must not be hidden by framework header
   parsing, and OpenAPI integration must not change error semantics (Task 4).
5. Required startup configuration must not introduce network-dependent liveness
   or a CI-only auth bypass (Tasks 4–5).

## Repository baseline and file map

Read `AGENTS.md`, `CODEX_START_HERE.md`, relevant `DESIGN.md`,
`V1_ENGINEERING_SPEC.md`, `SECURITY.md`, `DEPLOYMENT.md` for startup documentation,
and PEI-011 in `IMPLEMENTATION_PLAN.md` before execution. Inspect status and
preserve unrelated changes. Accepted PEI-010 baseline:
`4c2beb2d7a7ac6e3dd7ca4b37b898739e1bc6b5d`.

Current `app/main.py` has only `/health/live`; there is no auth/settings/error
framework to reuse. httpx 0.28.1 is currently a dev dependency. Use existing
pytest and standard-library `asyncio.run` for async test scenarios; do not add
an async pytest plugin or provider SDK just for this ticket.

| File | Planned responsibility |
|---|---|
| `backend/app/auth/__init__.py` | Package marker; no registry or import-time initialization. |
| `backend/app/auth/identity.py` | ExternalIdentity, IdentityVerifier Protocol, typed failures. |
| `backend/app/auth/settings.py` | Immutable AuthSettings and environment parsing/validation. |
| `backend/app/auth/jwks.py` | Internal bounded retrieval, eligible keys, snapshot, single-flight cache. |
| `backend/app/auth/supabase.py` | Header policy, signature/claims verification, metadata normalization. |
| `backend/app/auth/http.py` | Raw bearer extraction, dependency, error envelope/challenges. |
| `backend/app/main.py` | Application factory/lifespan; preserve `app.main:app` and liveness. |
| `backend/tests/conftest.py` | Synthetic settings, local RSA/EC keys, signing/JWKS and clock fixtures. |
| `backend/tests/test_auth_settings.py` | Contracts and strict configuration tests. |
| `backend/tests/test_auth_jwks.py` | Fetch limits, cache, rotation, concurrency, cancellation tests. |
| `backend/tests/test_auth_verifier.py` | Real signatures, claims, identity and metadata tests. |
| `backend/tests/test_auth_http.py` | Test-only protected route, errors, lifecycle, logging tests. |
| `backend/tests/test_health.py` | Explicit fake settings; network-independent liveness regression. |
| `backend/pyproject.toml`, `uv.lock` | Pin approved JWT dependency and move httpx to runtime. |
| `.env.example`, `README.md` | Setting names and documented startup/test/rotation behavior. |
| `.github/workflows/ci.yml` | Synthetic settings for the existing API boot smoke step only. |

No changes to models, Alembic, PostgreSQL safety guards, Compose services,
frontend, Makefile targets, or infrastructure initialization scripts are needed.
The design and this plan should accompany the eventual implementation history.

Execute Tasks 1 → 2 → 3 → 4 → 5. Test each slice before its commit. Write tests
first and observe the actual result; do not manufacture a failing acceptance
run or weaken tests to force a red/green sequence.

### Task 1: Identity contract and validated configuration

**Files:** Create auth package marker, `identity.py`, `settings.py`,
`test_auth_settings.py`; modify `backend/pyproject.toml` and `uv.lock`.

**Interfaces:**

- `IdentityVerifier`: `async verify(self, bearer_token: str) -> ExternalIdentity`.
- `ExternalIdentity`: frozen, strict Pydantic model with issuer, subject,
  timezone-aware UTC expires_at, optional email and display_name; exact §2 bounds.
- `AuthenticationError(code: Literal["authentication_required", "invalid_request", "invalid_token"] = "invalid_token")`;
  store only a fixed code, never token/claim/library exception text.
- `IdentityProviderUnavailable(retry_after_seconds: int)`; safe typed provider
  failure, with a bounded positive retry interval supplied by cache state.
- `AuthSettings.from_environment() -> AuthSettings`: immutable validated settings
  with snake_case fields corresponding to design §8 environment variables.

- [ ] Add exact-boundary tests for settings and the identity model. Required
  settings absent/empty, unknown provider/algorithm, bad URL origins/suffixes,
  userinfo/query/fragment, and invalid numeric ranges must fail without network.
  Validate cross-field cooldown ≤ TTL and connect timeout ≤ total timeout.
- [ ] Assert defaults: algorithms `{ES256, RS256}`, skew `30`, TTL `300`,
  cooldown `30`, connect `2`, total timeout `5`. Subject length 255 succeeds,
  256 fails; blank/non-string subject and naive expiration fail; model mutation
  fails. Email/display limits are 320/255; no raw claims or local IDs in output.
- [ ] Run the new tests; record observed missing behavior. Implement contracts
  and settings using installed Pydantic plus explicit environment parsing; no
  pydantic-settings dependency. Preserve exact issuer strings rather than URL
  normalization. Parse numeric env strings deliberately, not booleans/coercions.
- [ ] Resolve and pin a compatible maintained `PyJWT[crypto]` release at execution
  time; retain the existing httpx version while moving it to runtime dependencies.
  Regenerate `uv.lock` with uv, inspect only expected dependency changes, and
  synchronize the frozen environment. Do not hand-edit lock entries.
- [ ] Run `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_auth_settings.py -q`
  and `make lint-backend typecheck-backend`. Expected: all pass.
- [ ] Commit the listed Task 1 files: `feat(auth): define external identity and verifier settings`.

### Task 2: Bounded JWKS retrieval and concurrency-safe cache

**Files:** Create `jwks.py`, `test_auth_jwks.py`, and shared test fixtures in
`backend/tests/conftest.py`.

**Interfaces:**

- `JwksCache(settings: AuthSettings, client: httpx.AsyncClient, *, monotonic: Callable[[], float] = time.monotonic)`.
- `async JwksCache.get_key(kid: str) -> jwt.PyJWK`: return only a fresh eligible
  parsed key with trusted algorithm binding; raise AuthenticationError for an
  absent key in a successful fresh snapshot, IdentityProviderUnavailable for a
  required failed/unavailable fetch, and preserve unexpected defects.
- `async JwksCache.aclose() -> None`: cancel/join its refresh task, not the
  externally owned client. The application closes the client afterwards.
- Private immutable snapshot: bounded key mapping, generation, monotonic expiry.
  State also holds one lock/task, attempt outcome and next allowed attempt time.

- [ ] Build session-reusable synthetic EC P-256 and RSA keys and public JWKS
  fixtures. Use httpx MockTransport with a request counter, controlled monotonic
  time and asyncio events. Keep all events/locks/client use within one event loop
  per scenario; do not share a running cache across separate `asyncio.run` calls.
- [ ] Add tests for HTTP 200-only, TLS/DNS/timeout errors, redirects/429/5xx,
  malformed/duplicate JSON members, streaming 64-KiB bound, compressed response
  rejection, 16-key cap, missing keys, private/malformed/ambiguous eligible keys,
  unsupported/encryption keys, EC curve and RSA 2048–4096-bit bounds. Check use,
  key_ops, algorithm binding and zero eligible keys exactly as design §§4.2–5.
- [ ] Add cache tests: fresh reuse makes one request; at expiry it cannot use old
  keys; TTL starts at successful completion; reads/failures do not extend it;
  replacement removes keys rather than merging; instances never share trust.
  Empty and entirely ineligible JWKS each produce provider failure, preserve an
  old snapshot only until its original expiry, and enter the failure cooldown.
- [ ] Add event-coordinated concurrency tests: 50 cold callers → one fetch;
  50 same/different unknown kids after cooldown → one fetch; immediate repeated
  unknown kids → no fetch; exactly at cooldown → one new attempt; fresh known
  key returns while another refresh is blocked; failed burst → one fetch and
  provider failures for all callers dependent on it. No per-kid negative cache.
- [ ] Add cancellation/deadline tests: cancel initiating waiter and another
  waiter independently; surviving caller succeeds with one request. Cancel all
  waiters then fail the fetch: no unobserved-task exception, in-flight state
  clears, cooldown applies, next eligible attempt recovers. Test shutdown,
  unexpected defects, total deadline and an expired snapshot after waiting.
- [ ] Run tests, then implement the design §6 decision table with under-lock
  generation/attempt rechecking. Do I/O outside the lock, shield the shared task
  from individual cancellation, bound each wait, and observe task completion
  even if no waiters remain. Use one total fetch deadline through body parsing,
  no automatic retries, redirects, proxy inheritance, or TLS bypass. Library
  public-key parsing/crypto only; no custom signature implementation.
- [ ] Run `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_auth_jwks.py -q`
  plus `make lint-backend typecheck-backend`. Expected: all pass without network.
- [ ] Commit the listed Task 2 files: `feat(auth): add bounded single-flight JWKS cache`.

### Task 3: Supabase verification and normalized identity

**Files:** Create `supabase.py`, `test_auth_verifier.py`; extend shared fixtures
with locally signed token builders and a fixed UTC clock.

**Interfaces:**

- `SupabaseIdentityVerifier(settings: AuthSettings, cache: JwksCache)` implements
  `async verify(self, bearer_token: str) -> ExternalIdentity`.
- Uses Task 2 `get_key`; Task 1 contracts remain provider-neutral. No HTTP
  request objects, database imports, provider SDK, or local user/ledger lookup.

- [ ] Add real locally signed ES256/RS256 success tests asserting exact original
  subject/issuer and aware UTC expires_at, with no role, claims dictionary, token,
  local user ID or ledger ID in the returned model.
- [ ] Add rejection tests for tampered signature/payload, none/HS256/public-key
  HMAC confusion, unsupported alg, missing/blank/overlong kid, bad typ,
  embedded jwk/jku/x5u, unsupported crit/b64, invalid compact form and 16-KiB
  limit. Preflight failures make zero fetches; bad known-key signatures never
  refresh. Test declared and inferred JWK algorithm/key mismatches.
- [ ] Parameterize design §4.3 issuer/audience/subject and strict time checks:
  aud string/list and malformed members; exp/iat required, optional nbf;
  reject bool/string/fractional/null/out-of-range times, wrong ordering and
  boundary expiry; assert `now == exp + 30` rejects and `iat/nbf == now + 30`
  can pass with valid ordering. Use representable-range boundary values.
- [ ] Test user-token profile and metadata: only authenticated/nonanonymous
  user tokens accepted; missing/malformed role/is_anonymous fail. Missing,
  malformed, blank and overlength optional metadata become None; name fallback
  works. Metadata roles and local IDs never grant permissions or alter subject.
- [ ] Add signed rotation tests A → A+B → B: B appears after one allowed refresh;
  overlap accepts both; B-only publication removes A; B during cooldown rejects
  until refresh is allowed. Known-key wrong signatures and same-kid replacement
  do not force refresh. Failure/zero-eligible snapshots do not publish new trust.
- [ ] Add token-expiry-during-JWKS-wait and independent wall/monotonic clock tests.
  Freeze the pinned JWT library's time source in a single test helper if needed;
  do not disable exp/signature verification or add a production bypass hook.
- [ ] Run tests; implement bounded header inspection, key resolution, PyJWT
  signature/issuer/audience/time verification, strict claim checks and metadata
  normalization. Translate only known credential failures into AuthenticationError;
  provider failures and defects keep their distinct types. Never trust claims
  for identity before signature success or construct token-derived fetch URLs.
- [ ] Run `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_auth_verifier.py backend/tests/test_auth_jwks.py -q`
  plus `make lint-backend typecheck-backend`. Expected: all pass.
- [ ] Commit the listed Task 3 files: `feat(auth): verify Supabase access tokens and normalize identities`.

### Task 4: HTTP boundary, lifecycle and safe diagnostics

**Files:** Create `http.py`, `test_auth_http.py`; modify `main.py`,
`test_health.py`, and fixtures as needed.

**Interfaces:**

- `extract_bearer_token(request: Request) -> str`: inspect raw headers; raise
  AuthenticationError with the fixed missing/malformed credential code.
- `async get_external_identity(request: Request) -> ExternalIdentity`: use the
  lifespan-owned verifier from application state, never instantiate one per request.
  Register bearer OpenAPI metadata without letting framework parsing replace
  raw-header checks or alter the approved status/challenge contract.
- `create_app(*, auth_settings: AuthSettings | None = None, auth_transport: httpx.AsyncBaseTransport | None = None) -> FastAPI`.
  Normal startup reads env settings in lifespan when none were supplied. Tests
  supply validated settings and mocked transport. Preserve `app = create_app()`.

- [ ] Add a protected route only in the test application, returning normalized
  identity via the real dependency/verifier. Test raw duplicate headers, even
  identical duplicates, and framework-combined values; missing/wrong scheme,
  case-insensitive Bearer, multiple ASCII spaces, invalid whitespace/control/
  comma/extra components, oversize token and query/cookie/apikey-only attempts.
  Assert invalid credentials never reach the test route body.
- [ ] Assert exact design §7 envelope/status/challenge for 400/401/503/500,
  empty details, safe fixed messages, positive bounded Retry-After derived from
  cooldown, and no invalid-token challenge for 503. Inject network failure,
  zero eligible keys and an unexpected defect through the real path. Do not
  replace JWT verification with a mock returning an identity.
- [ ] Test lifecycle: two requests share one cache/client; distinct app lifespans
  do not share state; cleanup joins tasks before closing client. Missing/invalid
  env settings fail startup without leaking validation inputs. Valid fake config
  starts and serves `/health/live` with zero JWKS calls even during provider
  outage. Importing the module does not fetch keys or read required env eagerly.
- [ ] Capture logging and error responses using sentinel tokens, sub/email/kid
  and malformed provider payloads. Assert sentinels, headers, raw claims, token
  hashes and exception representations never appear. Provider failures log once
  per refresh, not per waiter. Test success, credential rejection, provider failure,
  abandoned task failure and unexpected defect paths; use generated request IDs
  and fixed reason codes only, no attacker-controlled log/metric labels.
- [ ] Run tests, then implement extraction, narrowly scoped auth error mapping,
  lifespan ownership and safe diagnostics. Keep cancellation semantics intact;
  do not turn all exceptions into 401. Disable sensitive wire/debug diagnostics
  on this path. Add no logging backend, metrics service, audit table or global
  application rewrite. Confirm OpenAPI describes bearer auth on the test route
  and does not mark liveness protected.
- [ ] Run `uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_auth_http.py backend/tests/test_health.py -q`
  plus `make lint-backend typecheck-backend`. Expected: all pass without network.
- [ ] Commit the listed Task 4 files: `feat(auth): wire bearer verification into the HTTP boundary`.

### Task 5: Startup documentation, CI compatibility and final acceptance

**Files:** Modify `.env.example`, `README.md`, `.github/workflows/ci.yml`;
review the complete PEI-011 diff and retain the design/plan artifacts.

**Interfaces:** Existing `app.main:app`, `/health/live`, and Makefile commands
remain the user/CI entry points; no new service or public product endpoint.

- [ ] Add the design §8 AUTH_* names with blank values to `.env.example`.
  Document required settings versus optional defaults in README, including
  exporting env values for host startup (uvicorn does not implicitly load this
  file). Blank optional numeric values are invalid; omit them to use defaults.
  Correct the existing claim that API startup requires no environment variables.
  Clarify infrastructure-only startup still needs only infrastructure settings.
- [ ] Document public versus secret data, no signing/service-role secret required,
  HS256 unsupported, exact issuer migration rule, local/upstream rotation delays,
  failure semantics, no stale cache and revocation limitations. Explain test-only
  synthetic endpoints cannot authenticate real users; no live credentials enter CI.
- [ ] Give only the CI API boot step explicit non-secret settings:
  `AUTH_PROVIDER=supabase`, `AUTH_ISSUER=https://auth.example.invalid/auth/v1`,
  `AUTH_AUDIENCE=authenticated`, and matching issuer-suffixed `AUTH_JWKS_URL`.
  Tests inject their own settings; do not add global production defaults or
  weaken startup validation. Do not change frontend CI or add a Supabase service.
- [ ] Run the complete verification sequence from the repository root:

  ```sh
  uv sync --frozen --all-packages --group dev
  uv lock --check
  make check-backend
  uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_auth_settings.py backend/tests/test_auth_jwks.py backend/tests/test_auth_verifier.py backend/tests/test_auth_http.py -q
  uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_migrations.py backend/tests/test_identity_models.py -q
  ```

  Expected: frozen lock consistent, Ruff lint/format and strict mypy pass,
  all new auth tests and SQLite smoke tests pass. Report PostgreSQL skips in
  the default run; never describe skipped PostgreSQL tests as verified.
- [ ] Run existing PostgreSQL integration tests against a separately provisioned,
  disposable local `pei_*_test` database via `PEI_TEST_DATABASE_URL`, then rerun
  `make check-backend` with that environment. Preserve the suspicious-target and
  empty-schema guards, including the pgdata regression. Refuse a populated target;
  do not clean it. No schema change is planned. Record actual pass/skip counts;
  if PostgreSQL cannot be run, report that gap instead of claiming full validation.
- [ ] Reproduce the existing CI API boot/curl liveness check with the synthetic
  settings above; assert `{"status":"ok"}` without a JWKS request. Stop only the
  process started for this smoke check. Never use a live Supabase project here.
- [ ] Inspect `git diff --check`, status, lockfile changes and the final diff
  against `4c2beb2d7a7ac6e3dd7ca4b37b898739e1bc6b5d`. Match every design §10 case
  to tests, inspect log/error paths, and confirm no model/migration, provisioning,
  ledger authorization, frontend or other PEI-012+ changes. Resolve actual failures
  before delivery; do not count planned commands as evidence.
- [ ] Commit only the scoped documentation/CI changes and design/plan artifacts:
  `docs(auth): document verifier configuration and acceptance checks`.
  Record the exact delivered commit with `git rev-parse HEAD` and final status.
  Summarize changed files, actual checks/counts/skips and any deviation. Stop
  after PEI-011; do not start PEI-012.

## Plan review and execution gate

Coverage: design §§1–2 → Tasks 1/4; §3 → Task 4; §4 → Tasks 1–3;
§§5–6 → Tasks 2–3; §7 → Tasks 2/4; §8 → Tasks 1/4/5;
§9 → Tasks 2/4; §10 → all test gates; §§11–12 → global constraints.
All five review-focus cases have assigned tests. No design decisions are reopened.

Execution is authorized for PEI-011 only; see git history for implementation and
the delivery report for actual validation results. PEI-012 remains out of scope.
