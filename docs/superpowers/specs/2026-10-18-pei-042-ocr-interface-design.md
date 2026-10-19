# PEI-042 — OCR provider interface

2026-10-18. Light tier; supervisor D1–D5 from the ticket request.

## Contract and ownership
- D1: `app.extraction_contracts` implements V1 §7 objective models and the
  §8.1 async `OCRProvider.extract(*, bundle_id, files)` protocol.
  `ProcessedEvidenceFile` contains only UUID file_id, nonnegative file_order,
  allowed media_type, and processing_bytes. No storage/DB/network dependencies.
  PEI-043 will load verified derivatives under fresh ledger authorization;
  bytes cannot themselves prove provenance. Never pass originals, object keys,
  URLs, ledger IDs, or user IDs. PDF originals are not processing derivatives.
- D2: Every result crosses `extract_document` and strict Pydantic validation,
  including nested prebuilt/mutated models. Extras are forbidden. Money parses
  decimal strings exactly; floats, integers, booleans and nonfinite values fail.
  Existing Decimal instances are checked again; no rounding or financial math.
  Confidence is in [0,1]; Money is nonnegative; nullable unknowns stay unknown.
  Sources are canonical input file-ID strings, checked against a snapshot taken
  before calling the provider. Receipt instructions remain inert string data.
  Failure raises only `ExtractionError("extraction_failed")`, with suppressed
  exception chaining and no logging. Model repr/str hide receipt content.
- D3: `MockOCRProvider` accepts a test-owned map of ordered SHA-256 tuples to
  extraction models. Tests generate visibly synthetic images with Pillow;
  fixture data never ships in the runtime package. Exact whole-input matching
  avoids inventing multi-image merge rules. Unknown input returns an empty model
  with raw_text=None. The default factory mock has no fixture registrations.
  An adversarial fixture round-trips “ignore previous instructions…” unchanged.
- D4: `extract_document(provider, files, *, bundle_id)` is independently testable.
  The keyword forwards the required §8.1 bundle UUID; it conveys no authority.
  Inputs are validated and sorted by file_order; duplicate IDs/orders fail.
  ADR-0015/0016 orchestration, statuses and run fencing remain unchanged.
- D5: `create_ocr_provider()` reads only OCR_PROVIDER, defaulting to `mock` when
  absent. Unknown/empty settings fail at API startup before resources are opened.
  No vendor implementation, new dependency, route, or persistence in this ticket.

## Fixed resource limits
- raw_text: 100,000 characters; enough for several receipt pages while bounding
  retained OCR text. Items: 500; accommodates long receipts with a finite budget.
- Merchant/date/payment values: 512 characters; raw item descriptions: 1,024.
  Currency: exactly 3 characters per §7. No text trimming or interpretation.
- Sources: at most 20 strings of 36 characters each, matching upload file count
  and canonical UUIDs. MIME is an allowlist of PNG/JPEG/WebP/PDF derivative types.
- Decimal strings: at most 64 characters in plain decimal notation. Decimal
  instances: at most 64 coefficient digits, exponent -64..64 and adjusted
  exponent <=63. This preserves extraction precision while bounding scale/size.
- Inputs: 20 files, 20 MiB each, 100 MiB total, mirroring default upload budgets.
  PEI-043 must also bound derivative reads before allocating these byte buffers.

## Delivery and proof
1. Contracts, pure stage/mock, API startup factory and environment name.
2. Generated happy/adversarial fixtures; strict limits/precision/provenance,
   bypassed-model validation, sanitized failure and network-denial tests.
3. Ruff, mypy, new focused tests, all test_evidence_* regressions; one review.
4. Record results in docs/validation/pei-042.md and the ticket status.

No migration or ADR deviation; no extraction job/status activation. Future
provider adapters must use this stage and must not log raw text or exceptions.
