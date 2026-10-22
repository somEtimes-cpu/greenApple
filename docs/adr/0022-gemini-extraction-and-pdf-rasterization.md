# ADR-0022: Gemini extraction boundary and PDF rasterization

Status: accepted for PEI-046 implementation, 2026-10-21 (user provider decision).

## Decisions
- Use Google's official `google-genai` SDK behind the existing `OCRProvider`.
  No service, gateway or router. `OCR_PROVIDER` defaults to `mock`; `gemini`
  requires `GEMINI_API_KEY` and `GEMINI_EXTRACTION_MODEL`, with no default/latest.
  Accept the stable `gemini-3.8-flash`, dated previews/IDs and numbered versions;
  reject other variants. Supervisor verified the stable ID with Google's API.
  No alias lookup or live discovery; exact deployment model ID is operator-owned.
- Fixed instructions request objective transcription, never categories or money
  arithmetic. Partial documents are valid; absent facts stay null/empty.
- Evidence appears only as inline processing images between dedicated data
  delimiters, labeled with server-derived file UUID/page number. No URLs or history.
  Tools are absent and automatic/function calling disabled. Delimiters are not a
  security guarantee: strict schema, Pydantic validation, provenance checks and
  application overlap resolution remain mandatory; model text stays inert data.
- Build the provider schema once from the extraction serialization shape, keeping
  type/properties/required/items/anyOf/enum/$defs/$ref/description; const becomes enum.
  Google rejects some constraints (including maxItems: 500). Only the provider
  schema drops constraints; strict local Pydantic validation still forbids extras
  and enforces every bound. Reject truncated, blocked or non-text responses.
- Bound requests to 20 images, 12 MiB aggregate inline bytes, 16,384 output tokens,
  50s HTTP timeout and 60s overall timeout. No SDK retries. Close each owned client.
- Disable SDK/wire logging; exceptions/outputs never enter logs or error messages.
  Explicitly disable SDK debug recording/replay, including environment defaults.
  Retain `raise ExtractionError from None`, including sanitized transient subtype
  `ExtractionUnavailable` for HTTP 408/429/500/502/503/504, timeout/transport errors.
  Jobs retry twice after 10/30 seconds, retaining extracting state/run fencing;
  exhausted retries and permanent errors fail with `extraction_failed`.
  Persist provider `gemini`, configured model ID as name/version and version `2`.

## PDF representation and safety
- Supersedes ADR-0017 D4 PDF exclusion and ADR-0019 D3's temporary OCR exclusion.
  All PDF parsing/rasterization remains inside the existing decoder subprocess.
- `pypdf` retains strict parsing and unsafe-feature rejection; `pypdfium2` supplies
  the missing native renderer. Both SDK and renderer are exact-pinned/hash-locked.
  Render visible forms with no JS platform/action callbacks; XFA stays rejected.
- Render at up to 150 DPI and 2200px long edge; at most 20 pages/25 MP aggregate.
  Keep 10s wall, 5s CPU, Linux 1 GiB address space and 20 MiB per output file.
  Reject excess pages/pixels/bytes/time instead of silently dropping evidence.
- Store one PNG per page, a raster-only multipage archival PDF and a first-page
  WebP thumbnail. No original or PDF is sent to the provider.
- Reuse the original file's processing key for page 1. Additional page keys use
  UUIDv5(file UUID, `processing.page.N`) under the same ledger/bundle/variant.
  The bounded existing audit manifest records ordered additional hashes/sizes.
  No schema migration, extra evidence rows, original rewrite or page stitching.
- Existing publish/verify/retire ordering applies to all pages and archive bytes.
  Membership and run fencing precede each extraction read; size/hash checks apply
  to each page. Input pages share a file UUID and carry a 1-based page number;
  observed line indexes span the entire file. Normalized provenance stays per-file.
- Existing PDF viewer/download exclusion remains. Rasterization discards searchable
  text/vector structure; archive preserves all rendered pages and useful color.

## Verification and residual risk
- Offline fake SDK + generated grocery, restaurant, Amazon, price-tag, utility PDF,
  email, Venmo, Zelle and refund fixtures; malformed/extra/injection/timeout tests.
- Verify decoder limits, original retention on failure, every-page integrity,
  tenant/run isolation, idempotence, exact request bytes and fixed error messages.
- Independent security/quality review and backend regression gates are required.
- No live model accuracy/availability claim: supervisor owns opt-in live smoke.
  Parser exploits remain bounded, not eliminated; ADR-0019's network-isolation
  and concurrent resource-exhaustion residual risks remain. Dense documents may
  exceed time/token limits and require manual entry or splitting.

## Rollout and rollback
- Install the frozen lock, drain workers, then configure a verified model ID.
  No secrets in examples/tests. Disable real calls by selecting `mock`.
- New code reads old image manifests; no financial data/backfill changes.
  Drain jobs before rollback. Old code cannot interpret PDF page manifests;
  retain stored derivatives/extractions and do not reprocess PDFs with old workers.
