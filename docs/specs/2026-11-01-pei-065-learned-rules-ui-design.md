# PEI-065 — Learned from you (light-plus)

- Reuse preference CRUD and merchant_category_profile; no schema or model changes.
- Add ledger-scoped merchant/mapping HTTP reads and mapping deletion in merchants.
- Membership precedes parsing: viewer reads, editor deletes, foreign IDs return 404.
- Every write uses limit_writes; mapping delete and ID-only audit commit together.
- Serialize mapping deletion with the learner's merchant NO KEY UPDATE lock.
- Delete only personalization rows; never update transactions/items/allocations/history.
- Later explicit confirmations can learn a deleted mapping/rule again; no tombstones.
- UUID keyset pages (default 20, max 100); merchant filter checks ledger ownership.
- Merchant search is bounded (255 chars), literal case-insensitive name matching.
- Count confirmed non-transfer transactions only for merchants in the requested page.
- Profiles use today's ledger-local date, existing Decimal shares and at most 500
  category aggregates; UI shows the first five without renormalizing their shares.
- Profile/category names are bulk-read in one repeatable-read snapshot.
- `/learned`: Rules, Item mappings grouped by merchant, Merchant summaries.
- Reuse Field, Button, Chip, Dialog and bar rendering; system type and current tokens.
- Plain rows and section dividers; stacked mobile, wider reading measure on desktop.
- User rules allow category editing/add; all rules and mappings allow removal.
- Confirmation says “Past transactions are not changed.” The safe Close control receives focus.
- Summaries are read-only; choose a merchant to fetch one profile, avoiding N+1 reads.
- Page navigation replaces pages rather than retaining unbounded client history.
- All requests validate contracts; scope changes abort requests and purge page state.
- Uncertain writes require refreshing saved data before another write; no auto-replay.
- Follow the approved fluid shell (which supersedes DESIGN_BRIEF's old sidebar):
  desktop destination after Claims, mobile Account entry; existing navigation motion.
- Scope: merchants contracts/service/HTTP, main router, rate coverage; learned feature,
  route, shell/nav, bar component, boundary error codes, tests and validation record.
- Forward/rollback: additive APIs and UI only; deploy backend before frontend;
  rolling back code retains financial/history data, with no backfill or contraction.
- Verify new-route tenancy, role checks, pagination, audit rollback, future lookup
  removal and byte-identical financial/history snapshots after both delete paths.
- Run focused/full backend and frontend static/unit gates on assigned services only.
- Independent review; browser/build execution and Git writes belong to supervisor.
