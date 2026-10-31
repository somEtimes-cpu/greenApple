# ADR-0027: Preserve complete merchant item descriptor keys

Status: proposed by PEI-061; reviewed with the ticket's implementation.

## Conflict and decision

Engineering §6.22 specifies VARCHAR(500) and unique merchant/descriptor keys.
Existing proposal items permit 1,024 characters; ADR-0026 normalization may expand
them further. Truncation merges distinct items, while rejecting long confirmations
would regress valid enrichment. PostgreSQL B-tree entries also have a byte limit.

Store the complete normalized key as TEXT. Index a lowercase SHA-256 UTF-8 digest
with ledger_id and merchant_id instead of indexing unbounded text. PostgreSQL CHECK
verifies the digest against the complete text, so identical keys cannot bypass
uniqueness. Before updating a digest match, compare complete keys; a collision
fails closed with a private state-conflict response and rolls back confirmation.
No descriptor is truncated. SQLite migration tests retain the same unique digest
index but omit the SHA CHECK because SQLite has no built-in SHA-256 function.

The sole writer uses a scoped merchant NO KEY UPDATE lock, a bulk mapping read,
and bulk inserts/updates. This serializes absent-key creation as well as updates
without per-item queries or conflicting with transaction FK KEY SHARE locks.

## Consequences and rollout

This changes §6.22's physical key representation, preserving its logical identity.
No existing rows are rewritten and no external service or dependency is added.
A hypothetical digest collision refuses a write; it never merges two descriptors.
Keep the schema on application rollback. Explicit downgrade loses mapping data
and refuses to proceed if item correction history would violate the old CHECK.
