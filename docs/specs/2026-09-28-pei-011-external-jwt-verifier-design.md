# PEI-011 — External JWT Verifier

Status: Approved with the zero-eligible-key amendment recorded in §12.
Date: 2026-09-28
Approved: 2026-09-29
Baseline: accepted PEI-010, commit `4c2beb2d7a7ac6e3dd7ca4b37b898739e1bc6b5d`.

## 1. Objective and scope

Establish the backend trust boundary between an untrusted HTTP bearer token and
a verified external identity. Supabase Auth is the V1 issuer; callers depend on
a provider-neutral contract. A successful result means the configured issuer
signed a currently acceptable user access token for the configured audience.
It does not establish a local user, ledger membership, or permission.

This design covers verification, HTTP extraction, bounded JWKS retrieval/cache,
failure handling, configuration, and deterministic tests. It adds no database
queries or writes, schema changes, `/me` provisioning, ledger authorization,
frontend sessions, login flows, or PEI-012+ behavior. HTTP behavior is specified
for a reusable dependency and tests with a test-only protected route; PEI-011
does not need a new public product endpoint.

Repository authority: `AGENTS.md`, `CODEX_START_HERE.md`,
`V1_ENGINEERING_SPEC.md` §§2.4, 4–6.3, 8.4, 10, 32, 37, 42,
`SECURITY.md` §§2–6, 12–14, 17, 19, 25, and PEI-011 in
`IMPLEMENTATION_PLAN.md`. The deployment outage policy in `DEPLOYMENT.md` §8
forbids an authentication bypass. Relevant privacy requirements in `DESIGN.md`
remain unchanged.

The accepted `User` model has a local UUID `id`, a unique required
`auth_subject VARCHAR(255)`, and nullable email/display-name metadata.
Membership roles live in `ledger_memberships`, not in external token claims.
Consequently V1 trusts **one configured issuer per deployment**. Return the
issuer as well as the subject, but do not change the schema here. Changing the
issuer on an existing database is an identity migration, not an ordinary
configuration edit: the same subject string from another issuer must never be
silently associated with an existing user. Concurrent multiple issuers would
require an approved mapping/schema change in a separate ticket.

## 2. Contracts and ownership

Retain the engineering spec's interface:

`IdentityVerifier.verify(bearer_token: str) -> ExternalIdentity`, asynchronous,
expressed as a Python `Protocol`. It accepts only the token, without the
`Bearer` prefix or an HTTP request. The implementation either returns a fully
verified identity or raises a typed failure; it never returns a partial identity
or `None` on verification failure.

`ExternalIdentity` is a frozen Pydantic v2 model with strict fields:

| Field | Meaning |
|---|---|
| `issuer: str` | Exactly the trusted issuer matched during verification. |
| `subject: str` | Original verified `sub`, 1–255 characters, not blank; no coercion, trimming, case folding, or UUID conversion. |
| `expires_at: datetime` | Verified expiration as a timezone-aware UTC datetime. |
| `email: str \| None` | Optional bounded profile metadata, at most 320 characters. |
| `display_name: str \| None` | Optional bounded profile metadata, at most 255 characters. |

Do not expose the raw token, a generic claims dictionary, provider roles,
ledger/user IDs, or an authorization decision in this result. The verified
claims dictionary is transient within the adapter. Subject is the identity key;
email is not an identity key or evidence of verified ownership.

Approved implementation shape, without introducing a plugin registry or generic
OAuth framework:

- Contracts and typed errors in the auth package.
- One `SupabaseIdentityVerifier` implementing the protocol, with a small internal
  JWKS cache and verification policy. Another provider can later implement the
  protocol without changing its consumers.
- An HTTP dependency extracts credentials, calls the verifier, and maps typed
  errors to the API error envelope. It has no database dependency.
- One verifier/cache and reusable `httpx.AsyncClient` per application process,
  constructed and closed in FastAPI lifespan. Never instantiate a cache for
  every request. Tests inject settings, transport, and clocks.

