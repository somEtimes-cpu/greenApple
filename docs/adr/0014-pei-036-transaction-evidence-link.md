# ADR-0014: Ledger-consistent transaction evidence

Status: accepted (supervisor decisions D1–D4, 2026-10-18).

Implement V1 §6.14's many-to-many `transaction_evidence`, with primary key
`(transaction_id, evidence_bundle_id)`, `relation_type` default `supports`, a
CHECK allowing only `supports`, and `created_at`. Add `ledger_id` as the one
schema deviation: composite same-ledger FKs to both parents, using their existing
unique `(ledger_id, id)` indexes. Both FKs RESTRICT deletion. Index the reverse
bundle lookup; no parent deletion is introduced.

Attach is idempotent and returns the existing link. Detach requires a link.
Editor+ writes verify both parents in the authorized ledger before checking
voided status; foreign/missing resources share private 404. Voided writes return
409 `transaction_voided`. Lock the transaction to serialize link changes with
void/update and other link changes; recheck/lock current membership on writes.
Audit `transaction.evidence_attached` / `transaction.evidence_detached` in the
same commit, following transaction mutation policy. Idempotent retries add no
audit. Financial fields, `updated_at` (the concurrency version), and bundle
status remain untouched. A bundle may support multiple transactions.

Use sibling `GET /transactions/{id}/evidence`, paginated in ascending attach
time then bundle UUID order. This preserves the strict financial detail contract
and bounds growing attachment reads. Items reuse PEI-034's summary projection;
private content uses its existing authorized binary endpoints and blob lifecycle.
An optional bounded `bundle_ids` filter checks the current library page's attached
state in one query, including links outside the displayed attachment page.
The picker still obtains recent bundles from PEI-034's list endpoint.

Expand only: no backfill and no change to existing readers/writers. Apply the
migration before the backend, then frontend. Old code operates safely alongside
the new table. Application rollback preserves links; downgrade drops only the new
table and its links, so use it only in disposable verification or after separately
authorizing loss of attachment metadata. No financial/evidence data is rewritten.
