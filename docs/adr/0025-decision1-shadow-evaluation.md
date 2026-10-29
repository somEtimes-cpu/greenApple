# ADR-0025: Isolated Decision-1 shadow evaluation

Status: accepted; privacy conflict resolved by user decision 2026-10-29; FULL.

## Authority and verified provider contract
- Supersede PEI-058's OpenAI-compatible /api/v1 sketch: the supervisor verified
  POST {DECISION1_ENDPOINT}/alpha/decisions with model/state/questions.category.
  Base endpoint is https://openrouter.ai/api. Other gateway protocols require
  adapter changes; configuration alone cannot promise protocol compatibility.
- Migration is 20261022_0016, down_revision 20261021_0015: PEI-057 has no migration.
- DECISION1_SHADOW defaults off (absent/blank); no config/calls/rows while off. On
  requires endpoint/key/dated model at API and worker startup; reject latest aliases.
- OpenRouter account ZDR, no training-permitted providers and prompt logging off
  remain operator prerequisites. This change does not configure or verify accounts.

## Data and transport boundaries
- Separate RQ job after acknowledged proposal commit, using the existing queue.
  Queue args contain only initiating user, ledger and proposal IDs, never text.
- Current editor/owner membership and proposal ledger predicates gate all IO.
  Rebuild bounded interpretation context, without merchant history; direction
  scope allows active inflow/outflow/both choices; exclude it from Gemini JSON so
  authoritative prompts and API shapes stay unchanged, including with shadow off.
- Cap at 50; mark context/option truncation. Unknown direction or <2 choices
  records skipped. Values use category names (the schema has no descriptions);
  opaque per-request cN keys map back to UUIDs locally, never sent to the provider.
- User decision 2026-10-29 supersedes the original raw-text requirement: typed
  entries send exactly {merchant: merchant_display_name}, else source_name, from
  PEI-057's grounded proposal. Without either name, record skipped and make no call.
  Never load raw typed text; never send typed descriptions, items or raw input.
- Evidence state contains only extracted merchant and item descriptions. Structured
  prices/amounts/payment fields, raw OCR, source text, notes, images, history and IDs
  never cross this boundary. Both paths project structured names; no text redaction.
- Treat state/criteria as untrusted data, with fixed question instructions and no
  tools. Reject unknown fields, missing answers, wrong types/model/choice/key set,
  nonfinite/out-of-range numbers and probabilities outside sum tolerance 0.001.
- Decode JSON numbers directly to Decimal; store NUMERIC probabilities/confidence
  and cost. Bounded streamed response and 10s overall/HTTP attempt deadline.
  Require identity content encoding before reading (no decompression expansion).
  trust_env=False, no redirects; at most one retry for timeout/transport/408/429/5xx.
- Errors/logs use fixed codes without body, text, key, endpoint or exception details.

## Persistence, isolation and comparison
- decision_shadow_results owns telemetry only; no API response changes or public
  endpoints. Direct ledger FK, same-ledger proposal/category FKs, unique proposal,
  status/numeric checks and a ledger index defend structural scope.
- A committed failed row claims the proposal before a call; duplicate delivery
  does nothing. Success updates only that row; crashes remain failed. No network
  transaction or mutation of proposal/status/financial data/retry state occurs.
- Enqueue/storage failures are best effort fixed events; an unavailable queue or
  process death between commit/enqueue can omit an observation. No outbox/backfill.
  This limited evaluation does not claim exactly-once delivery or complete costs.
- Report CLI is a trusted DB-operator tool, not an end-user authorization API.
  Every query/join is ledger-scoped. Fetch 10 candidates at a time (each ≤4 MiB), no N+1.
- Accepted confirmed transaction's largest allocation is the label; tie-break by
  category UUID. Zero/no allocations have no label and are excluded from accuracy.
  Canonical Unclassified UUID is a class, not a dropped/null label.
- Original normalized Gemini Argon allocation is the baseline; other providers
  are explicitly excluded from paired metrics, not misrepresented as Argon. Null
  category maps to Unclassified. Compare baseline accuracy and Decision agreement
  on the same accepted labeled cohort. Rejected/pending/voided are not accuracy data.
- Buckets are [0,.5), [.5,.8), [.8,.95), [.95,1]. Print counts and exact Decimal
  ratios, all-status skipped/failed counts and known cost; mark unknown cost counts.

## Migration, rollback and proof
- Add only the new table/index; no existing-row rewrite or backfill. Upgrade before
  enabling new code; old binaries continue to ignore the additional table.
- Rollback: set off and drain shadow jobs, retain schema/telemetry. Explicit
  downgrade after stopping new readers/writers drops only shadow evaluation data.
- Offline fake transport + PostgreSQL integration cover alpha drift, limits,
  privacy, fresh membership, foreign IDs, duplicates, publication failure isolation,
  Decimal report fixtures and populated PostgreSQL/SQLite upgrade/down/upgrade.
- Independent design/security/quality review plus focused/full backend gates.
  Supervisor-only opt-in smoke sends one synthetic input; never run during CI.
