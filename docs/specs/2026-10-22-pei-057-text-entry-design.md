# PEI-057 — Natural-language entry

Status: implementation design; FULL review; 2026-10-22.

- Extend ADR-0023 with a text-only wire schema: candidate index, semantic choices,
  grounded merchant/source text, context payment-method ID and proposed date.
- A pure text-grounding module extracts exact decimal strings (≤4 places),
  recognizes explicit currencies, and resolves relative dates from context.today.
  Gemini cannot return monetary values; invalid indices leave the total unknown.
- Reuse `_grounded_date` for absolute dates; relative dates must equal the code
  result. Missing or ungrounded dates remain null with missing_date.
- Multiple monetary candidates and conflicting/ambiguous currencies receive
  closed review codes. Never add tip or total using model arithmetic.
- Payment IDs must belong to the sent context and fresh active ledger references;
  unmatched selections stay null with unknown_payment_method. Merchant/source
  strings must occur in the user's text. Text is delimited untrusted JSON; no tools.
- POST `/api/v1/ledgers/{ledger_id}/proposals` accepts only bounded `{text}`.
  Authorize editor before parsing/calling; build bounded context, release reads,
  interpret under existing timeout, recheck membership, validate, commit, respond.
- Store raw_user_input, origin=natural_language and null evidence/extraction IDs.
  Reuse validate_semantic_result, PEI-054 and PEI-056 Accept/Reject; never auto-save.
- No create idempotency-key mechanism exists; explicit retries may create another
  pending proposal, never another transaction automatically. No automatic retry.
- Use sanitized 422/502 failures and 503 with Retry-After; no private diagnostics.
- Add a compact Describe it control above the unchanged manual form. Keep text
  and submission state independent and memory-only; fence responses by scope and
  purge on session/ledger loss. Reuse D4 review without an image column.
- Scope: proposal grounding/provider/contracts/service/HTTP, route inventories,
  semantic fixtures/grading, proposal frontend, New transaction composition/tests.
  No reports/targets/navigation/app-shell edits, dependencies or schema migration.
- Proof: extractor/date/provider/route privacy and isolation tests; strict text
  eval fixtures (offline); frontend units and written desktop/mobile Playwright.
- Run required backend and frontend validation; supervisor runs browser/live eval.
- Independent design and final security/quality reviews cover bounds, stale role
  checks, exact money, user review, compatibility and regression callers.
- Rollback removes the entry control/route; existing proposal data remains readable
  by this version and Accept requires explicit review. See ADR-0024 for rollout.
