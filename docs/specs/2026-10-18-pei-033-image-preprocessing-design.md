# PEI-033 — Image preprocessing

## Scope and timing

Provide `preprocess_evidence_file(engine, storage, access, file_id)` as an async,
ledger-scoped callable stage. V1 §16 separates upload and processing; §17 names
`preprocess_evidence` as a job stage. PEI-040 will invoke this service. Upload
continues to acknowledge private originals only. No route, queue, OCR or UI.
This is the full-tier specification and implementation plan, authorized by the
ticket; no additional human sign-off or git writes.

## Image contract

- Reuse PEI-032's isolated decoder process and limits: 20 MiB input/output object,
  25 MP aggregate, at most 20 frames, 5 s CPU, 10 s wall, Linux 1 GiB memory.
- Validate signature, hash, actual bytes and full decode again at preprocessing.
- Apply EXIF orientation before recording oriented source dimensions or resizing.
- Safe crop is identity: preserve the entire oriented canvas. No reliable document
  confidence exists yet; borders, highlights and edge annotations can be evidence.
  DESIGN §6.3 says crop where appropriate; V1 §28 requires high confidence.
- Archival: WEBP quality 95, method 4, long edge ≤2200 px, never upscale.
- Processing: lossless PNG, long edge ≤2200 px, never upscale; preserve color.
- Thumbnail: WEBP quality 85, method 4, long edge ≤320 px, never upscale.
- Preserve RGB color and alpha. Preserve RGB ICC profiles; convert other profiled
  color spaces to sRGB with Pillow ImageCms, retaining the resulting sRGB profile.
  Unsupported/invalid profiles fail closed. Strip EXIF/GPS, XMP, comments and text
  metadata; ICC is the only copied metadata. No automatic grayscale conversion.
- Normalize 16-bit grayscale across its full range before 8-bit output; Pillow's
  direct RGB conversion clips values above 255. Other unsupported numeric modes
  fail closed instead of producing unreadable evidence.
- Animated raster uploads remain accepted by upload, but preprocessing fails
  closed and keeps originals: flattening could discard evidence frames.
- PDFs skip raster preprocessing; retain the complete original and nullable
  derivative keys. pypdf cannot render, and no renderer dependency is approved.
  HEIC remains unavailable under PEI-032's existing decoder policy.

## Verification, publication and retention

1. Recheck editor/owner membership, query the file by ID AND ledger, validate its
   generated original key, read bounded bytes, and verify upload SHA-256.
2. Generate derivatives in a private temporary directory inside the isolated
   worker. Fully decode every output, check format/dimensions and absence of EXIF.
   Return bounded, typed dimensions/hashes; temporary files are always removed.
3. Write private objects using PEI-031's extensionless UUID key scheme with
   `archival`, `processing`, `thumb` variants and explicit MIME types.
4. Read every object back and match SHA-256 against the decoded derivative bytes.
   Equal hashes bind persisted bytes to the successful decoder/dimension checks.
5. Recheck membership and atomically commit all keys, oriented dimensions, byte
   sizes and `evidence.preprocessed` audit metadata (derivative hashes/dimensions).
   Stage audit IDs are UUID5(file ID, event name): indexed lookup, unique retry.
   Preserve upload SHA-256, media type, original byte size, order and provenance.
6. Only after acknowledged publication, reverify stored derivatives and delete
   the generated original key. Confirm absence, then clear `original_storage_key`
   with `evidence.original_deleted` audit in one transaction. Protect membership
   against revocation during this final bounded storage deletion transaction.

Failed decode, verification, writes or publication never initiate original
deletion. Uncertain commit acknowledgement also stops deletion. A delete that
succeeds but loses acknowledgement leaves a stale original key; retry verifies
published derivatives and completes the idempotent delete/record step.

No new state column or migration: all three derivative keys plus their audit
verification record mean published; original key NULL means deletion recorded.
Partial unpublished writes remain private at at most three deterministic keys
per file; retry overwrites them. Never compensate by deleting published outputs.
Derivatives and originals must match generated keys for this exact ledger,
bundle and file; a same-ledger key from another file is also invalid.

## Concurrency and compatibility

A nonblocking, file-ID PostgreSQL session advisory lock serializes reruns;
concurrent work reports busy. Keep its dedicated connection, but commit short
DB transactions before decode/object writes. Explicitly release the session lock
before returning the connection; invalidate it if release fails. No bundle-wide
scan, long history reads or background infrastructure. Cancellation leaves the
single file operation running to its bounded completion in a thread.

Readers/writers today: PEI-032 writes originals; evidence reads return rows;
PEI-034/040 will consume derivatives. This service owns publication/deletion.
Existing nullable columns allow old/new code overlap without schema changes.
Rollback: stop invoking the callable; originals already deleted cannot be
recreated, but verified archival/processing images remain canonical evidence.
No automatic backfill, bulk deletion or later destructive contraction.

## Implementation plan and proof

1. Add synthetic tests in `backend/tests/test_evidence_preprocessing.py` before
   extending `evidence/media_worker.py` and adding `evidence/preprocessing.py`.
   Cover EXIF 6/8 pixel orientation, GPS stripping, ICC/color, crop identity,
   bounded sizes, alpha, invalid/oversize/bomb/animated inputs, worker failure.
2. Add PostgreSQL service tests before `evidence/preprocessing_service.py`:
   published metadata/audit,
   deletion ordering, failed verification/write/commit retains original, retry
   after interrupted deletion, no-op reruns, live membership/foreign ledger and
   same-ledger key rejection, concurrent invocation, PDF retention.
3. Add disposable MinIO integration using existing fixture; verify private upload
   → preprocessing → decoded derivatives and original absence with real storage.
4. Independently review SECURITY/AGENTS compliance, module ownership/readability,
   bounded resources, affected callers and compatibility; fix findings with tests.
5. Run backend Ruff, mypy and focused evidence/PostgreSQL/MinIO tests. Record
   actual commands, results and sandbox exclusions in `docs/validation/pei-033.md`
   (≤60 lines); update only PEI-033 status in `IMPLEMENTATION_PLAN.md`.
