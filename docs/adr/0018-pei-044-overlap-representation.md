# ADR-0018: Multi-image overlap representation

Status: accepted — PEI-044 supervisor D1–D6, 2026-10-19.

## Contract and decisions

- **D1:** Item sources become strict ExtractedItemSource records with file ID,
  reading-order line index, optional Decimal x/y/w/h box and bounded raw text,
  plus confidence. Boxes stay within [0,1], with positive width/height. Preserve
  ConfidenceField's file-ID compatibility. Reject foreign IDs and bound counts.
- **D2:** Providers return one observation per file/line, including duplicates.
  A pure application resolver owns overlap decisions. File order determines
  adjacency, line index determines reading order. Unknown provenance is retained
  without matching; reject premerged/provider-decided overlap and duplicate indexes.
- **D3:** Only exact normalized-description/non-null-Decimal-total matches qualify;
  quantity/unit price agree when both known. Merge the longest contiguous boundary
  run only if neither page is wholly covered and counterparts are unambiguous.
  Preserve all sources and maximum confidence; retain earlier wording and fill
  missing quantity/unit price. Check accumulated values before extending a chain.
  Whole-page or alternative matches stay separate with possible overlap metadata.
  Nonboundary matches and same-page purchases are never deduplicated. No fuzzy
  matching, geometry or financial computation; unmatched money is never dropped.
- **D4:** DocumentExtraction.overlaps records adjacent file IDs, bounded sorted
  line-index lists, merged/possible status and exact_boundary_run method. Group
  possible candidates per pair without asserting correspondence. Maximum 38
  records, 500 indexes each, using existing 20-file/500-item limits. Version "2"
  distinguishes resolved normalized JSON from unchanged provider observations.
- **D5:** Revalidate provider output, resolve, then revalidate the resolved model
  in extract_document. Existing ledger/run fencing, private storage and sanitized
  errors apply unchanged; receipt text is inert and never an instruction.
- **D6:** Generated SYNTHETIC MART fixtures prove overlap counts, exact subtotal,
  retained provenance, ambiguity, genuine repeats, missing totals and precision.

## Delivery and verification

Contract and pure resolver, OCR boundary integration, affected fixtures and tests.
Verify bounded strict validation, malformed/foreign provenance, confidence, page
order, unmodified raw JSON, v1 reads and persisted v2 output. Run focused tests,
OCR/extraction/evidence regressions, Ruff/mypy and independent security/quality
review; record results in pei-044 validation. No UI or new dependencies.

## Migration, compatibility, and rollback

No migration: raw_output and normalized_output already use JSONB. No rewrites,
backfill or deletion. Existing readers return versioned stored dictionaries and
existing retries skip persisted runs. Deploy provider and resolver together;
drain workers for rollout/rollback, retain both v1 and v2 rows. Future typed
consumers must select a contract by extraction_version; never parse old rows
through the new provider contract. Application rollback leaves stored JSON intact.

## Known limitation

Text alone cannot distinguish a real overlap from a genuinely repeated purchase
that lands exactly on a page boundary of non-overlapping screenshots; V1 merges
such a unique exact run. Both observations stay in `raw_output` and the merged
item keeps both sources, so nothing is unrecoverable. Interpretation (PEI-05x)
must reconcile item sums against the extracted subtotal/total in application
code and surface a mismatch for review instead of trusting the merge.
