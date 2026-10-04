# ADR-0004 PEI-015 browser session storage

Status: Accepted (explicit PEI-015 design approval)
Date: 2026-10-02

## Context

PEI-015 is a client-only, existing-account login/session boundary. FastAPI remains
the sole identity verifier and ledger authorization authority. SECURITY.md §12
generally prohibits long-lived secrets in localStorage; provider persistence
requires an explicit, narrow exception, not a general relaxation.

## Decision

Supabase JS alone owns persisted access/refresh credentials, refresh and cross-tab
session synchronization. Enable `persistSession` and `autoRefreshToken`; disable
URL-session detection. Use local-scope SDK logout. Application code never copies
credentials into React state/props, domain storage, URLs, errors, logs, analytics,
server rendering or persisted MeResponse. No SSR auth or cookie-based backend auth.

Store only project-scoped, non-secret logout metadata (the denial record and
revision acknowledgement described below) in application storage. It denies
restoration; it cannot establish identity. Write
it before logout, retain it after failed/hanging cleanup, and reopen only after a
new explicit sign-in succeeds under the same barrier revision. Storage failure
fails closed locally and reports the persistence/other-tab cleanup limitation.
Use SDK public cleanup APIs, never guessed SDK keys or broad storage clearing.

### Concurrent logout correction

The PEI-015 review identified that separate localStorage reads/writes cannot
conditionally replace a value atomically across tabs. Startup must probe a
separate, disposable key, never rewrite a captured barrier. Only logout writes
the denial key. A successful explicit login acknowledges its captured revision
in a separate non-secret `:reopen` key, never overwriting the denial. Acknowledgement
of an older revision cannot reopen a newer denial. Readers check both records
and reject an inconsistent observation; login rechecks after acknowledgement.
Native storage events for either record trigger reconciliation/denial.
This refines the physical representation of the approved deny-only barrier;
it adds no credentials, provider synchronization, refresh mutex or authorization
source. It remains fail-closed on malformed/unavailable storage. The
[HTML storage contract](https://html.spec.whatwg.org/multipage/webstorage.html#introduction)
does not provide a cross-tab compare-and-swap operation.

Session generation owns established `/me`; credential revision additionally owns
pending requests. Failed proactive refresh preserves `/me` only while a held
credential is still usable. Otherwise hide private content and show temporary
unavailability, retaining a non-invalidated provider session; definitive session
loss signs out. Backend JWT verification remains mandatory in every case.

## Consequences

XSS can access SDK persistence. Nonce-based production CSP, escaped rendering,
strict input/response validation, safe error boundaries and patched dependencies
are mandatory. Auth tests disable token-bearing traces, HAR, video, storage-state
and failure snapshots. Synthetic-token files are owner-only, test-owned and
deleted in `finally`. This exception does not permit application credential
storage, financial caches or permanent private-resource URLs.

## Alternatives considered

An SSR/cookie session architecture would change the approved transport and trust
boundary. A custom token store or refresh/synchronization scheme duplicates the
provider and is explicitly excluded. Reconsider this exception via a new ADR if
SSR authentication or a different provider session architecture is proposed.

## Pinned provider behavior

Versions: `@supabase/supabase-js` / `@supabase/auth-js` **2.117.2**, Zod **4.6.5**,
React Hook Form **7.89.0**. Reviewed the installed, versioned auth source for
`getSession`, refresh single-flight/failed-refresh preservation, synchronous auth
events, local `signOut` and public `dispose`. SDK expiry metadata is a private
usability observation, never proof of identity or authorization. Error responses
are sanitized before SDK handling because its own error paths can log them.

Primary references: [versioned SDK source](https://github.com/supabase/supabase-js/blob/v2.117.2/packages/core/auth-js/src/GoTrueClient.ts),
[auth notifications](https://supabase.com/docs/reference/javascript/auth-onauthstatechange),
[session reads](https://supabase.com/docs/reference/javascript/auth-getsession),
[local sign-out](https://supabase.com/docs/reference/javascript/auth-signout),
[publishable keys](https://supabase.com/docs/guides/getting-started/api-keys).
