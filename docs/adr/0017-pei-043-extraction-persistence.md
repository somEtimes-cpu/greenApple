# ADR-0017: Objective extraction persistence

Status: accepted — PEI-043 supervisor D1–D7, 2026-10-18.

## Contract and decisions

- **D1:** Migration 0012 adds V1 document_extractions plus required run UUID.
  Composite ledger/bundle FK reuses the existing unique target and NO ACTION
  evidence-file deletion behavior. One row per ledger/bundle/run; multiple runs
  coexist. Nonblank metadata and JSONB-object checks enforce structural shape.
- **D2:** Retain the provider's JSON snapshot before revalidation and the canonical
  DocumentExtraction JSON separately. ADR-0018 adds v2 overlap normalization; Decimal
  strings are unchanged. Provider read-only attributes supply provider/model/
  model-version/contract-version metadata. No financial arithmetic or transport
  metadata in either payload; receipt text is inert, untrusted data.
- **D3:** Under the existing worker advisory lock, successful preprocessing enters
  extracting, persists a result and returns to uploaded. Add only preprocessing
  to extracting and extracting to uploaded/failed. This extends ADR-0016 D2:
  uploaded still means retained evidence without a proposal. Reorder stays blocked
  in extracting. Transactions remain short, fenced and membership-authorized.
- **D4:** Read only verified image processing derivatives, with fresh actor
  membership and ledger/bundle/run checks before each private read. Verify canonical
  key, manifest hash and size. Bound input to 20 images, 20 MiB each, 100 MiB total.
  PDF-only/empty bundles skip OCR entirely; no original/thumbnail/PDF OCR reads.
- **D5:** A persisted same-run row skips OCR and resumes completion after a crash.
  Insert with ON CONFLICT DO NOTHING; a stale run cannot insert or transition.
  Validation/integrity failures and a 60-second provider timeout fail with fixed
  extraction_failed and no retry. Transient DB/storage errors use three attempts.
  This bounds the immediate mock stage within the 1200-second worker deadline.
  Process recovery also recognizes extracting and cannot skip unfinished OCR.
- **D6:** No routes, proposals, transactions or extraction display. An internal
  ledger-scoped latest-result read is available to later tickets. No backfill.
- **D7:** Poll/recovery treats extracting as in progress; reorder rules remain
  unchanged. Vitest covers processed files while extraction is still running.

## Delivery and verification

Schema/model and OCR result contract, then authorized persistence stage and worker
integration, then focused PostgreSQL and polling tests. Verify composite ownership,
uniqueness, precision, stale runs, revocation, crash resume, PDF exclusion, timeouts,
inert adversarial text and sanitized failures. Run evidence/job regressions and
lint/types plus independent security/quality review; record in pei-043 validation.

## Migration, compatibility, and rollback

Additive table only, no evidence rewrite or deletion. Apply migration before API/
worker; drain old workers before new jobs reach extracting. Old readers remain
compatible. Drain jobs before application rollback and retain extraction history.
Explicit downgrade drops the new table and its indexes only; use on disposable
databases, not as routine rollback of populated private receipt data. Future
interpretation will redirect successful extraction to interpreting in PEI-05x.
