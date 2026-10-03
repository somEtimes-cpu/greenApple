# SECURITY.md

# Security & Privacy Specification

This application stores financial records and potentially sensitive evidence such as receipts, payment screenshots, pay stubs, addresses, and health-related purchases. Security is a V1 requirement.

---

## 1. Security model

Use layered controls:

```text
Private/public network boundary
        +
External authentication
        +
Server-side authorization
        +
Tenant-scoped database access
        +
Private object storage
        +
Encryption/backups
        +
Audit/testing
```

No single layer is assumed sufficient.

---

## 2. Authentication

### V1 choice

Use an established external identity provider. Default: Supabase Auth.

Allowed initial sign-in methods:
- Google OAuth;
- email/password or passwordless email if configured.

Do not implement password hashing or password reset logic inside this application.

### Backend verification

FastAPI verifies:
- signature using provider JWKS;
- issuer;
- audience;
- expiration;
- subject.

Cache JWKS appropriately and refresh on unknown key IDs.

Reject missing/invalid/expired tokens.

Do not accept unsigned or algorithm-confused JWTs.

---

## 3. Local user mapping

External JWT `sub` maps to:

```text
users.auth_subject
```

The browser never chooses the authoritative local user ID.

Email is profile metadata, not the authorization key.

---

## 4. Authorization

Authorization is ledger-based.

Every tenant-owned operation checks membership in:

```text
ledger_memberships
```

Never authorize solely because:
- a UUID is valid;
- a resource exists;
- the client provided a ledger ID;
- the frontend hid a button.

Backend permissions are authoritative.

---

## 5. Tenant isolation

All aggregate roots contain a direct `ledger_id`.

Queries should use both resource ID and authorized ledger ID.

Preferred:

```sql
SELECT ...
FROM transactions
WHERE id = :transaction_id
  AND ledger_id = :authorized_ledger_id
```

Avoid:
1. fetch by global ID,
2. then remember to check ownership later.

Cross-tenant integration tests are mandatory.

For unauthorized resources, prefer a response that does not reveal private resource existence.

---

## 6. Future shared ledgers

Membership roles:
- owner
- editor
- viewer

V1 can provision only owner.

Invitation/sharing implementation must later verify:
- inviter has owner permission;
- invite target identity;
- membership uniqueness;
- revocation behavior;
- object-storage access after revocation.

Do not implement sharing by copying a user's data into another user's personal ledger.

---

## 7. Evidence storage

All evidence object-storage buckets are private.

Never use permanent public object URLs.

Access options:
1. backend streams file after authorization, or
2. backend authorizes then issues a short-lived signed URL.

Recommended signed URL TTL: 5 minutes.

Object keys are not secrets and are not authorization tokens.

---

## 8. Upload security

Validate:
- authenticated ledger membership;
- maximum file size;
- file count per bundle;
- allowed MIME/type;
- decoder success.

Do not trust extensions.

Reject executable content and archives in V1.

Configure object storage so uploaded content cannot execute as application code.

For image libraries:
- set decompression-bomb limits;
- avoid unbounded pixel dimensions;
- update image-processing dependencies.

PDF handling should use a constrained parser/rendering path and resource limits.

---

## 9. Sensitive data minimization

Do not intentionally store:
- full payment-card PAN;
- CVV;
- online banking credentials;
- full SSN;
- authentication secrets.

Payment method stores only safe metadata such as:
- network,
- nickname,
- institution,
- last four.

If OCR observes a full sensitive number, the normalized application schema should not retain it unless explicitly required by a later feature.

---

## 10. AI privacy boundary

Before sending evidence to an external model:
- use the minimum required derivative;
- redact highly sensitive identifiers when practical;
- avoid unrelated pages/content;
- send bounded retrieved personal context, not complete history.

Potential redaction targets:
- SSN;
- full bank/routing numbers;
- full card numbers;
- employee IDs;
- home address if irrelevant.

The archival image may remain private in application-controlled storage while an external model receives a redacted/optimized processing derivative.

---

## 11. Model data policy abstraction

Store provider configuration separately from business data.

The AI provider interface must make it possible to switch to:
- a provider with different retention policy;
- local-only processing;
- enterprise/private endpoint.

Do not encode provider-specific assumptions into transaction tables.

---

## 12. Frontend token/session handling

Prefer provider-supported secure session mechanisms.

Do not invent custom long-lived bearer tokens.

Do not store long-lived secrets in `localStorage`.

PEI-015 has one explicitly approved exception: Supabase JS alone may persist its
provider session credentials. Application code must not copy them or persist
MeResponse. The project-scoped, non-secret logout barrier can only deny session
restoration. Nonce CSP, escaped rendering and credential-free logs/errors remain
mandatory. See [ADR-0004](docs/adr/0004-pei-015-browser-session-storage.md) for the
boundary, storage-failure limitations and conditional refresh-outage behavior.

