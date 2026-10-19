# PEI-043 — Document extraction persistence

2026-10-18 · FULL · supervisor D1–D7 · ADR-0017.

## Behavior and ownership

Persist objective OCR separately from interpretation and financial records.
The existing RQ attempt owns preprocessing and extraction under its bundle
advisory lock. Short transactions check membership, bundle status and run UUID;
no transaction spans storage reads or the asynchronous provider call.
`preprocessing → extracting → uploaded` means retained evidence with objective
extraction, still without a proposal. `extracting → failed` is also enabled.
PDF-only/empty bundles finish directly from preprocessing, without an OCR row.
Reorder remains allowed only in uploaded, queued and preprocessing.

## Data and contract

Add `document_extractions` in migration 0012 with V1 §6.11 fields plus required
`processing_run_id`. Unique `(ledger_id, evidence_bundle_id, processing_run_id)`
permits multiple runs, at most one result per run. Composite bundle FK uses the
existing `(ledger_id,id)` unique index, with NO ACTION as on evidence_files;
there is no bundle deletion flow to extend. No cascading receipt deletion.
Provider/model/extraction-version strings must be nonblank; JSONB values must
be objects. Index latest-by-ledger/bundle/created-at for bounded reads.

OCRProvider exposes read-only provider/model_name/model_version/extraction_version.
Mock metadata is mock/fixture/1 plus the extraction contract version constant.
`extract_document` returns a private result containing the provider's original
`model_dump(mode="json")` snapshot and the revalidated DocumentExtraction.
Normalization is identity today; no money computation, rounding or new rules.
Decimals remain JSON strings, including `54.7525`. Reject invalid outputs before
persisting either snapshot. Persist only objective fields and source file IDs,
never storage keys/URLs, filenames, actor IDs, input bytes or transport metadata.
Receipt text remains inert untrusted data; neither errors nor logs include it.

## Inputs, bounds and failure

Load at most 20 image processing derivatives in file order, ledger/bundle scoped.
Before each read, recheck the selected editor/owner's membership and current run,
verify the canonical processing key, durable manifest, size and SHA-256.
Reuse the storage 20 MiB per-file limit and OCR 100 MiB total limit; preflight
declared sizes and verify actual lengths. Never read original, thumbnail or PDF.
The provider has a 60-second asynchronous timeout: the current mock is immediate;
this finite stage budget fits inside the existing 1200-second RQ attempt and
leaves time for preprocessing/storage. Future blocking vendors need their own
transport deadline; no vendor support is introduced here.
Validation, integrity and timeout failures become sanitized ExtractionError and
`failed/extraction_failed`, without retry. DB/storage unavailability uses the
existing three attempts and sanitized failure codes. Final extraction failure
does not mark verified image derivatives failed.

## Retry and compatibility

Check for a result for the same run before storage/provider work. A crash after
insert resumes extracting and finishes uploaded without calling OCR again.
Insertion uses ON CONFLICT DO NOTHING under a membership/bundle row lock and
requires the current extracting run; stale runs cannot insert or finish.
The process recovery path must recognize extracting and must not mistake complete
derivatives for completed OCR. Existing completed uploaded bundles are not backfilled.
A ledger-scoped latest-result helper is internal only; no HTTP route or content UI.
Frontend polling/recovery includes extracting; reorder eligibility is unchanged.

## Delivery and proof

1. Add schema/model and raw/canonical result plus provider metadata.
2. Add authorized extraction stage; extend job, recovery and polling callers.
3. Prove migration up/down, FK/unique/checks, precision, private input scoping,
   crash resume, stale fencing, PDF skip, inert adversarial text and all new edges.
4. Run focused and evidence/job regression tests, Ruff/mypy and frontend
   Vitest/typecheck/lint; independent security/quality review. No next build.

Deploy migration first; drain old workers before deploying the new worker/API.
Old readers tolerate the additive table; old workers must not consume extracting
runs. Roll back application only after draining jobs, retaining stored receipts.
Explicit downgrade drops only the new table/indexes on disposable databases;
it loses extraction history if populated and is not routine rollback.
No real vendor, PDFs, overlap/dedup, semantics, proposals, financial writes,
extraction UI, dependencies, infrastructure or git writes.
