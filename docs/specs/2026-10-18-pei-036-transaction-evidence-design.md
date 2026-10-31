# PEI-036 — Evidence attached to manual transaction

Authority: V1 §6.14, DESIGN §§6/11, SECURITY §§4–7, ADR-0007/0013/0014.
Full tier; no dependencies, git writes, OCR, proposals, or parent deletes.

## Behavior and ownership

Transaction service owns link operations and reuses its transaction boundary,
private errors, locking and audit policy. Evidence reads owns shared bundle
summaries. New typed model/migration owns same-ledger structural invariants.
Routes beside transactions: GET `{id}/evidence` (viewer+), PUT/DELETE
`{id}/evidence/{bundle_id}` (editor+, empty body). PUT returns a typed link with
transaction_id, evidence_bundle_id, relation_type, created_at; DELETE returns the detached link (200), using the existing JSON client.
GET uses PEI-034 page shape, limit 1..50 (default 20), cursor = last bundle UUID.
Optional comma-separated bundle_ids (1..20 unique UUIDs), without cursor, supports
a bounded picker membership check. Invalid/foreign cursor is private 404.

Both parents must belong to the authorized ledger. Missing/foreign parents and
absent detach links return 404. Only then check voided → 409 transaction_voided.
Transaction row lock serializes attach/detach against void; no version bump.
Membership is rechecked inside writes. Atomic audit failure rolls back links.

## UI

Evidence section after allocations in the shared transaction detail, covering
standalone/mobile and desktop panel. Quiet Attach evidence for editor+ confirmed
transactions, no empty explanation. Small thumbnail rows use shared evidence
image fetching; open PEI-034 viewer, including bundle/file pagination. Picker Sheet
lists recent library bundles with Load more; attached candidates disabled.
Selection attaches and closes; Detach opens a confirm Dialog. InlineNotice errors.
Read-only/voided views show evidence without actions. Scope changes/unmount abort
requests and revoke blob URLs before late results can publish.

## Implementation / proof order

1. Schema and PostgreSQL migration tests: up/down preserve predecessor rows;
   duplicate PK, relation CHECK, both cross-ledger FK directions and RESTRICT.
2. HTTP/service tests → implementation: owner/editor/viewer, unrelated and mixed
   ledgers, missing pair, idempotence, version/status preservation, ordering,
   pagination, membership recheck and atomic audit rollback.
3. Contract/client/controller and component tests → UI using shared components.
4. Generated-image Playwright flow desktop panel + mobile + standalone route.
   Per HANDOFF browser execution is supervisor-owned when sandbox prevents it.
5. Backend lint/type/evidence+transaction+migration tests; frontend
   typecheck/lint/unit/build in synthetic env. Independent security/code review;
   fix required findings, document evidence in ≤60-line validation record.
