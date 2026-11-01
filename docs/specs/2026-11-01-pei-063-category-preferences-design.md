# PEI-063 — Explicit category preferences (FULL, backend only)
Authority: engineering §6.24/30/31, DESIGN §17.2/18.5, SECURITY, ADR-0027.
Scope: contracts/provider/publication, items/confirmation, preference model/API,
migration and offline tests; no UI or prompt memory injection.
## Contracts and ownership
- Optional item concept uses existing NFKC/casefold/whitespace normalization;
  reject blank/control characters and normalized length >64; missing/null stays null.
- Gemini v3 supplies indexed item concepts/categories only; application copies
  extraction descriptions, money and sources. Text v1 remains unchanged.
- Store nullable transaction_items.concept_key; old proposals/writers remain valid.
- Ledger preference unique by concept; same-ledger category FK, source CHECK,
  NUMERIC confidence, observation count and nullable creator; active expense targets.
- Viewer list uses keyset pagination; editor create/patch/delete use existing
  authorization/body/session boundaries, private errors and same-commit audit IDs.
- POST promotes an existing learned rule; explicit duplicates conflict. PATCH sets
  an explicit rule; user confidence is 1.0000 and learning cannot modify it.

## Learning and concurrency
- Shared PEI-061 confirmation hook learns only effective explicit confirmations.
- Serialize confirmation and preference writes with ledger NO KEY UPDATE before
  category/item locks; no-op confirmations remain no-ops; rollback is atomic.
- Read only affected concepts, confirmed items, ordered by updated_at then ID;
  updated_at is written only on effective confirmation; UUID breaks batch ties.
- SQL aggregates consecutive agreement over distinct saved items; return at most
  one result per affected concept, never load financial history into application/AI.
- Three latest must agree on an active expense category; k consecutive agreements
  gives existing Decimal mapping_confidence(k). Disagreement/null removes learned
  rule; user rule always wins. Corrections move that item to the latest position.

## Application, rollout and proof
- After semantic contract validation, bulk-load active same-ledger preferences;
  annotate stored items with category_preference; omit new metadata on legacy HTTP.
- Rebuild grouped allocations only if all items have valid categories/totals and
  Decimal item sum equals transaction amount exactly; otherwise preserve allocations
  for mandatory PEI-054 repair (including tax/remainder → Unclassified).
- Migration 20261101_0023 → 20261101_0020 expands without backfill/data rewrites.
  Switch readers/workers together: old readers reject new item JSON fields.
  Rollback retains expanded readers/schema; downgrade refuses populated new data.
- Offline contract/provider/API/learning/application/atomicity/concurrency tests,
  PostgreSQL+SQLite migration proofs, full backend/static checks, independent review.