Use PyJWT with its cryptography extra for JWS/key handling, and promote the
existing httpx dependency to runtime use. Pin supported versions and update
`uv.lock` during implementation. Application code supplies policy and async
cache coordination; it does not implement signature algorithms. Avoid a
second, potentially longer-lived signing-key cache layered on top of the JWKS
cache. PyJWT documents explicit algorithm selection and separate cache layers
in its [API reference](https://pyjwt.readthedocs.io/en/latest/api.html).

## 3. HTTP credential extraction

Inspect the raw header list so duplicate `Authorization` fields cannot be
silently collapsed or resolved by picking the first value. Accept exactly one
`Authorization: Bearer <token>` header. Scheme matching is case-insensitive;
allow one or more ASCII spaces between scheme and token. After ordinary outer
HTTP whitespace handling, the credential itself must contain no whitespace,
commas, control characters, or extra components.

Read no credentials from cookies, query strings, form bodies, `apikey`, forwarded
identity headers, or client-supplied user IDs. A query-only token therefore
cannot authenticate a request. Do not reflect malformed input in responses.
Limit the bearer token to 16 KiB before decoding, including for direct calls to
the verifier. Accept only a compact signed JWT with three nonempty segments;
encrypted, detached-payload, and unsigned tokens are unsupported.

Missing credentials or another authentication scheme produce a 401 Bearer
challenge. Duplicate/malformed bearer headers produce 400 `invalid_request`;
a well-formed bearer field containing an invalid JWT produces 401
`invalid_token`. These distinctions follow
[RFC 6750 §§2.1 and 3](https://www.rfc-editor.org/rfc/rfc6750.html#section-3).
Register an HTTP bearer security scheme in OpenAPI when wiring the dependency,
but do not rely on a framework default that conflates these cases.

## 4. Trusted configuration and token verification

### 4.1 Fixed issuer and key source

Configure issuer, audience, and JWKS URL at startup. Never derive a fetch URL or
trusted issuer from a token, even from a signed-looking header. V1 uses a
configured JWKS URL, not runtime OIDC discovery. Provider neutrality is the
verification contract and normalized identity, not arbitrary issuer discovery.

For hosted Supabase, the expected shapes are:

- Issuer: `https://<project-ref>.supabase.co/auth/v1`
- JWKS: issuer plus `/.well-known/jwks.json`
- Audience: `authenticated`

These are documented by Supabase's
[JWT guide](https://supabase.com/docs/guides/auth/jwts). Configure exact deployment
values; examples are not wildcard matches. Validate an HTTPS issuer/JWKS URL
without userinfo, query, or fragment, with the same origin and the Supabase
JWKS suffix. No redirects, arbitrary discovery URLs, or TLS-verification bypass.
Mocked transports can use synthetic HTTPS hosts in tests. Supporting a live
HTTP local-auth emulator or another provider's endpoint layout requires a later
explicit adapter/configuration decision.

### 4.2 Algorithm and key selection

Approved V1 allowlist: `ES256` and `RS256`, configurable only as a nonempty
subset of those two. Reject `none`, all `HS*`, and all other algorithms before
any network request. Supporting legacy Supabase HS256 would require a separate
design; never reuse a public key as an HMAC secret or silently fall back to
remote validation. Supabase describes asymmetric public keys and their JWKS
endpoint in its [signing-key guidance](https://supabase.com/docs/guides/auth/signing-keys).

Decode the protected header only for bounded routing and rejection. Require a
nonblank string `kid` of at most 128 characters and an exact allowed `alg`.
Never try every key if `kid` is missing. Treat `kid` only as a dictionary key,
never as a filename, URL, or query fragment. Reject embedded `jwk`, `jku`, and
`x5u` headers, unsupported critical headers, and `b64` extensions. Accept absent
`typ` or `typ=JWT`; reject other types. `typ` alone is not proof of token purpose.

Select exactly one eligible key by `kid` from the configured issuer's snapshot:

- `ES256`: EC public key on P-256.
- `RS256`: RSA public key, 2048–4096 bits.
- `use`, when present, must be `sig`; `key_ops`, when present, must permit
  verification and must not request signing. Private/symmetric material is
  never usable for this public-key verification path.
- A declared JWK `alg` must match its permitted key type and the token algorithm.
  When omitted, bind the key to the one algorithm above associated with its
  key type/curve. Pass the resulting trusted algorithm binding explicitly to
  the JWT library; do not let the token select arbitrary library algorithms.
- Duplicate eligible `kid` values make the JWKS response unusable. Do not
  resolve ambiguity by choosing the first key. Unsupported key types and
  encryption-only keys are ineligible; malformed eligible keys fail the fetch.

Verify the signature over the original compact token using the selected key.
An invalid signature with a known, fresh key is a 401 and **does not refresh
JWKS**. Providers must rotate using a new `kid`; same-ID key replacement is
discovered only by normal cache expiry. These policies apply the algorithm/key
binding and token-purpose principles in
[RFC 8725](https://www.rfc-editor.org/rfc/rfc8725.html).

### 4.3 Claims and user-token profile

Only signature-verified claims may form an identity. Require exact, case-sensitive
issuer equality; do not normalize token issuers or accept a project URL prefix.
Require `aud` to be either a nonempty string equal to the configured audience or
a nonempty list of nonempty strings containing it. Wrong types, missing values,
and mismatches fail. No wildcard audiences or coercion of numbers to strings.

Require `sub` to satisfy §2. Reject null, non-string, empty, all-whitespace, or
overlength subjects; preserve other valid strings exactly. A Supabase subject
normally looks like a UUID, but the provider-neutral identity does not depend
on that representation.

Approved stricter application time profile: require `exp` and `iat`; `nbf` is
optional but validated when present. Accept integer epoch seconds only, excluding
booleans, strings, null, fractional numbers, and nonfinite values. Bound them to
the nonnegative range representable by a UTC Python datetime. This is an
approved application restriction beyond JWT's general NumericDate format.
With UTC wall-clock time `now` and configured leeway `L`:

- Accept expiration only while `now < exp + L`; equality rejects.
- Require `iat <= now + L` and, when present, `nbf <= now + L`.
- Require `iat < exp` and `nbf < exp` when `nbf` is present.
- Default `L=30` seconds. Use library signature/issuer/audience/time validation
  plus strict type and ordering checks; do not disable signature verification.
- Re-evaluate time after any JWKS wait. A token can expire while awaiting keys.

There is no additional maximum token age/lifetime policy in PEI-011. Expiration
and optional not-before semantics come from
[RFC 7519 §4.1](https://www.rfc-editor.org/rfc/rfc7519.html#section-4.1); the required
claims, integer restriction, ordering, and leeway above are approved PEI policy.

For the Supabase adapter, additionally require verified `role=authenticated`
and boolean `is_anonymous=false`. Reject missing/invalid values and anon/service
tokens. This approved profile excludes anonymous sign-in and custom token hooks
that remove these claims. It identifies
the accepted kind of user token, not a PEI permission: never map this role to
`owner`, `editor`, or `viewer`. The documented provider claims are in
[Supabase's claims reference](https://supabase.com/docs/guides/auth/jwt-fields).
External Google ID tokens, refresh tokens, API keys, and tokens for another
Supabase project cannot substitute for this profile.

Optional metadata does not affect identity verification. Copy a bounded string
`email`, and the first usable string from `user_metadata.full_name` then
`user_metadata.name`, into the result. Missing, empty, whitespace-only, malformed,
or overlength metadata becomes `None`; do not truncate identity fields or coerce
objects to strings. Discard all other profile claims. Even signed profile metadata may be
user-editable and is untrusted display content. It grants no permissions,
account linkage, signup approval, or email-verification status.

## 5. JWKS retrieval and bounded cache

Fetch only the startup-validated JWKS endpoint with the shared async HTTP
client. Send no bearer token, cookies, or API key. Verify TLS, disable redirects
and automatic retries, and disable environment-derived proxy behavior for this
client. Approved bounds: 2-second connection timeout, 5-second total fetch
deadline including response reading/parsing, at most 64 KiB of decoded body,
and at most 16 JWK entries. Enforce the byte limit while streaming, not after
unbounded buffering. Request identity content encoding; reject unexpected
compressed responses to keep the size bound unambiguous.

Require HTTP 200 and a valid JSON object with a `keys` array. Reject duplicate
security-relevant JSON members, invalid eligible key material, and oversize
responses before cache publication. Zero eligible keys, including a well-formed
empty or entirely ineligible key set, is a provider/configuration failure, not a
successful trust snapshot. Do not publish it or replace/extend an existing
snapshot. Record the failed attempt and cooldown; callers needing unavailable
keys receive 503. Existing fresh known keys remain usable only until their
original expiry, as with other refresh failures. Emit a safe diagnostic for
operators; never fall back to HS256. HTTP errors, malformed payloads, or
ambiguous eligible keys are also provider failures, not evidence that a
presented token is bad.

Keep one immutable snapshot containing eligible parsed public keys, a generation
number, and a monotonic expiry. Default local TTL is 300 seconds. Expiry is
measured from successful fetch completion and is never extended by reads,
signature successes, failed refreshes, or provider cache headers. Publish a
fully validated replacement atomically; replace rather than union old/new keys.
No independent per-key LRU, verified-token cache, persistent cache, or map of
attacker-supplied negative `kid` entries is needed. Memory is bounded by the key
and response limits plus one refresh task.

On a refresh failure, retain an existing snapshot only until its original
expiry. Known keys may still authenticate using that fresh snapshot. Never
verify with stale keys after expiry. HTTP cache revalidation/ETags and background
refresh are unnecessary in V1; refresh is driven by a request that needs keys.

## 6. Concurrency, unknown keys, and rotation

Each process owns one shared refresh task, protected by a short async lock for
state changes. Network I/O occurs outside that lock. Store the last attempt
outcome and `next_refresh_allowed_at` on a monotonic clock. Default cooldown:
30 seconds after completion of **every** attempt, successful or failed,
including cold-start and expired-cache fetches. Do not key throttling by `kid`:
randomizing unknown IDs must not bypass it.

The key-resolution decision is:

| State | Action |
|---|---|
| Snapshot fresh and eligible `kid` present | Verify immediately; do not wait for another request's refresh. |
| Key unavailable, refresh already running | Await that same task; do not create another fetch. |
| Key unavailable, no refresh running, cooldown elapsed | Under lock recheck state, then create exactly one refresh task. |
| Cooldown active, last attempt succeeded, snapshot fresh and key absent | Reject as invalid token using that snapshot. |
| Cooldown active with no usable snapshot, or latest global refresh failed and the key remains unavailable | Report verification unavailable (503); no additional fetch. |

After joining or initiating one refresh, inspect its result once: successful
snapshot containing the key proceeds to verification; successful snapshot
without it gives 401; fetch/validation failure gives 503. There is no second
fetch inside the same verification call. Recheck snapshot freshness after the
wait; an already-expired snapshot gives 503, not stale verification. Under-lock
state rechecking must
include the observed generation/attempt so queued callers consume the finished
attempt rather than serially fetching the same unknown key.

Shield the shared fetch from cancellation of an individual waiting request.
The fetch still has its own total deadline; clear the task reference in a
finally path, record failure/cooldown, and permit recovery after cooldown.
Bound a verification call's wait to 5 seconds; timeout gives 503 without
canceling other waiters. Application shutdown explicitly cancels and joins any
outstanding refresh before closing the HTTP client. Unexpected task failures
remain internal errors for current callers and also enter cooldown so repeated
requests cannot spin up an uncontrolled series of attempts.

Implementation clarification (approved 2026-09-29): an individual wait timeout
returns `IdentityProviderUnavailable` with Retry-After 1 second when no
completed-attempt cooldown exists. Once an attempt completes, use its normal
remaining cooldown. The shared refresh continues and may publish successfully;
the timed-out request must not cause a second fetch. Task/request cancellation
propagates and must never be translated to an HTTP 500.

Examples to make the contract testable:

- Fifty simultaneous cold-cache requests cause one fetch, not fifty.
- Fifty requests with the same or different unknown IDs after cooldown cause
  one refresh. After a successful response, missing keys fail consistently;
  known-key traffic continues to use a still-fresh snapshot.
- A normal A → A+B → B rotation accepts overlap, discovers B through one
  eligible refresh, and removes A when the B-only snapshot is published.
- B appearing during cooldown may be rejected for up to 30 seconds locally.
  A failed refresh instead produces 503 for callers that need the missing key.
  This bounded delay is the deliberate cost of unknown-key storm protection.
- Bad signatures using known IDs never trigger refresh storms.

Coordination is per application process, not fleet-wide. With W workers, at
most W refreshes can run concurrently, and each worker starts at most one new
attempt per cooldown. This is an explicit V1 limit; there is no Redis lock or
shared auth cache. Large fleets or untrusted public traffic need separate
admission/rate-limit work, not unbounded per-request refresh retries here.

Supabase documents a 10-minute edge JWKS cache. A local refresh may still receive
an older key set; do not defeat throttling with retry loops or random query
parameters. Publish standby keys before rotation and allow upstream plus local
cache propagation. Local cache clearing/restarting all workers does not clear
Supabase's edge cache. See
[Supabase signing-key operations](https://supabase.com/docs/guides/auth/signing-keys).

Local verification cannot detect immediate logout, account disablement, session
revocation, or a compromised key still present in upstream/local caches. A token
may remain acceptable until its expiration or effective key removal. TTL=300
seconds is a local freshness bound, not a global revocation guarantee. Emergency
operations may need to stop protected traffic until trust is re-established;
they must not enable an auth bypass. No token introspection or revocation-list
subsystem is proposed for PEI-011.

## 7. Errors and provider outages

No failure path produces `ExternalIdentity`. The protocol exposes typed
`AuthenticationError` and `IdentityProviderUnavailable` failures without
embedding tokens or claims. Keep unexpected implementation errors distinct.
The HTTP adapter uses the existing `{error: {code, message, details}}` envelope
with empty details and stable, generic messages:

| Condition | HTTP/result |
|---|---|
| Missing credentials or unsupported scheme | 401 `authentication_required`; `WWW-Authenticate: Bearer`. |
| Duplicate or malformed bearer headers | 400 `invalid_request`; Bearer challenge with `error="invalid_request"`. |
| Invalid signature, issuer, audience, time, subject, profile, algorithm, or unresolved key after a successful fresh fetch | 401 `invalid_token`; Bearer challenge with `error="invalid_token"`. |
| Required JWKS fetch times out, fails TLS/DNS/HTTP, is malformed, has zero eligible keys, or is suppressed after failure/expiry | 503 `identity_provider_unavailable`; bounded `Retry-After`, no invalid-token challenge. |
| Invalid local configuration | Fail application initialization; no silent verification-disabled mode. |
| Unexpected bug | 500 `internal_error`; sanitized diagnostics, no claim that credentials were invalid. |

Use the remaining cooldown, rounded up with a minimum of one second, for
`Retry-After`; do not relay arbitrary provider response headers. Failed fetches
never extend old cache expiry. Malformed/disallowed tokens that can be rejected
before key retrieval still get their deterministic 400/401 during an outage.
Fresh known keys still work without provider access. Cold/expired caches fail
closed with 503, including for manual-entry requests once those routes exist.

Authentication failures are not 403 ledger authorization failures. A 503 must
not masquerade as an expired token and induce unnecessary reauthentication.
Catch known JWT-library validation exceptions narrowly as authentication errors;
network/JWKS parsing exceptions belong to provider errors. Never catch every
exception and convert it to 401.

## 8. Environment configuration and secrets

Approved settings are immutable after startup; changing the trust tuple creates
a new verifier and clears its state. Parse environment values strictly with
Pydantic v2; do not accept empty required values or unknown algorithm names.

| Variable | Required/default and validation |
|---|---|
| `AUTH_PROVIDER` | Required; V1 value `supabase`. |
| `AUTH_ISSUER` | Required; exact HTTPS issuer validated as in §4.1. |
| `AUTH_AUDIENCE` | Required; one exact nonblank string, normally `authenticated`. |
| `AUTH_JWKS_URL` | Required; approved HTTPS endpoint bound to issuer. |
| `AUTH_ALLOWED_ALGORITHMS` | Default `ES256,RS256`; nonempty subset only. |
| `AUTH_CLOCK_SKEW_SECONDS` | Default 30; integer 0–60. |
| `AUTH_JWKS_TTL_SECONDS` | Default 300; integer 30–600. |
| `AUTH_JWKS_REFRESH_COOLDOWN_SECONDS` | Default 30; integer 5–60, no greater than TTL. |
| `AUTH_JWKS_CONNECT_TIMEOUT_SECONDS` | Default 2; positive, no greater than total timeout. |
| `AUTH_JWKS_TIMEOUT_SECONDS` | Default 5; positive, at most 10; also bounds an individual verification wait. |

The 16-KiB token, 128-character kid, 64-KiB JWKS body, 16-key response, and RSA
size limits are fixed V1 safety limits, not additional tuning knobs. Runtime
configuration belongs in environment variables; future `.env.example` changes
contain names only. No environment file changes are part of this design task.

Public-key verification requires **no Supabase service-role key, JWT signing
secret, private key, client secret, or database password**. Issuer/audience/JWKS
values and public verification keys are not secrets. The incoming token is a
secret and exists only long enough to process the request. Provider signing
secrets stay at the identity provider. Never introduce a test-only production
bypass variable. Configure fake HTTPS endpoints and injected mock transport in
the test application rather than disabling verification.

Configuration validation requires no network. JWKS fetching is lazy; a provider
outage does not prevent process liveness. `/health/live` remains public and
process-local; no readiness endpoint redesign is included here.

## 9. Logging and privacy

Use fixed event/reason codes, generated request IDs, cache outcome, duration,
and the configured provider label. Do not log bearer/refresh tokens, raw headers,
decoded payloads, subjects, email, profile data, token hashes, raw `kid`, JWKS
bodies, or exception representations that may contain those values. Unknown
claims and invalid header strings must not become metric labels or log fields.

Sanitize at the error boundary before emitting diagnostics. Do not log Pydantic
validation input or JWT-library exception text. Disable HTTP-client wire/debug
logging for this path and exclude `Authorization`, cookies, query credentials,
and captured local variables from request/error reporting. Log provider failures
once per refresh attempt, not once per waiting request; ordinary auth failures
use fixed summarized counts or bounded logging. No audit table is added.

## 10. Deterministic tests and acceptance evidence

Use real locally generated RSA/EC key pairs, locally signed tokens, and
httpx `MockTransport` JWKS responses. Keys are synthetic test data, never real
provider keys. Generate a small reusable key set per test session; assertions
depend on verification outcomes, not nondeterministic signature bytes. Normal
unit/CI runs require no Supabase project, secrets, network, PostgreSQL, or Redis
for these tests. The existing PostgreSQL schema tests retain their separate gate.

Use a fixed UTC clock for JWT boundaries and an independently controlled
monotonic clock for cache deadlines. If the pinned JWT library lacks a public
clock hook, freeze its time source in one test helper; never add production
`verify_exp=false` behavior for tests. Use async events/barriers for concurrent
requests and cancellation. No sleep-based timing assumptions or live DNS.

| Area | Required cases and observable outcomes |
|---|---|
| HTTP | Missing/wrong scheme, empty token, mixed-case Bearer, duplicate headers including identical values, commas, whitespace, oversize credentials, query/cookie-only credentials; exact status/envelope/challenge and zero fetches for preflight rejection. |
| Crypto/key selection | Valid ES256 and RS256; tampered signature/payload; `none`, HS256 with public-key bytes, unsupported alg; missing/unknown/overlength kid; mismatched kty/curve/alg, private or encryption-only key, duplicate eligible kid, embedded key/URL, unsupported critical headers; never follow token URLs or refresh a known-key bad signature. |
| Claims | Missing/wrong issuer/audience, audience string/list variants and invalid types; missing/empty/blank/oversize subject; exact subject preservation; expiry, future iat/nbf, missing required claims, invalid types, ordering and leeway boundaries; token expires while JWKS is pending. |
| Provider profile/metadata | Correct user token; reject anon/service-role and anonymous sign-in; reject malformed required profile claims; absent/malformed optional metadata becomes None; forged metadata roles/user/ledger IDs cannot affect identity or permissions. |
| Cache lifecycle | Cold fetch, fresh reuse, exact monotonic expiry, replacement removes old keys; empty and entirely ineligible sets cause provider failure/503 for dependent callers and enter cooldown without replacing/extending a prior snapshot; fresh known keys still work until original expiry; no TTL extension on failure/read; expired cache never accepted on failure; no cross-instance trust leakage. |
| Rotation/concurrency | A → A+B → B; same/different unknown kids across 50 concurrent callers cause one fetch; unknown burst immediately after warmup respects cooldown; cooldown boundary allows exactly one new attempt; fresh known keys work while refresh is blocked; failed fetch burst has one attempt and all dependent callers receive 503. |
| Cancellation/deadlines | Cancel one waiter without canceling shared fetch; leader cancellation cannot strand task state; deadline and malformed-body failure clear in-flight state; recovery after cooldown; shutdown joins the task. |
| Fetch/error handling | Timeout, TLS/DNS failure, 429/5xx/redirect, non-JSON, duplicate members, missing keys, invalid key, size/key-count limits; bounded response handling, no auto-retries, correct 401 versus 503 versus injected unexpected 500. |
| Configuration/logging | Invalid trust URLs/settings fail startup without network; no arbitrary issuer selection; capture logs and assert synthetic token/subject/email/kid sentinel values never appear on success or any failure path. |

Exercise the real verifier through the HTTP dependency in an in-process FastAPI
test application; this establishes the extraction → verification → normalized
identity boundary without creating `/me`. Mock only network and clocks, not
signature verification. Run the complete backend pytest suite plus relevant
integration tests, Ruff, and mypy before declaring PEI-011 complete. Record test
counts and any skips; a mocked JWKS test is not evidence of live Supabase
configuration. A later deployment smoke check can verify actual issuer/key
settings separately, without making CI depend on a live provider.

## 11. Alternatives and consequences

Recommended: an application-owned async JWKS cache around a maintained JWT
library. It keeps network waits off the event loop, makes cooldown/failure
semantics explicit, and can be tested without a provider SDK.

Using a synchronous library JWKS client directly is simpler but requires thread
execution and proof that its cache, forced refresh, and cancellation behavior
meet this contract. Calling the provider for every token makes outages and
latency part of every authenticated request. Sharing a cache through Redis adds
a service dependency and distributed coordination to this small V1 boundary.
None is recommended for PEI-011.

No conflict with the accepted repository contracts was found. This document
records approved details they leave open; it does not mark a new ADR accepted or
change those contracts. A future multiple-issuer mapping, symmetric-key
verification path, or stale-on-error policy would require explicit approval and
an ADR if it changes the accepted trust model.

## 12. Approval record — 2026-09-29

1. **Approved — verification dependencies and algorithms:** PyJWT with
   cryptography and async runtime httpx; ES256/RS256 only. HS256 fallback is
   explicitly rejected and intentionally unsupported.
2. **Approved — accepted user-token profile:** exact issuer/audience; required exp/iat,
   strict integer times, 30-second skew; Supabase role authenticated and
   is_anonymous=false; validate optional nbf. Anonymous sign-in and incompatible
   custom token hooks are excluded. Optional metadata never controls acceptance.
3. **Approved with amendment — cache availability/security tradeoff:** 300-second local TTL, 30-second
   attempt cooldown, no stale keys after expiry, one refresh per process,
   bounded retrieval, and brief unknown-key rejection during rotation cooldown.
   Local JWT revocation limitations and the multi-worker request bound remain.
   **Amendment:** zero eligible keys is a provider/configuration failure, not a
   successful empty trust snapshot; apply the failure/cooldown behavior in §5.
4. **Approved — HTTP failure contract:** 400 for malformed bearer requests, 401 for invalid
   credentials, 503 for unavailable verification, distinct 500 internal errors;
   sanitized logs and generic client messages.
5. **Approved — single issuer and endpoint binding:** one immutable issuer/audience/JWKS
   trust tuple per deployment with HTTPS and explicit Supabase endpoint binding;
   issuer changes require identity-migration review because PEI-010 stores a
   globally unique auth_subject.

Actual project issuer, audience, and JWKS URL must be supplied through deployment
environment configuration before live use, with an approved asymmetric signing
key enabled. No design decisions remain awaiting approval. This records design
approval only; implementation remains a separate request. No implementation or
PEI-012+ work is included in this deliverable.
