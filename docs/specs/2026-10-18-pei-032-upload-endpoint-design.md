# PEI-032 — Upload endpoint

2026-10-18. Scope: originals only; no preprocessing, viewer, transaction links or UI.

## Contract and authority

- `POST /api/v1/ledgers/{ledger_id}/evidence/bundles`, multipart/form-data.
- Repeated `files` parts create one new bundle, in multipart order, starting at 0.
- Optional singleton `source_type` (DESIGN §6.2 values, default `other`) and `title`
  (at most 255 characters); reject other/duplicate fields and non-file `files`.
- `201`: `{id, status: "uploaded", files: [{id, file_order, media_type,
  sha256, byte_size_original}]}`. No object keys, URLs, or private filenames.
- Success and errors use `Cache-Control: no-store`; PEI-024 error envelope.
- V1 §16 describes separate JSON creation and append-files calls. The ticket
  explicitly requests atomic creation with files; ADR-0012 records this staging.

## Authorization and privacy

- Existing JWT dependency and `require_ledger_role("editor")` run before body IO.
- Owners/editors allowed; viewer 403 `insufficient_ledger_role`.
- Unrelated, nonexistent and malformed ledger IDs receive identical 404
  `not_found`. The authenticated identity supplies the user ID.
- Service requires LedgerAccess; all rows and keys use its authorized ledger.
- Recheck membership at persistence after a potentially long upload; no storage
  or DB success after a membership revocation observed by this recheck.
- Original names are metadata only: discard directory components, reject control
  characters and names over 255 characters; never use a name in a storage key.
- Audit `evidence.uploaded` in the same commit, resource IDs only, no payloads.

## Resource limits and validation

- V1 §16: maximum 20 files, maximum 20 MiB (20 * 1024 * 1024) per file.
- Proposed absent-doc default: maximum 100 MiB of file bytes per bundle.
- Configurable through validated upload settings; per-file cap cannot exceed
  PEI-031's 20 MiB object cap, file count cannot exceed 20.
- Environment names: `EVIDENCE_UPLOAD_MAX_FILES`, `EVIDENCE_UPLOAD_MAX_FILE_BYTES`,
  `EVIDENCE_UPLOAD_MAX_BUNDLE_BYTES`; values are positive decimal integers.
- Multipart overhead capped at 64 KiB beyond the bundle limit; bounded headers
  and text fields; enforce observed bytes even without/honoring no Content-Length.
- Spool files beyond 1 MiB to temporary disk. Hash SHA-256 incrementally as
  multipart file chunks are written; never buffer an entire bundle in memory.
- MIME comes from signatures: JPEG, PNG, WEBP, PDF. Ignore filename extension
  and client Content-Type. HEIC rejected until a supported decoder is installed.
- Supervisor approved python-multipart 0.0.32 (2026-06-04), Pillow 12.3.0
  (2026-07-01), pypdf 6.19.0 (2026-09-16); exact pins/lockfile, all over two weeks
  old on 2026-10-18. Magic signatures remain small in-repository checks.
- After size checks, Pillow verifies then fully loads images with
  `MAX_IMAGE_PIXELS=25_000_000`, bomb warnings/errors rejected, at most 20 frames
  and 25 MP summed across frames; no saving or transforms.
- PDF structural parse only: strict mode, 1..100 pages, at most 50,000 graph
  visits, reject encryption, JavaScript/launch actions (including indirect names),
  embedded files and XFA. No rendering, text extraction or stream-content decode.
- Validation child: 10 s wall timeout (kill/reap), 5 s CPU and Linux 1 GiB
  address-space limit. Cancellation may finish validation until its deadline;
  validation starts no storage writes. No derivatives or exposed diagnostics.
- Multipart parser input is sliced to 64 KiB to bound work and queued copies;
  use pinned Starlette callbacks/spools, verify their cleanup/bounds on upgrades.
- Empty, truncated, spoofed executable/archive/HTML content is rejected.
- Repeated SHA-256 within a request returns 409 `duplicate_evidence_file` for
  the entire request; no silent dropping/reordering and no cross-ledger lookup.

## Consistency and failure behavior

- Validate the complete bounded form before storage writes or database inserts.
- PEI-031 key: `ledgers/{ledger}/evidence/{bundle}/original/{file}`; UUIDs are
  generated server-side; original bytes and their digest remain unchanged.
- Storage protocol accepts bytes: materialize at most one bounded file per put.
- Track each attempted key before calling put (including uncertain failed puts).
- Persist bundle, files, and audit in one short database transaction, after all
  puts complete. Return a prevalidated serialized response only after commit.
- On precommit storage/DB failure or cancellation, delete every attempted key;
  rollback all rows; close every temporary file. Shield put/cleanup so a boto3
  thread cannot create an orphan after a cancellation-triggered delete. Once
  final commit begins, cancellation waits for its outcome and preserves a
  successful or uncertain commit rather than deleting possibly valid evidence.
- Failed cleanup is surfaced as unavailable and logged without content/secrets;
  storage outage/process crash can prevent compensation: no distributed atomicity
  claim. DB commit acknowledgment loss needs reconciliation; do not delete
  objects referenced by a possibly committed bundle.
- Request retry creates a new bundle; no speculative idempotency API.

## Errors

Existing auth/authorization codes retain their existing status and envelopes.
New codes: 413 `evidence_file_too_large`, `evidence_bundle_too_large`,
`evidence_file_count_exceeded`; 415 `unsupported_evidence_type`;
422 `invalid_evidence_file`; 409 `duplicate_evidence_file`;
503 `evidence_upload_unavailable`. Malformed forms use 422 `validation_error`;
unsupported HTTP encoding/media use 415 `unsupported_media_type`;
excess multipart overhead uses 413 `request_body_too_large`.
Errors never echo uploaded data, decoder exceptions, filenames, or storage keys.
Frontend change: these codes in `frontend/lib/api.ts` allowlist only.

## Implementation plan and proof

1. Write failing MIME/limit/service/HTTP acceptance tests with synthetic files.
2. Add bounded multipart transport, media validation and upload orchestration;
   extend the evidence service for scoped transactional persistence/audit.
3. Wire the route/handler; update frontend code allowlist; no schema migration.
4. Prove owner/editor allowance, viewer denial, foreign/nonexistent equality,
   no reads before authorization, count/byte boundaries and boundary+1,
   observed-byte enforcement, signatures/decoder failure, duplicates and order.
5. Fake storage second-write failure (including write-then-raise), DB failure,
   cancellation, audit atomicity and cleanup; real MinIO endpoint happy path.
6. Independent security/code review against SECURITY/AGENTS; fix findings.
7. Backend Ruff/mypy/unit/integration and frontend typecheck/unit; record exact
   results and exclusions in `docs/validation/pei-032.md` (at most 60 lines).
