# Architecture

## Product in one paragraph

A personal financial record, not a budgeting app. Evidence comes first: the user
captures a receipt, screenshot, PDF or short note; application code runs
extraction and interpretation; the user confirms a compact proposal; the saved
transaction keeps its evidence. The phone is optimized for capture, the desktop
for history, reports and correction. Monthly targets are reference values only:
the app does not nag or score. Reimbursements exist to keep the user's own
history accurate, not to track who owes whom.

## Principles that shape the code

- **Unknown is valid.** Unclassified allocations, unknown items and "no reliable
  match" are normal states. Never invent missing financial facts.
- **Deterministic money.** `Decimal`/`NUMERIC` only. Amounts are non-negative
  magnitudes; `direction` (inflow/outflow) carries the sign. Totals, allocation
  sums and reimbursement balances are computed by code, never by a model.
- **Models observe and interpret; code orchestrates.** Each model returns typed
  data that is validated (Pydantic and business rules) before it is persisted.
  Raw extraction is stored separately from semantic interpretation.
- **User corrections outrank model guesses** and feed personalization.
- **Itemization is optional.** A transaction can always be saved without items.

## Domain model

| Concept | Notes |
|---|---|
| `User`, `Ledger`, membership | Every tenant-owned root carries `ledger_id`. Roles: viewer < editor < owner. |
| `EvidenceBundle` / `EvidenceFile` | An ordered multi-image or PDF bundle. Files are hashed. After preprocessing only one plain baseline sRGB JPEG per page (at most 2200 px) and a 320 px JPEG preview are kept: orientation is applied, then EXIF, colour profiles and other metadata are dropped and transparency is flattened onto white. The original is deleted once both copies are verified. Receipts stored in the older WEBP/PNG/thumbnail layout stay viewable until `app/evidence/convert.py` rewrites them. Status runs `uploaded → queued → preprocessing → extracting → interpreting → review_required/ready → saved` (or `failed`). Cancelling a receipt in progress deletes it; only `preprocessing`, which writes image objects, refuses and the app retries until it ends. A job whose receipt was deleted mid-run fails its run-id check and saves nothing. |
| `DocumentExtraction` | Raw objective extraction (fields and items, with provenance to file/page/region). |
| `TransactionProposal` | Semantic interpretation awaiting the user. Accepting it creates the transaction. |
| `Transaction` | `direction` + `transaction_kind` (purchase, income, refund, reimbursement, transfer, adjustment). Status `confirmed` or `voided`: void, never hard-delete. There is no `category_id` column. |
| `TransactionAllocation` | Category split. Allocations must sum exactly to the amount. `Unclassified` is allowed. |
| `TransactionItem` | Optional line items, mapped to merchants and items. |
| `TransactionRelation` | Links such as partial refunds. A refund is not a reimbursement. |
| `ReimbursementGroup` | A claim: member expenses plus the payments received for them. |
| `CorrectionEvent`, `UserCategoryPreference`, merchant stats, item mappings | Personalization history. Surfaced in the Learned rules UI. |
| `MonthlyTarget`, `AuditEvent`, `SuggestionDismissal`, account-deletion tombstone | Supporting records. |

Transfers are never silently turned into income or spending.

## Evidence pipeline

1. `POST` upload (`app/evidence/upload.py`) stores the originals privately in S3
   and enqueues a job. The queue uses JSON with UUID-only arguments.
2. The RQ worker (`app/jobs/worker.py`) preprocesses the files into the JPEG copy and
   preview, and records their hashes (`app/evidence/preprocessing*.py`).
3. Extraction (`app/extraction/`): Gemini Flash-class model, or `mock`. It handles
   overlap deduplication across images and writes a `DocumentExtraction`.
4. Interpretation (`app/proposals/`): a stronger Gemini model with a bounded,
   retrieved personalization context (never the full history). Its output is
   validated and grounded (dates, text) and becomes a `TransactionProposal`.
5. The user reviews or edits the proposal and accepts it. That creates the
   transaction, its allocations and its evidence link. Edits are recorded as
   correction events.
6. Optional: `decision_shadow` runs a second model in shadow mode for comparison.
   It is off unless `DECISION1_SHADOW` is configured and never affects saved data.

Text entry ("describe it") skips the upload and goes straight to interpretation.

## Auth and tenancy

- Supabase Auth owns credentials and TOTP MFA. The backend verifies ES256/RS256
  JWTs against JWKS (`app/auth/`). There is no custom password storage and no auth
  bypass in any environment.
- `GET /api/v1/me` provisions the local user, a Personal ledger, an owner membership
  and the default categories atomically.
- Handlers declare a minimum role with `Depends(require_ledger_role("editor"))`.
  Services take that `LedgerAccess` and scope every query and write to
  `access.ledger_id`. Client-supplied user or ledger IDs never grant authority.
- Unauthorized and missing resources both return 404 (no existence leak).
  Insufficient role returns 403.
- Signup is `SIGNUP_POLICY=invite_only` with a backend `SIGNUP_ALLOWLIST` by default.
- Users enrolled in MFA must present AAL2 tokens (`users.mfa_required`).
- Evidence downloads use short-lived presigned URLs. Buckets are never public.
- Rate limits (`app/http/rate_limits.py`) apply to `/me` admission and to writes.

## Code layout

```
backend/app/
  main.py            app factory, routes, /health/live, /healthz
  auth/ provisioning/ accounts/        identity, /me, MFA policy, account deletion
  transactions/ categories/ payment_methods/ monthly_targets/
  evidence/ storage/ extraction/ proposals/ ai/ jobs/ decision_shadow/
  merchants/ category_preferences/ corrections/ suggestions/
  reimbursements/ reports/ exports/ monitoring/ audit.py
  models/            SQLAlchemy 2 typed mappings
frontend/
  app/               routes: today (/), transactions, evidence, reports, targets,
                     reimbursements, learned, login
  features/<area>/   api.ts + contracts.ts (zod) + controller/view per feature
  components/ui/     shared primitives;  lib/  auth, api transport, motion
```

The frontend validates API payloads with zod at the boundary and never duplicates
backend financial logic.
