# PEI-044 — Multi-image overlap representation

2026-10-19 · FULL · supervisor D1–D6 · ADR-0018.

## Behavior and ownership

Providers report per-file observations, including repeated physical receipt lines.
Application code resolves overlap after provider revalidation, before persistence.
The resolver is pure: no IO, model calls, fuzzy matching or money arithmetic.
Pages follow `file_order`; observations follow each source's `line_index`.
Only adjacent input files can overlap; empty pages do not bridge adjacency.

## Contract

Version 2 replaces item source IDs with `ExtractedItemSource` records:
`evidence_file_id`, nonnegative strict integer `line_index`, optional `bounding_box`
(four Decimal fractions x/y/w/h; positive w/h; within unit-square bounds),
optional `raw_text` (4096 characters), and Decimal `confidence` in [0,1].
ConfidenceField retains its existing bare file-ID sources for compatibility.
All models are strict, forbid extras, and revalidate nested instances.
Reuse the 20-file, 500-item, 20-source limits; reject foreign source IDs.
Providers may report zero sources for unknown provenance (retained, never merged),
or one source per item. Reject premerged items, repeated file/line observations,
and provider-supplied overlap decisions at the application boundary.

DocumentExtraction gains bounded `overlaps` records with earlier/later file IDs,
earlier/later line-index lists, status `merged` or `possible`, and fixed method
`exact_boundary_run`. At most two records per adjacent pair (38 total); each
index list is nonempty, sorted, unique and bounded to 500. Possible records group
candidate indexes for review and do not assert a one-to-one correspondence.

## Resolution

Match whitespace/case-normalized descriptions and exact non-null Decimal totals.
Quantity and unit price must agree when present on both observations.
Find the longest matching suffix of the earlier page/prefix of the later page.
Merge only when it covers neither whole page and each boundary observation has
one exact counterpart on the other page. Preserve all source records, take the
higher item confidence, and retain earlier wording; fill unknown quantity/unit
price from the counterpart. Previously merged values must also agree before
extending a chain across a third page.
Keep all ambiguous observations, including whole-page runs and alternative
counterparts; record their candidate indexes as possible. Other exact matches
outside the boundary remain separate and possible. Same-page repeats never merge.
No match means no deletion; missing totals never match on description alone.
Work is bounded by 500 observations and pairwise adjacent-page comparisons.

## Persistence, compatibility and rollback

Keep the provider JSON snapshot unchanged in raw_output; normalized_output holds
the resolved, revalidated model. EXTRACTION_VERSION becomes "2".
Existing JSONB columns need no migration or backfill. The internal ledger-scoped
reader returns stored JSON, so version-1 rows keep their original shape.
Existing same-run retry fencing remains authoritative and skips stored runs.
Deploy provider/normalizer together; drain workers on rollout/rollback. Versions
can coexist as stored rows; rollback retains v2 JSON without reinterpreting it.
Future typed consumers must dispatch on extraction_version.
Sanitized failures and private repr/log behavior remain unchanged.

## Plan and proof

1. Add source/overlap contracts and generated synthetic fixture coverage.
2. Implement the pure resolver and connect the revalidation boundary.
3. Update affected fixtures; prove raw/resolved persistence and v1 read retention.
4. Run Ruff/mypy, focused tests and requested OCR/extraction/evidence regressions.
5. Independent security/quality review; record validation and ticket status.

Three SYNTHETIC MART screenshots repeat Toothpaste 6.99 and another line across
boundaries; assert count, exact subtotal and both sources for each merged item.
Cover repeats, ambiguity, single/empty pages, unknown totals, quantity/price
conflicts, Decimal 54.7525, inert adversarial text, bounds and foreign IDs.
No frontend, vendors, semantics, proposals, geometry, stitching or git writes.
