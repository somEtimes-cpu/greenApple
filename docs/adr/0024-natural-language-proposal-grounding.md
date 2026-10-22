# ADR-0024: Natural-language proposal grounding

Status: accepted for PEI-057 implementation, 2026-10-22 (user-approved contract).

## Decision and authority
- Extend ADR-0020/0021/0023: text creates a pending proposal, never a transaction.
- Use POST `/api/v1/ledgers/{ledger_id}/proposals` with `{text: str}` and 201
  ProposalView. This deliberately supersedes V1 §19's `/proposals/from-text` sketch.
- Enforce RawUserInput's 4000-character maximum, reject blank text/extra fields,
  reject nonrepresentable text and bound streamed JSON bytes before parsing. Authorize owner/editor first;
  viewers get 403 and unrelated ledgers get the same neutral 404 as absent ones.

## Deterministic facts and semantic choices
- Code extracts nonnegative plain decimal candidates, with ≤4 fractional places
  and NUMERIC(19,4) magnitude bounds; retain their exact source strings. Reject
  partial matches of negatives, grouped/exponential numbers, clocks and complete
  or recognizable incomplete dates. Source numbers never fill missing date parts.
- The text-only model schema selects amount_candidate_index or null, never money.
  Code copies the indexed string and constructs the one equal allocation. Multiple
  candidates always add ambiguous_amount, even if the model selects one.
- Explicit recognized ISO currency codes or symbols win over ledger base currency.
  Recognize codes case-insensitively beside amounts or after in/currency.
  Resolve common symbols deterministically ($ USD, € EUR, £ GBP, ¥ JPY, ₹ INR); a
  currency code qualifies an ambiguous symbol. Conflicting/ambiguous currency
  evidence adds ambiguous_currency; absent explicit currency uses ledger currency.
  Unknown symbols or non-adjacent currency-like words require currency review.
- A model date is only a suggestion: reuse `_grounded_date` for digit/month-name
  evidence, or match code-resolved today/yesterday/weekday (last occurrence on or
  before context.today). Conflicting relative dates stay unknown. No silent today.
- context.today already reflects ledger timezone. No second model or wall-clock
  date calculation. Model dates must agree with deterministic relative resolution.
- Payment selection must be an ID from context.payment_methods. Add optional
  payment_method_id to the semantic candidate; fresh PEI-054 references recheck it.
  Unknown payment selections become null plus unknown_payment_method; any hint
  or merchant/source text must be a literal span of user input, never invented.
- Input/candidates/context are delimited untrusted JSON, without model tools.
  Unknown facts remain null with closed reasons; all proposals require review.

## Persistence, failures and retries
- Existing nullable evidence_bundle_id/document_extraction_id, raw_user_input and
  origin=natural_language already support this shape. No migration or backfill.
- Build bounded context in its existing short read transaction; do not hold a
  database transaction during the provider call. Recheck and lock membership in
  the short publication transaction, then validate_semantic_result and PEI-054.
- Preserve provider usage metadata and private raw output using existing columns.
  Reads omit raw input/output. Success is returned only after acknowledged commit.
- Existing 60-second wrapper/50-second transport deadlines apply. Transient
  failures return sanitized 503 with Retry-After; invalid requests 422 and invalid
  model output 502. Provider text is never returned or logged.
- No existing create idempotency-key pattern was found. This route creates one
  pending proposal per successful explicit request. Do not automatically retry;
  a lost response may leave an unused draft. Accept remains idempotent by ID.

## UI, compatibility and rollback
- Describe it owns memory-only text independently of the manual draft. Session or
  ledger loss cancels requests, fences stale responses and purges private state.
- Reuse D4 review/actions with no image column for null evidence_bundle_id;
  acceptance navigates to the transaction. Show validation/offline/503 cooldowns.
- New optional payment field and review codes are additive to stored JSON, but
  older strict frontend readers reject unknown fields. Deploy compatible readers
  with the backend; do not enable text entry against older frontend assets.
- Rollback disables new entry first and retains expanded readers for existing
  text drafts. No financial data deletion, schema downgrade or contraction.
- Offline tests cover scope, privacy, money/date grounding, ambiguous drafts and
  shared receipt/manual regressions. Strict eval fixtures are supervisor-run live;
  browser tests are written here and run by the supervisor outside the sandbox.
