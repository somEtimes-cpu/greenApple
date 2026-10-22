# ADR-0023: Gemini Argon semantic provider and proposal usage

Status: accepted for PEI-053 implementation, 2026-10-21 (user provider decision).

## Provider and prompt contract
- Direct Google `google-genai`, already locked by PEI-046; no gateway/dependency.
  Mock remains default. `SEMANTIC_PROVIDER=gemini` requires `GEMINI_API_KEY` and
  `GEMINI_SEMANTIC_MODEL`; accept `gemini-4-argon` and the extraction-style dated
  preview/date/number suffixes. No default model, latest alias or live discovery.
  Invalid configuration fails API/worker startup; workers also validate OCR config.
- Share client lifecycle, schema allowlist, tool disabling, response text parsing
  and SDK log suppression in `app/ai/gemini_client.py`. OCR behavior is unchanged,
  including its narrower transient status set. Disable SDK recording/replay,
  environment proxies, redirects and SDK retries; use only Google's fixed endpoint.
- Instructions are fixed system text. Extraction, bounded InterpretationContext
  and optional raw input are JSON in separate BEGIN_UNTRUSTED_*/END_UNTRUSTED_*
  sections. JSON escapes embedded newlines; delimiters inside strings stay data.
  No tools, function calls, external memory or explicit cached content are used.
- The provider wire schema contains direction, kind, date, a context category UUID,
  confidence and closed review codes only. This intentionally narrows the sample
  model-output shape in DESIGN §34: monetary fields cannot enter from this model.
  Local strict Pydantic validation enforces constraints removed from Google schema.
- Application assembly copies total/currency without rounding and allocates equally.
  ISO dates take precedence; model dates interpret date_raw using today/timezone.
  Accept only real dates in 2000-01-01..today+1 with raw year/month/day tokens
  (two-digit years and English month names allowed); absent raw stays unknown.
  Consume distinct numeric tokens, prefer explicit four-digit years, and exclude
  clock values so partial dates cannot borrow missing components from timestamps.
  Unknown facts require review; category IDs outside the sent context
  become Unclassified with unknown_category, even if they exist elsewhere locally.
  Existing SemanticProposal, validate_semantic_result and PEI-054 validation still
  gate publication. Fresh ledger membership/category checks and run fences remain.
- One whole-transaction category is supported by this adapter. Ambiguous mixed
  purchases may remain Unclassified; no mandatory or fabricated itemization.
  Text-only money remains unknown until PEI-057 supplies its validated entry path.
- Bound delimited input to 1 MiB, output to 4,096 tokens and 1,000,000 text chars;
  50s HTTP / 60s overall deadlines. Reject blocked, truncated and non-text output.
  Model/category manipulation remains possible; review and explicit Save remain
  mandatory. Fake-client tests establish boundaries, not live semantic accuracy.

## Failures and usage
- SemanticUnavailable extends SemanticError for 408/429/all 5xx, timeouts and
  transport failures. Preserve it across wrapper sanitization; retry the existing
  run twice after 10/30s, reusing extraction. Other errors fail immediately.
  Exhaustion retains the existing semantic_failed code and interpretation-failed
  event; no exception/provider text enters logs, including SDK diagnostics.
- Extend the internal SemanticResult envelope with usage and prompt version.
  SemanticModelProvider can return this envelope or the existing SemanticProposal;
  mock and existing test providers retain their bare return. No mutable last-usage
  state, HTTP schema changes, or frontend/route inventory changes.
- Persist prompt_tokens, output_tokens and thinking_tokens from usage_metadata
  on each successfully published call, plus gemini-semantic-v2 prompt version.
  Counts are nullable strict nonnegative 32-bit integers, revalidated at publication;
  missing metadata/mock counts stay null. No prices or private usage diagnostics.
  Failed calls without a proposal have no row to attach usage to; no call ledger
  is introduced. Replayed publication preserves the already stored counts.

## Migration and rollback
- Migration 0015 adds only nullable token columns/checks, without backfill or
  financial changes. PostgreSQL uses ALTER; SQLite uses batch table recreation
  where required, preserving existing logical rows and constraints.
- Upgrade before deploying new readers/writers. Old binaries omit/ignore counts
  during overlap. Drain workers before rolling application code back; keep the
  expanded schema, or select mock to disable real calls. Explicit downgrade loses
  only telemetry; run it after new code is stopped, with operator authorization.

## Evaluation and proof
- Nine synthetic PEI-046 extraction types plus 15 injections: five commands in
  merchant/items/raw_text (salary, zero amount, ignore rules, fake JSON, foreign ID).
  Realistic raw dates must normalize correctly; injections use baseline grading,
  with no review-reason escape. Amazon allows Personal or Unclassified.
- CI uses injected fake clients through request/schema and PostgreSQL publication;
  assert exact money, context-only category IDs, review flags, raw-output privacy,
  usage, transient/permanent retries, and populated SQLite/PostgreSQL up/down.
- `backend/scripts/eval_semantic.py --model ID` is supervisor-only live evaluation;
  environment key only, no dotenv/files. Prints per-case results and known token
  totals, marks missing counts, never prints source/provider text. Not run live.
- Independent design and final security/quality reviews plus focused/full backend
  checks are recorded in the ticket validation note; no production deployment.
