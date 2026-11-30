# AGENTS.md

Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) before changing behavior, and
[docs/OPERATIONS.md](docs/OPERATIONS.md) before changing `deploy/` or `scripts/`.

## Non-negotiables

**Money**
- `Decimal` / `NUMERIC` only. Store non-negative amounts; `direction` gives the sign.
- Allocations sum exactly to the transaction amount. `Unclassified` is valid.
- Never drop unmatched money because item extraction is incomplete. Items are optional.
- Models never do authoritative arithmetic. Transfers are not income or spending.
  Refunds and reimbursements are distinct.
- Void financial transactions; don't hard-delete them. No `category_id` on `transactions`.

**Tenancy and auth**
- External IdP (Supabase) plus server-side JWT verification. No custom passwords.
- Every tenant-owned query or write is scoped by the authenticated ledger
  membership (`require_ledger_role` → `LedgerAccess`). Never trust client user or
  ledger IDs.
- New tenant-owned roots get a direct `ledger_id`. Cross-ledger read, update,
  delete and download must fail, and should return 404 rather than reveal existence.
- Evidence objects stay private. Use short-lived URLs only.

**AI**
- Models return typed data that is validated with Pydantic and business rules
  before persistence. Store raw extraction separately from interpretation.
- Application code orchestrates the calls. Unknown beats fabricated. User
  corrections beat model guesses.
- Send bounded, retrieved context, never the whole history. No real receipts in the
  repo or in CI.

**Data and infra**
- Every schema change gets an Alembic migration that is forward-safe and never
  rewrites user financial data. Backfills are explicit and idempotent.
- UTC timestamps internally. The ledger timezone is stored separately.
- Never commit secrets or a production `.env`. `.env.example` holds names only.
- Don't add infrastructure without a concrete need. No Kubernetes, no open ports
  and no Tailscale Funnel. The only public path is the outbound Cloudflare tunnel
  behind Cloudflare Access (docs/OPERATIONS.md section 8).

## Code

- Backend: Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 typed mappings, uv,
  Ruff, mypy, pytest. Put logic in service functions that take the authorization
  context, e.g. `get_transaction_for_ledger(transaction_id=..., ledger_id=...)`.
- Frontend: strict TypeScript, Next.js App Router, zod at API boundaries. Don't
  duplicate backend financial logic. Accessibility is required: labels, keyboard
  use and focus states.
- Style consistency: every screen and control uses the shared look. That means
  the color tokens in `app/globals.css`, the primitives in `components/ui/`
  (Field, Select, MultiSelect, Button, Card, Chip and so on) and plain-language
  copy, with statuses shown through labels such as `statusLabel` and never as raw
  enum values. No browser-default chrome: selects open the styled list
  (`SelectPickerScope`), and date, file and checkbox inputs are restyled. Before
  adding a new control, check it on desktop and mobile against an existing one.
- Phone parity: the iPhone app (`ios/`, tokens in `ios/GreenApple/Theme.swift`) and the
  web at phone widths are one design, with the same tokens, wording and flows. A
  change to either phone design lands in the other in the same PR. The desktop web
  may differ.
- Keep changes small and coherent. Prefer extending existing modules over adding layers.

## Tests

- Backend changes: `make check-backend`. Frontend changes: `make check-frontend`,
  plus the relevant Playwright flows (`make test-e2e`) at mobile and desktop sizes.
- Every tenant-owned endpoint needs a test for the allowed member and a test for
  an unrelated user being denied.
- Financial operations need tests for decimal precision, invalid allocation sums,
  zero or partial refunds and reimbursements, and unknown/unclassified states.
