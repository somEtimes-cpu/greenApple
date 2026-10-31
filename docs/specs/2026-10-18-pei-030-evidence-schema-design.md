# PEI-030 — Evidence bundle/file schema

## Scope and authorities

Schema and authorized, caller-transaction-owned reads only. Follow DESIGN §§6–7,
V1_ENGINEERING_SPEC §§4–6.10, 6.17, 27–29 and SECURITY §§4–8, 16, 19–20, 24–25.
V1's concrete ledger ownership supersedes DESIGN's suggested `user_id` field.
No HTTP, storage I/O, preprocessing, transaction links or processing state machine.
The supervisor reviews this spec with the implementation; no approval pause.

## EvidenceBundle

`evidence_bundles` has application UUID4 `id`; direct `ledger_id` FK;
`created_by_user_id` FK (creator provenance, not authorization); required
`source_type VARCHAR(32)` and constrained `status VARCHAR(32)` default `uploaded`.
Allowed statuses: uploaded, queued, preprocessing, extracting, interpreting,
review_required, ready, saved, failed. Source type is nonblank metadata; DESIGN's
suggested types are not a closed enum.

Include V1 nullable title (255), user_notes, model_summary, failure_reason,
processing_started_at, processing_completed_at, plus created_at/updated_at with
server timestamps. All timestamps use TIMESTAMPTZ; services do not mutate them.
Unique `(ledger_id, id)` supports the child ownership FK; index creator FK.
No implicit cascade, hard-delete service or automatic evidence deletion. Do not
reuse financial transaction void semantics for evidence's processing status.

## EvidenceFile

`evidence_files` has application UUID4 `id`; direct `ledger_id` FK and
`evidence_bundle_id` with immediate composite FK `(ledger_id, evidence_bundle_id)`
to `(evidence_bundles.ledger_id, evidence_bundles.id)`. Parent, ledger and creator
FKs use NO ACTION. Moving a file or parent across ledgers cannot bypass the FK.

Use V1's name `file_order` for the requested position: nonnegative INTEGER,
unique `(evidence_bundle_id, file_order)`. Positions may have gaps. Reordering
later must lock the parent, stage changed files in unused nonnegative positions,
then assign final positions in the same transaction. Immediate uniqueness is
portable to the existing SQLite smoke path; test staged swaps on PostgreSQL.

Metadata: optional original_filename (255); required nonblank media_type (100),
sha256 CHAR(64), byte_size_original BIGINT; optional source_width/source_height,
perceptual_hash (128), byte_size_archival/byte_size_processing BIGINT.
SHA-256 is exactly 64 lowercase hex characters; sizes are nonnegative, supplied
dimensions positive. Identical hashes are allowed (no cross-ledger dedup oracle).
Original size and `original_storage_key` extend V1's listed fields to preserve
upload metadata requested by this ticket. Nullable original/archival/processing/
thumbnail storage keys (1024) are private object identifiers, never URLs or
authorization. All may be null before storage/derivative persistence.
Include created_at and updated_at TIMESTAMPTZ for later order/derivative edits.
Index `(ledger_id, evidence_bundle_id)` for scoped reads and FK operations.

Do not add page/region columns: V1 §6.17 puts these on transaction_item_sources;
extraction payloads and provenance links arrive in their own tickets. Individual
file IDs and order already preserve the source identity needed at this stage.

## Service boundary

`get_evidence_bundle_for_ledger(*, session, access: LedgerAccess, bundle_id)`
returns a scoped ORM bundle or raises payload-free EvidenceNotFound.
`list_evidence_files_for_bundle(*, session, access, bundle_id,
after_file_order=-1, limit=100)` verifies the scoped bundle, then reads files
using both ledger and bundle IDs, ascending file_order, at most 100 per page.
Continuation uses the last file_order; invalid bounds raise ValueError.
Owner/editor/viewer reads use the existing role guard. LedgerAccess must come
from the existing verified-identity membership resolver; it is not client input.
Both functions run inside the caller's transaction and do not commit, emit HTTP
or serialize object keys. Foreign and nonexistent bundle IDs have the same error.
No resource writers are introduced; future writes must require editor access.

## Migration and compatibility

One revision after 20261016_0007 adds only these two empty tables and indexes.
There are no existing evidence readers/writers or rows to backfill. Older code
can overlap the expanded schema; existing financial rows/tables stay untouched.
Alembic's transactional DDL/version table owns retries; no manual partial DDL.
Rollback drops files before bundles, preserving every predecessor object/row.
Populated downgrade destroys evidence metadata: disposable tests only; production
rollback should leave the additive tables in place or use forward correction.
It never deletes stored blobs; no storage I/O exists in this revision.

## Proof and review

Test DB constraints with raw SQL, duplicate order, valid staged reorder, exact
read order/page bounds, same-ledger FKs on insert/update/parent move, hashes,
sizes, status, timestamp defaults and nullable storage placeholders.
Resolve owner and unrelated identities through existing authorization; verify
owner/member reads, denied foreign/missing IDs and revoked membership.
Use the existing owned disposable Postgres database/inventory pattern to verify
populated predecessor upgrade, downgrade, re-upgrade and metadata parity.
Run the complete backend suite, Ruff lint/format and strict mypy; independently
review auth, evidence/privacy, constraints, caller boundaries and resource bounds.
