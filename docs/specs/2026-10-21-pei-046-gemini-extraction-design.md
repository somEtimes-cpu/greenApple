# PEI-046: Gemini objective extraction

Scope: backend only; existing OCR protocol, storage, jobs and extraction contracts.
No categorization, new endpoint, migration, frontend change or live vendor call.

## Boundary and invariants
- Add a thin `GeminiOCRProvider` using pinned `google-genai`; mock stays default.
- Require key and a stable/versioned/dated Gemini 3.8 Flash ID; reject latest/variants.
- A fixed system instruction requests only visible objective facts, allowing nulls.
- Put inline processing PNGs in delimited user-data parts with file/page labels.
- No tools, function calling, files API, URLs, history or vendor-side state.
- Send structural serialization schema (Decimal strings); convert const to enum.
- Strict Pydantic validation and existing application overlap resolution gate writes.
- Limit each call to 20 images, 12 MiB aggregate inline bytes, 16,384 output tokens,
  60 seconds overall and 50 seconds HTTP time; disable SDK retries and SDK logs.
- Persist provider, configured model/version and extraction contract version.
- Sanitize errors with `from None`; transient provider failures get two RQ retries.

## PDF path
- Validate and render only inside the existing rlimited decoder subprocess.
- Use pinned `pypdfium2`: pypdf validates structure but cannot rasterize pages.
- Rasterize at up to 150 DPI/2200px long edge, max 20 pages and 25 MP total;
  retain 10s wall, 5s CPU, Linux 1 GiB address space and 20 MiB/file limits.
- Emit ordered PNG pages, a raster-only archival PDF and a first-page thumbnail.
- Keep the first processing key; derive extra page keys deterministically from
  the original file UUID. Extend its existing hash manifest with page sizes/hashes.
- Verify all stored derivatives before publishing and deleting the original.
- Extraction rechecks membership/run before every page read and verifies each hash.
- Pages share their evidence-file ID; input page numbers preserve reading order.
  Item line indexes span the whole file; existing per-file overlap logic remains.
- Preserve PDF download exclusion; fail oversized PDFs without truncation.

## Plan and proof
1. Adapter/config/schema tests using an injected fake SDK and synthetic JSON.
2. Decoder, manifest/storage, input loader and pending-job PDF integration.
3. Nine generated evidence fixtures; inert injection, malformed output, SDK/timeouts,
   resource limits, authorization/revocation, verified-byte and retry proofs.
4. Focused extraction/evidence/jobs tests, full suite, Ruff/mypy; independent
   security/quality review. Record sandbox `ps` failures separately.