Follow identity provider guidance for Next.js/server rendering.

Backend must still independently verify API identity.

---

## 13. CSRF/XSS

If auth uses cookies for backend authorization, implement CSRF protections appropriate to the framework/session design.

If API uses bearer tokens:
- prevent token leakage;
- apply strict Content Security Policy where practical;
- escape user/model-generated content;
- never render OCR/model HTML unsanitized.

Treat receipt text and model output as untrusted input.

---

## 14. SSRF

Do not allow models or users to cause the backend to fetch arbitrary URLs in V1.

External product lookup should call configured provider APIs with validated identifiers, not arbitrary model-generated URLs.

---

## 15. SQL injection

Use SQLAlchemy parameterized queries.

Never concatenate:
- search strings,
- merchant names,
- OCR text,
- model output

into raw SQL.

If raw SQL is necessary, bind parameters.

---

## 16. Object-storage authorization tests

Tests must confirm:
- user A can download own evidence;
- user B cannot download user A evidence;
- expired signed URL expires;
- guessed storage key alone grants nothing;
- deleted/revoked membership blocks new signed URLs.

---

## 17. Secrets

Store secrets outside Git:
- database password;
- Redis password if used;
- object-storage keys;
- Supabase/OIDC secrets;
- AI API keys;
- encryption credentials;
- backup credentials.

Development:
- `.env` ignored by Git.

XPS:
- Docker environment/secret files mode 600;
- root-owned where practical.

Cloud:
- provider secret manager or protected environment configuration.

Rotate credentials after suspected exposure.

---

## 18. Encryption

Required:
- TLS in transit for public/cloud deployment;
- encrypted disks/object storage where supported;
- encrypted offsite backups.

For private XPS/Tailscale:
- Tailscale provides encrypted network transport;
- still prefer HTTPS for browser endpoints when practical;
- full-disk encryption on the XPS is strongly recommended.

---

## 19. Logs

Never log:
- bearer tokens;
- refresh tokens;
- passwords;
- full evidence image data;
- complete OCR output by default;
- full financial account/card identifiers.

Use resource IDs/request IDs for debugging.

Consider a privacy mode for model debug traces.

---

## 20. Audit events

Record security/business-relevant events:
- login provisioning;
- evidence upload/delete;
- transaction create/update/void;
- membership changes;
- reimbursement link changes;
- export;
- failed authorization attempts at a summarized level.

Do not turn audit logs into a second copy of sensitive content.

---

## 21. Backups

Financial records require tested backups.

Back up:
- PostgreSQL;
- object storage;
- encryption/restore metadata required to use the backup.

At least one backup copy must be off the XPS if the XPS is production.

Recommended initial policy:
- daily encrypted backup;
- retain 7 daily;
- retain 4 weekly;
- retain 6 monthly;
- periodic restore test.

A backup that has never been restored is not considered proven.

---

## 22. XPS network posture

Initial personal deployment:
- no router port forwarding;
- firewall blocks unsolicited inbound traffic;
- access through Tailscale;
- SSH limited to Tailscale/LAN;
- automatic OS security updates enabled;
- Docker services should bind only as required.

Do not expose PostgreSQL, Redis, or MinIO admin ports to the Internet.

---

## 23. Public deployment checklist

Before inviting non-household users:
- public HTTPS domain;
- production identity provider configuration;
- MFA option;
- rate limiting;
- email/abuse controls for signup;
- offsite backups;
- monitoring/alerts;
- vulnerability/dependency update process;
- privacy policy if applicable;
- account deletion/export path;
- tenant-isolation test suite passing;
- evidence URLs private;
- production secrets rotated from development.

---

## 24. Account deletion

Future public sharing requires a clear deletion flow.

Deletion semantics should distinguish:
- removing access,
- deleting a ledger,
- deleting evidence,
- deleting provider account.

V1 personal deployment can defer self-service deletion UI, but domain/services must not make deletion impossible.

---

## 25. Security tests required in CI

Minimum:
- unauthenticated request denied;
- invalid token denied;
- expired token denied;
- cross-ledger CRUD denied;
- cross-ledger evidence download denied;
- category/payment method foreign-ledger IDs rejected;
- reimbursement cannot attach a foreign-ledger transaction;
- transaction allocations cannot reference foreign-ledger categories;
- signed URL generated only after authorization;
- file size/type limits enforced;
- model JSON does not bypass validation.

---

## 26. Threats explicitly out of scope for V1

V1 does not claim protection against:
- a fully compromised host OS;
- a compromised identity provider;
- malware running as the user on their phone/computer;
- malicious administrators with root access to the deployment host.

The design should still minimize blast radius and preserve portability to stronger infrastructure later.
