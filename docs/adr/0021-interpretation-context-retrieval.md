# ADR-0021: Interpretation context retrieval

Status: accepted · 2026-10-19 · PEI-051 · FULL; this ADR is the spec.

## Scope and authorization
- Internal `build_interpretation_context(session, *, access, now, merchant_hint)`;
  no route, persistence, model call, prompt, schema change or new dependency.
- Accept server-resolved `LedgerAccess`; recheck its user/ledger membership with
  the ledger read. Missing/revoked/foreign membership raises `LedgerNotFound`.
- Require a clean inactive session; own a read-only repeatable-read transaction
  with existing 5s lock / 10s statement timeouts. Return only after completion.
- `now` must be aware with UTC offset zero; convert to ledger IANA timezone for
  `today`. Read default currency from `Ledger.base_currency`; never wall-clock time.

## Bounded context
- Active categories only (`is_active`), active payment methods only (`active`).
- APIs have no creation count cap. Sort by SQL lower(name/label),
  then UUID ascending; fetch limit+1, return ≤500 / ≤100 with truncation booleans.
- Payment label is nickname, else network, else type; omit card metadata.
- Keep the real system category in the list if selected; never inject one.
  Map its Unclassified history allocations to null; null always remains valid.
- Hint length uses the contract's 255-character label bound. Missing, empty or
  overlong hints yield empty history without querying transactions; never log it.
- Compare both operands using `btrim(regexp_replace(lower(normalize(x, NFKC)),
  '\s+', ' ', 'g'))` in PostgreSQL (`en_US.utf8`); no fuzzy/LIKE/embedding matching.
- Accepted limitation: lower() does not equate ß/ss or final sigma; fewer matches.
- Fetch ≤10 confirmed transactions in this ledger, ordered occurred_on DESC,
  created_at DESC, id ASC. Current status enum has only confirmed/voided; draft
  proposals are future PEI-052 data and are never queried.
- History exposes only date, direction, kind, payment_method_id and allocation
  category IDs (existing category_id order). No amounts, notes, merchant text,
  source_name, evidence, transaction/user IDs: these are unnecessary for patterns
  and would expose private financial/source data to the future semantic model.
- Bound each allocation list to 100; read at most 101 to fail closed on oversized
  legacy sets rather than silently inventing a partial categorization.
- Three SELECTs without history, four with it (ledger/membership, categories,
  methods, transactions with bounded lateral allocations); four SET statements.
  SQL filters/limits before returning rows; no N+1 or full-history transfer.
- Matching scans eligible ledger rows without a normalized index; 10s timeout
  bounds execution. An indexed normalized key requires measured need and an ADR.

## Deferred work and delivery
- §9 deviations: aliases, stats, exact/similar item mappings and explicit
  preferences await PEI-064 (PEI-061..063); reimbursement groups await PEI-075
  after PEI-071. No placeholder fields/tables. §31 user Save policy is unchanged.
- Plan: strict contract + service; PostgreSQL isolation/bounds/Unicode/query-count
  tests; semantic and service regressions; Ruff/mypy; independent security review.
- Rollback removes the unused service and additive contract fields; no data work.
