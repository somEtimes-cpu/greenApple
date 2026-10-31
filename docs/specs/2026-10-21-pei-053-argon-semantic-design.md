# PEI-053 Gemini Argon semantic provider

Backend only; user decisions and ADR-0019 D6 govern this FULL-tier change.
No frontend/HTTP contract change, dependency, live call, or plan-file edit.

## Boundaries and invariants
- Reuse the extraction adapter's client construction, schema allowlist, disabled
  tools/recording, log suppression and response parsing in `app/ai/gemini_client.py`.
  Preserve OCR configuration, limits and error classification exactly.
- Gemini sees extraction, bounded context and optional user input only in separate
  delimited JSON data sections; fixed instructions live only in system_instruction.
- Request a strict semantic-only shape: direction, kind, date, category ID, confidence,
  review reasons. No model-supplied amount, allocation math or fabricated items.
- Assemble the existing SemanticProposal from those choices and extracted facts:
  copy total/currency; accept ISO or model dates only with raw year/month/day support
  and range 2000-01-01..today+1; allocate to a context category or Unclassified.
  Ambiguous mixed purchases may remain Unclassified; itemization stays optional.
  Raw text alone cannot authorize a monetary amount; PEI-057 owns that entry flow.
- Reject/neutralize category IDs outside the supplied context before publication;
  PEI-054 still validates fresh ledger references and repairs allocations.
- Extend the internal result envelope with nullable per-call usage and prompt
  version; providers may retain the existing bare SemanticProposal return.
  Preserve exact structured provider output privately; never expose it in HTTP.
- Enforce 1 MiB request, 4,096 output tokens, 50s HTTP / 60s overall deadlines.
  Transient 408/429/all 5xx/transport/timeouts retry twice at 10/30s; permanent
  errors immediately retain the existing semantic_failed public code.

## Data / compatibility / rollout
- Migration 0015 adds nullable prompt/output/thinking token counts to proposals;
  no backfill or changed financial rows. Old readers/writers ignore the columns.
- Upgrade schema before new workers/API; retain schema on application rollback.
  Explicit downgrade removes only telemetry, using SQLite-safe batch operations.
- Mock remains default; gemini requires key plus pinned Argon model configuration.

## Implementation and proof
1. Share transport safety; implement metadata/factory and OCR/semantic startup checks.
2. Wire publication telemetry, migration and run-fenced retry propagation.
3. Add nine realistic-date cases plus strict injection grading and opt-in harness.
4. Run fake-client/privacy, persistence/retry/migration tests, lint/types, full
   backend suite, then independent security/quality review; no live evaluation.
