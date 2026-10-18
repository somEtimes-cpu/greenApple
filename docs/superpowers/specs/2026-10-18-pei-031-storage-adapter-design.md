# PEI-031 — Private storage adapter

Scope: private S3-compatible storage and a memory fake; no endpoints, decoding,
derivatives, database changes, UI, infrastructure services or git writes.

## Contract and ownership

`app/storage` owns an async `EvidenceStorage` protocol and storage exceptions.
Methods (keyword-only) are:
- `put_private(access, key, data: bytes, sha256: str, media_type: str) -> None`
- `get(access, key) -> bytes`
- `exists(access, key) -> bool`
- `delete(access, key) -> None` (idempotent)
- `create_download_url(access, key, expires_seconds: int | None = None) -> str`
- `aclose() -> None`

`access` is the existing server-established `LedgerAccess`, never a request
ledger ID. The caller must obtain fresh membership authorization for each
operation, load the bundle/file through ledger-scoped queries, and use its stored
key. The adapter checks the canonical key's ledger against `access.ledger_id`
before any network operation or signing, including exists, put and delete.
Owner/editor may write/delete; viewer may read/exists/sign. Missing and foreign
keys use the same payload-free `EvidenceObjectNotFound` error.
Storage cannot establish membership from a key and never accepts user IDs as proof.

## Keys, integrity and bounds

Keys are generated from server UUIDs only:
`ledgers/{ledger_id}/evidence/{bundle_id}/{original|archival|processing|thumb}/{file_id}`.
No user filename, arbitrary suffix, traversal, percent encoding or extra segment.
This follows V1 §27 and current ledger ownership; DESIGN §48 is illustrative.
The caller chooses a distinct file/variant key; same-key put replaces that variant.
No automatic original deletion: PEI-033 must verify archival data first.

Put rejects a noncanonical SHA-256 or bytes whose digest disagrees before I/O.
Store the verified digest as S3 metadata and ContentType. Get reads bounded bytes,
verifies size and the stored SHA-256 before returning any data. Cap objects at
20 MiB (V1 upload ceiling); future streaming/derivative requirements may revisit it.
Accept only V1 image/PDF media types; content/decoder validation is PEI-032/033.
All downloads, including signed URLs, use attachment disposition.

## S3 implementation and configuration

Use boto3 (no existing S3 SDK). Dev S3 stubs support strict mypy. SDK I/O runs via
`asyncio.to_thread`; SDK connect/read timeouts and retries are bounded. Cancellation
cannot undo an in-flight SDK write; callers reconcile deterministic keys/retry
idempotently. No transport exception, body, credential or signed URL is logged.

Initialize a private bucket if missing; never install a bucket policy/public ACL.
Reject any existing bucket policy or grants to public/authenticated-user groups.
Reject group grants on individual object ACLs before read/exists/sign as well.
Check privacy again before storage operations/signing; external administrators
must preserve bucket privacy (a concurrent policy change is an operational risk).
Credentials need bucket head/create (if absent), policy/ACL reads, object ACL reads,
and object put/get/head/delete. Providers lacking these checks fail closed.
S3 errors are translated to private exceptions; only genuine missing keys become
not-found/false. AccessDenied, connectivity and integrity errors never mean absent.

Settings use the repository Pydantic/from_environment pattern. Credentials are
SecretStr; invalid configuration has a fixed error message. Env names only in
`.env.example`: S3_ENDPOINT_URL, S3_REGION, S3_BUCKET, S3_ACCESS_KEY_ID,
S3_SECRET_ACCESS_KEY, S3_DOWNLOAD_TTL_SECONDS. Default TTL 300; accept integers
1..300 only, including per-call overrides. SigV4/path addressing supports MinIO.
Require HTTPS except loopback or Compose's `minio` host for synthetic development.
No separate public signing endpoint or permanent URL. A configured endpoint must
be reachable by the authorized downloader for direct signed downloads.

FastAPI lifespan optionally initializes storage when S3_ENDPOINT_URL is present
(or explicit settings injected), publishes `app.state.evidence_storage`, and
closes its client. Unconfigured storage is None; existing non-evidence flows work.
The fake implements the same authorization/hash/size/TTL contract, storing bytes
in memory; its signed URLs use a nonresolving .invalid host, never a live service.

## Proof and review

Unit tests: fake round-trip, missing/idempotent deletion, all foreign-key operations,
viewer mutation denial, malformed keys, hash/media/size validation, TTL edges,
settings privacy and optional application wiring. SDK boundary tests cover private
bucket enforcement, safe errors and corrupted reads without requiring Docker.
One real-MinIO Docker integration test uses a unique disposable bucket and
synthetic bytes; verifies round-trip/hash, anonymous denial, TTL bound/actual
expiry and cross-ledger rejection. Skip only when Docker/image unavailable;
assertions after startup fail normally. No existing buckets/volumes are deleted.
Reuse the existing source-built MinIO image; do not pull substitute images.
ADR-0001's synthetic-only restriction remains; production approval is out of scope.

Review SECURITY §§4–8,16–20 and AGENTS authorization/evidence rules. Run Ruff,
mypy and backend tests excluding known sandbox-blocked process-harness tests;
record exact omissions and results in docs/validation/pei-031.md (≤60 lines).

## Implementation plan

1. Write fake/contract/settings tests, run RED; implement shared contract/fake.
2. Add S3/bucket/privacy/lifecycle tests, run RED; implement boto3 adapter and wiring.
3. Add/run real-MinIO test; independently review security/quality, fix findings.
4. Run backend gates; write validation, mark PEI-030/031 done; hand off diff.
