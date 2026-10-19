# ADR-0019: Untrusted evidence threat model

Status: accepted · 2026-10-19 · PEI-045 · FULL security tier; this ADR is the spec.
Must land before any real OCR vendor or PEI-05x semantic integration.

## Boundary and assets
Authenticated uploads remain hostile: spoofed/polyglot bytes, parser exploits,
resource exhaustion, active PDFs, prompt injection and private-data log leakage.
Protect ledger isolation, private evidence/credentials, service availability and
backend-authoritative financial records across HTTP → storage → decoder → OCR.
SECURITY §§8, 13, 19 and existing financial/authorization rules remain binding.

## Decisions and residual risks
- **Existing intake:** retain content-sniffed PNG/JPEG/WebP/PDF allowlist, 20 MiB
  per file, 100 MiB per upload and 20-file limits; never trust filenames/MIME.
  JWT membership precedes IO; private keys are not download authorization.
  Residual: aggregate authenticated abuse still needs PEI-100 rate limiting.
- **Decoder:** retain subprocess isolation, 10s wall timeout, 5s CPU, Linux 1 GiB
  address-space limit, 20 MiB output-file limit and 25 MP image budget.
  Re-encode images, correct orientation, strip EXIF/trailing polyglot payloads,
  preserve useful color/ICC, verify stored derivatives before original deletion.
  Residual: parser/codec/ICC vulnerabilities and concurrent resource exhaustion;
  rlimits limit damage, not malicious code execution or kernel exploits.
- **D1 downloads:** only thumbnail/archival are client-selectable; the frontend
  uses neither processing nor original. Preserve authenticated no-store/nosniff
  streaming; add CSP `sandbox; default-src 'none'` and CORP `same-origin`.
  Images remain inline. Any PDF response must be attachment `evidence.pdf`, never
  a user filename. Actual PDFs remain unavailable for download (404); the PDF
  header branch is defensive, not a new PDF route. Residual: browser codec flaws;
  blob rendering still depends on the existing strict app CSP and image-only UI.
- **D2 originals:** no route/variant selects original_storage_key; only verified
  processing PNG keys reach OCR, after original retirement. Guard both paths.
  Residual: originals remain privately stored for failed images and PDFs, and a
  compromised storage administrator can read them; no retention policy is added.
- **D3 PDFs:** pypdf strict parsing and unsafe-feature rejection already execute
  inside the rlimited subprocess; API/worker parents do not parse PDFs.
  Keep PDFs excluded from OCR. Future PDF rasterization MUST use this same
  subprocess sandbox. Residual: validation is not sanitization; unknown PDF
  features/parser bugs remain possible, so originals stay private and unserved.
- **D4 dependencies:** CI audits frozen backend runtime dependencies with pinned
  pip-audit and frontend production dependencies with pnpm at high severity.
  Findings and audit-service errors fail CI. Shared GHSA ignore file starts empty;
  each future exception needs a reason, owner and review date in a comment.
  Residual: advisory lag/zero-days and accepted exceptions; revisit on updates.
- **D5 worker:** retain UID/GID 1000; read-only root, drop ALL capabilities,
  no-new-privileges, 256 MiB /tmp tmpfs (noexec/nosuid/nodev), 2 CPUs, 2 GiB RAM,
  no extra swap and 128 PIDs. Root compose is the only existing compose; PEI-090
  must preserve these controls in production/XPS. Residual: decoder inherits
  worker credentials and DB/Redis/MinIO network reachability. No subprocess
  network isolation is claimed; mitigation path is a separate no-network decoder
  container with no service credentials. Runtime capacity still needs smoke proof.
- **D6 PEI-05x contract:** receipt/OCR text goes only into a dedicated, delimited
  data field, never concatenated into instructions. Semantic models get no tools.
  Strict Pydantic schema and business-rule validation gate persistence; application
  Decimal arithmetic owns money, never the model. Keep raw extraction separate.
  Guard now: adversarial fixture text persists byte-for-byte without changing
  status/metadata. PEI-053 must add adversarial-receipt evaluations before launch.
  Residual: delimiters cannot prevent semantic manipulation; validation, bounded
  tenant context and user review remain necessary. No LLM integration is added.
- **D7 logs:** decode/extraction failures expose fixed event/reason codes plus
  allowed resource IDs, never filenames, OCR text, amounts, object keys or source
  exception details. Test poisoned failures and suppressed decoder diagnostics.
  Residual: future provider/SDK debug logging must be reviewed before enabling it.
- **D8 AV:** no scanner now; revisit for public/untrusted sharing, executable
  document delivery or a concrete malware requirement; unknown malware remains.

## Delivery and rollback
Plan: lock boundaries with HTTP/persistence/log tests, harden worker/CI, then run
focused checks and evidence/extraction regressions; independent security review.
No migration, data rewrite, UI, new service or dependency upgrade. Rollback needs
no schema action; reverting download/compose controls restores the prior risks.
