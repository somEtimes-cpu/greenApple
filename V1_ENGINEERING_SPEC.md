# V1_ENGINEERING_SPEC.md

# Personal Expense Intelligence — V1 Engineering Specification

**Status:** implementation contract  
**Companion document:** `DESIGN.md`  
**Audience:** Codex / developers / reviewers

---

## 1. V1 outcome

V1 must be a secure, mobile-first, multi-user-safe web application that can replace the current spreadsheet workflow and support the core receipt-first experience.

A user must be able to:

1. authenticate;
2. receive a private personal ledger;
3. manually record income/outflow;
4. assign one or more category allocations;
5. upload one or many evidence files;
6. process evidence asynchronously;
7. receive a typed transaction proposal;
8. correct/save the proposal;
9. view evidence from transaction history;
10. create reimbursement groups and attach expenses/payments;
11. view monthly cash-flow and adjusted personal-spending summaries;
12. benefit from correction-driven personalization.

V1 must be deployable both:
- privately on a Dell XPS using Docker Compose + Tailscale; and
- later on a public cloud environment without changing domain architecture.

---

# 2. Technology choices

## 2.1 Frontend

- Next.js (App Router)
- React
- TypeScript strict mode
- Tailwind CSS
- React Hook Form
- Zod for client boundary validation
- TanStack Query for server state where useful
- PWA manifest; installability can be phased but architecture must remain PWA-compatible
- Playwright for end-to-end testing
- Vitest for unit/component logic

## 2.2 Backend

- Python 3.12+
- FastAPI
- Pydantic v2
- SQLAlchemy 2
- Alembic
- PostgreSQL driver: psycopg 3
- `uv` for dependency management
- Ruff
- mypy/pyright
- pytest
- httpx

## 2.3 Persistence and jobs

- PostgreSQL
- S3-compatible object storage
- MinIO in development/XPS
- Redis
- RQ worker for document processing

## 2.4 Authentication

V1 default identity provider: **Supabase Auth**.

The domain must not depend on Supabase database features. Authentication integration is via standards-based JWT verification.

Backend:
- validates JWT signature against provider JWKS,
- validates issuer/audience/expiry,
- extracts `sub`,
- maps `sub` to local `users.auth_subject`,
- determines authorized ledgers using `ledger_memberships`.

No password hashes are stored in this application's PostgreSQL database.

The provider adapter must remain replaceable by another OIDC/JWT provider.

---

# 3. Monorepo structure

```text
/
├── AGENTS.md
├── CODEX_START_HERE.md
├── DESIGN.md
├── V1_ENGINEERING_SPEC.md
├── SECURITY.md
├── DEPLOYMENT.md
├── IMPLEMENTATION_PLAN.md
├── README.md
├── .env.example
├── docker-compose.yml
├── frontend/
│   ├── app/
│   ├── components/
│   ├── features/
│   ├── lib/
│   ├── types/
│   └── tests/
├── backend/
│   ├── pyproject.toml
│   ├── app/
│   │   ├── api/
│   │   ├── auth/
│   │   ├── db/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── evidence/
│   │   ├── transactions/
│   │   ├── extraction/
│   │   ├── interpretation/
│   │   ├── reimbursements/
│   │   ├── personalization/
│   │   ├── reports/
│   │   ├── storage/
│   │   └── jobs/
│   ├── alembic/
│   └── tests/
├── worker/
│   └── README.md
├── evals/
│   ├── README.md
│   ├── fixtures/
│   └── expected/
└── docs/
    └── adr/
```

The worker should initially reuse the backend Python package/image rather than duplicate business logic.

---

# 4. Identity and tenancy model

## 4.1 Concepts

```text
External Identity Provider
          ↓
        User
          ↓
  LedgerMembership
          ↓
        Ledger
          ↓
  tenant-owned resources
```

A `Ledger` is a financial workspace, not a double-entry accounting ledger.

V1 behavior:
- every newly provisioned user gets one personal ledger;
- the user is an `owner` membership;
- sharing UI is not required;
- the membership model exists now so future shared/household ledgers do not require a destructive migration.

## 4.2 Roles

```text
owner
editor
viewer
```

V1 may only provision `owner`, but authorization code must be role-aware.

Expected permissions:

| Action | owner | editor | viewer |
|---|---:|---:|---:|
| View transactions/evidence/reports | yes | yes | yes |
| Create/edit transactions | yes | yes | no |
| Upload evidence | yes | yes | no |
| Manage reimbursements | yes | yes | no |
| Manage categories/payment methods | yes | yes | no |
| Manage members/ledger settings | yes | no | no |
| Delete ledger | yes | no | no |

---

# 5. Database conventions

- Primary keys: UUID.
- Generate UUIDs with application UUID4 or PostgreSQL `gen_random_uuid()`.
- Money: `NUMERIC(19,4)`.
- Currency: ISO 4217 3-character code.
- Timestamps: `TIMESTAMPTZ`, UTC.
- Transaction amount magnitude is non-negative.
- Direction expresses inflow/outflow.
- JSON model payloads: `JSONB`.
- Enum values may use PostgreSQL enums or constrained strings; migrations must be safe.
- Every tenant-owned aggregate root has a direct `ledger_id`.
- `created_at` and `updated_at` on mutable business records.
- Avoid hard deleting confirmed financial transactions. Use `status=voided` where appropriate.

---

# 6. Core schema

The following is the required conceptual schema. SQLAlchemy names may vary only when semantics remain identical.

## 6.1 users

```text
users
- id UUID PK
- auth_subject VARCHAR(255) UNIQUE NOT NULL
- email VARCHAR(320) NULL
- display_name VARCHAR(255) NULL
- created_at TIMESTAMPTZ NOT NULL
- updated_at TIMESTAMPTZ NOT NULL
```

`auth_subject` is the external JWT `sub`.

## 6.2 ledgers

```text
ledgers
- id UUID PK
- name VARCHAR(120) NOT NULL
- base_currency CHAR(3) NOT NULL DEFAULT 'USD'
- timezone VARCHAR(64) NOT NULL
- created_at TIMESTAMPTZ NOT NULL
- updated_at TIMESTAMPTZ NOT NULL
```

## 6.3 ledger_memberships

```text
ledger_memberships
- ledger_id UUID FK ledgers.id
- user_id UUID FK users.id
- role VARCHAR(16) NOT NULL
- created_at TIMESTAMPTZ NOT NULL

PK (ledger_id, user_id)
```

## 6.4 categories

```text
categories
- id UUID PK
- ledger_id UUID FK NOT NULL
- name VARCHAR(100) NOT NULL
- direction_scope VARCHAR(16) NOT NULL  # outflow|inflow|both
- is_system BOOLEAN NOT NULL DEFAULT false
- is_active BOOLEAN NOT NULL DEFAULT true
- sort_order INTEGER NOT NULL DEFAULT 0
- created_at TIMESTAMPTZ NOT NULL
- updated_at TIMESTAMPTZ NOT NULL

UNIQUE (ledger_id, lower(name))
```

V1 must seed `Unclassified`.

Suggested outflow defaults:
- Food
- Grocery
- Gifts
- Health/Medical
- Home
- Transportation
- Personal
- Investment
- Utilities
- Travel
- Insurance
- Subscription
- Rent
- Other
- Unclassified

Suggested inflow defaults:
- Paycheck
- Bonus
- Interest
- Reimbursement
- Refund
- Other Income
- Unclassified

A category implementation may choose shared `Unclassified`/`Other` or direction-scoped variants, but reporting must remain unambiguous.

## 6.5 monthly_targets

```text
monthly_targets
- id UUID PK
- ledger_id UUID FK NOT NULL
- month DATE NOT NULL       # normalized to first day of month
- target_amount NUMERIC(19,4) NOT NULL
- currency CHAR(3) NOT NULL
- notes TEXT NULL
- created_at TIMESTAMPTZ NOT NULL
- updated_at TIMESTAMPTZ NOT NULL

UNIQUE (ledger_id, month, currency)
```

Optional category targets should be a separate table if/when implemented.

## 6.6 merchants

Global product knowledge may be shared without sharing personal behavior.

```text
merchants
- id UUID PK
- canonical_name VARCHAR(255) NOT NULL
- normalized_name VARCHAR(255) NOT NULL
- merchant_type VARCHAR(64) NULL
- website VARCHAR(500) NULL
- created_at TIMESTAMPTZ NOT NULL
```

## 6.7 merchant_aliases

```text
merchant_aliases
- id UUID PK
- merchant_id UUID FK NOT NULL
- alias VARCHAR(255) NOT NULL
- normalized_alias VARCHAR(255) NOT NULL
- source VARCHAR(32) NOT NULL
- created_at TIMESTAMPTZ NOT NULL
```

No personal spending statistics belong in global merchant tables.

## 6.8 payment_methods

```text
payment_methods
- id UUID PK
- ledger_id UUID FK NOT NULL
- type VARCHAR(32) NOT NULL
- network VARCHAR(32) NULL
- nickname VARCHAR(100) NULL
- last_four CHAR(4) NULL
- institution VARCHAR(120) NULL
- active BOOLEAN NOT NULL DEFAULT true
- created_at TIMESTAMPTZ NOT NULL
- updated_at TIMESTAMPTZ NOT NULL
```

Never store PAN/full card numbers or CVV.

## 6.9 evidence_bundles

```text
evidence_bundles
- id UUID PK
- ledger_id UUID FK NOT NULL
- created_by_user_id UUID FK users.id NOT NULL
- source_type VARCHAR(32) NOT NULL
- status VARCHAR(32) NOT NULL
- title VARCHAR(255) NULL
- user_notes TEXT NULL
- model_summary TEXT NULL
- failure_reason TEXT NULL
- created_at TIMESTAMPTZ NOT NULL
- processing_started_at TIMESTAMPTZ NULL
- processing_completed_at TIMESTAMPTZ NULL
- updated_at TIMESTAMPTZ NOT NULL
```

Statuses:
```text
uploaded
queued
preprocessing
extracting
interpreting
review_required
ready
saved
failed
```

## 6.10 evidence_files

```text
evidence_files
- id UUID PK
- ledger_id UUID FK NOT NULL
- evidence_bundle_id UUID FK NOT NULL
- file_order INTEGER NOT NULL
- original_filename VARCHAR(255) NULL
- media_type VARCHAR(100) NOT NULL
- source_width INTEGER NULL
- source_height INTEGER NULL
- archival_storage_key VARCHAR(1024) NULL
- processing_storage_key VARCHAR(1024) NULL
- thumbnail_storage_key VARCHAR(1024) NULL
- sha256 CHAR(64) NOT NULL
- perceptual_hash VARCHAR(128) NULL
- byte_size_archival BIGINT NULL
- byte_size_processing BIGINT NULL
- created_at TIMESTAMPTZ NOT NULL

UNIQUE (evidence_bundle_id, file_order)
```

## 6.11 document_extractions

Raw/objective extraction is persisted separately from semantic interpretation.

```text
document_extractions
- id UUID PK
- ledger_id UUID FK NOT NULL
- evidence_bundle_id UUID FK NOT NULL
- provider VARCHAR(100) NOT NULL
- model_name VARCHAR(150) NOT NULL
- model_version VARCHAR(150) NULL
- extraction_version VARCHAR(64) NOT NULL
- raw_output JSONB NOT NULL
- normalized_output JSONB NOT NULL
- created_at TIMESTAMPTZ NOT NULL
```

Multiple extraction attempts may coexist.

## 6.12 transaction_proposals

```text
transaction_proposals
- id UUID PK
- ledger_id UUID FK NOT NULL
- evidence_bundle_id UUID FK NULL
- origin VARCHAR(32) NOT NULL  # evidence|natural_language|manual_assist
- raw_user_input TEXT NULL
- semantic_provider VARCHAR(100) NULL
- semantic_model VARCHAR(150) NULL
- prompt_version VARCHAR(64) NULL
- raw_model_output JSONB NULL
- normalized_candidate JSONB NOT NULL
- overall_confidence NUMERIC(5,4) NULL
- requires_review BOOLEAN NOT NULL DEFAULT true
- status VARCHAR(24) NOT NULL
- created_at TIMESTAMPTZ NOT NULL
- accepted_at TIMESTAMPTZ NULL
- rejected_at TIMESTAMPTZ NULL
```

Status:
```text
pending
accepted
rejected
superseded
```

## 6.13 transactions

```text
transactions
- id UUID PK
- ledger_id UUID FK NOT NULL
- direction VARCHAR(16) NOT NULL
- transaction_kind VARCHAR(24) NOT NULL
- amount NUMERIC(19,4) NOT NULL CHECK amount >= 0
- currency CHAR(3) NOT NULL
- occurred_on DATE NOT NULL
- occurred_at TIMESTAMPTZ NULL
- merchant_id UUID FK merchants.id NULL
- merchant_display_name VARCHAR(255) NULL
- source_name VARCHAR(255) NULL
- payment_method_id UUID FK payment_methods.id NULL
- notes TEXT NULL
- status VARCHAR(16) NOT NULL DEFAULT 'confirmed'
- created_from_proposal_id UUID FK transaction_proposals.id NULL
- created_by_user_id UUID FK users.id NOT NULL
- created_at TIMESTAMPTZ NOT NULL
- updated_at TIMESTAMPTZ NOT NULL
```

`direction`:
```text
inflow
outflow
```

`transaction_kind`:
```text
purchase
income
refund
reimbursement
transfer
adjustment
```

`status`:
```text
confirmed
voided
```

Do not add canonical category directly to this table.

PEI-022 implements the sixteen currently supported columns. The eventual
merchant_id and created_from_proposal_id nullable FKs above are staged until their
target tables are implemented; their future requirements remain. Payment references
use an immediate same-ledger composite FK, not global payment UUID alone. See
[ADR-0007](docs/adr/0007-pei-022-transaction-schema.md) for non-negative Decimal,
stored NUMERIC/CHAR boundaries and business-date/history constraints. No service,
posting or CRUD authorization is established by this schema ticket.

## 6.14 transaction_evidence

```text
transaction_evidence
- transaction_id UUID FK NOT NULL
- evidence_bundle_id UUID FK NOT NULL
- relation_type VARCHAR(32) NOT NULL DEFAULT 'supports'
- created_at TIMESTAMPTZ NOT NULL

PK (transaction_id, evidence_bundle_id)
```

## 6.15 transaction_allocations

```text
transaction_allocations
- id UUID PK
- ledger_id UUID FK NOT NULL
- transaction_id UUID FK NOT NULL
- category_id UUID FK NOT NULL
- amount NUMERIC(19,4) NOT NULL CHECK amount > 0
- source VARCHAR(32) NOT NULL
- confidence NUMERIC(5,4) NULL
- user_confirmed BOOLEAN NOT NULL DEFAULT false
- created_at TIMESTAMPTZ NOT NULL
- updated_at TIMESTAMPTZ NOT NULL
```

PEI-023's approved positive/finite row bound, zero-Transaction empty set,
same-ledger pair FKs and exact caller-owned replacement contract are specified in
[ADR-0008](docs/adr/0008-pei-023-transaction-allocation.md). Transaction amounts
remain non-negative; no allocation backfill or automatic remainder is introduced.

The service layer MUST enforce:
```text
sum(transaction_allocations.amount) == transactions.amount
```

`source`:
```text
user
model
learned_rule
item_rollup
default_unclassified
```

## 6.16 transaction_items

Optional enrichment.

```text
transaction_items
- id UUID PK
- ledger_id UUID FK NOT NULL
- transaction_id UUID FK NOT NULL
- item_order INTEGER NOT NULL
- raw_description TEXT NOT NULL
- normalized_description TEXT NULL
- quantity NUMERIC(19,4) NULL
- unit_price NUMERIC(19,4) NULL
- total_amount NUMERIC(19,4) NULL
- category_id UUID FK NULL
- product_identifier_type VARCHAR(24) NULL
- product_identifier_value VARCHAR(128) NULL
- confidence NUMERIC(5,4) NULL
- user_confirmed BOOLEAN NOT NULL DEFAULT false
- metadata_json JSONB NULL
- created_at TIMESTAMPTZ NOT NULL
- updated_at TIMESTAMPTZ NOT NULL
```

## 6.17 transaction_item_sources

Provenance across multi-image evidence.

```text
transaction_item_sources
- id UUID PK
- transaction_item_id UUID FK NOT NULL
- evidence_file_id UUID FK NOT NULL
- page_index INTEGER NULL
- bounding_box JSONB NULL
- raw_text TEXT NULL
- extraction_confidence NUMERIC(5,4) NULL
```

## 6.18 transaction_relations

```text
transaction_relations
- id UUID PK
- ledger_id UUID FK NOT NULL
- from_transaction_id UUID FK NOT NULL
- to_transaction_id UUID FK NOT NULL
- relation_type VARCHAR(32) NOT NULL
- amount NUMERIC(19,4) NULL
- confidence NUMERIC(5,4) NULL
- user_confirmed BOOLEAN NOT NULL DEFAULT false
- created_at TIMESTAMPTZ NOT NULL
```

Types:
```text
refund_of
reversal_of
duplicate_of
related_to
```

Reimbursement membership uses dedicated tables below rather than overloading this relation.

## 6.19 reimbursement_groups

```text
reimbursement_groups
- id UUID PK
- ledger_id UUID FK NOT NULL
- name VARCHAR(255) NOT NULL
- description TEXT NULL
- group_type VARCHAR(64) NULL
- start_date DATE NULL
- end_date DATE NULL
- status VARCHAR(32) NOT NULL
- submitted_amount NUMERIC(19,4) NULL
- approved_amount NUMERIC(19,4) NULL
- reimbursed_amount NUMERIC(19,4) NOT NULL DEFAULT 0
- currency CHAR(3) NOT NULL
- created_at TIMESTAMPTZ NOT NULL
- updated_at TIMESTAMPTZ NOT NULL
- closed_at TIMESTAMPTZ NULL
```

Statuses:
```text
open
submitted
partially_reimbursed
reimbursed
closed
cancelled
```

## 6.20 reimbursement_expenses

```text
reimbursement_expenses
- reimbursement_group_id UUID FK NOT NULL
- transaction_id UUID FK NOT NULL
- reimbursable_amount NUMERIC(19,4) NOT NULL CHECK reimbursable_amount >= 0
- claim_status VARCHAR(32) NOT NULL
- created_at TIMESTAMPTZ NOT NULL

PK (reimbursement_group_id, transaction_id)
```

Claim status:
```text
planned
submitted
approved
partially_approved
rejected
personal
unresolved
```

## 6.21 reimbursement_payments

```text
reimbursement_payments
- reimbursement_group_id UUID FK NOT NULL
- transaction_id UUID FK NOT NULL
- applied_amount NUMERIC(19,4) NOT NULL CHECK applied_amount >= 0
- created_at TIMESTAMPTZ NOT NULL

PK (reimbursement_group_id, transaction_id)
```

The transaction should normally be inflow + `transaction_kind=reimbursement`.

## 6.22 merchant_item_mappings

Personal/ledger-specific memory.

```text
merchant_item_mappings
- id UUID PK
- ledger_id UUID FK NOT NULL
- merchant_id UUID FK NOT NULL
- normalized_descriptor_key VARCHAR(500) NOT NULL
- raw_descriptor_example TEXT NULL
- normalized_product_name TEXT NULL
- preferred_category_id UUID FK NULL
- observation_count INTEGER NOT NULL DEFAULT 1
- correction_count INTEGER NOT NULL DEFAULT 0
- confidence NUMERIC(5,4) NOT NULL
- first_seen_at TIMESTAMPTZ NOT NULL
- last_seen_at TIMESTAMPTZ NOT NULL

UNIQUE (ledger_id, merchant_id, normalized_descriptor_key)
```

## 6.23 merchant_category_stats

```text
merchant_category_stats
- ledger_id UUID FK NOT NULL
- merchant_id UUID FK NOT NULL
- category_id UUID FK NOT NULL
- transaction_count INTEGER NOT NULL DEFAULT 0
- allocated_amount NUMERIC(19,4) NOT NULL DEFAULT 0
- weighted_score NUMERIC(18,8) NOT NULL DEFAULT 0
- last_seen_at TIMESTAMPTZ NOT NULL

PK (ledger_id, merchant_id, category_id)
```

## 6.24 user_category_preferences

Despite the name, scope to ledger so future shared ledgers can have their own convention.

```text
user_category_preferences
- id UUID PK
- ledger_id UUID FK NOT NULL
- concept_key VARCHAR(255) NOT NULL
- preferred_category_id UUID FK NOT NULL
- source VARCHAR(32) NOT NULL
- confidence NUMERIC(5,4) NOT NULL
- created_at TIMESTAMPTZ NOT NULL
- updated_at TIMESTAMPTZ NOT NULL

UNIQUE (ledger_id, concept_key)
```

Example:
```text
concept_key = "skincare"
preferred_category = Health/Medical
```

## 6.25 correction_events

```text
correction_events
- id UUID PK
- ledger_id UUID FK NOT NULL
- user_id UUID FK NOT NULL
- entity_type VARCHAR(64) NOT NULL
- entity_id UUID NOT NULL
- field_name VARCHAR(128) NOT NULL
- previous_value JSONB NULL
- corrected_value JSONB NOT NULL
- context_json JSONB NULL
- created_at TIMESTAMPTZ NOT NULL
```

## 6.26 audit_events

Security/audit trail separate from personalization.

```text
audit_events
- id UUID PK
- ledger_id UUID FK NULL
- user_id UUID FK NULL
- event_type VARCHAR(128) NOT NULL
- resource_type VARCHAR(64) NULL
- resource_id UUID NULL
- request_id VARCHAR(128) NULL
- metadata_json JSONB NULL
- created_at TIMESTAMPTZ NOT NULL
```

Do not store secrets/tokens in audit metadata.

---

# 7. Pydantic contracts

Representative contracts; names may be refined but semantics are required.

```python
from datetime import date, datetime
from decimal import Decimal
from typing import Generic, Literal, TypeVar
from uuid import UUID
from pydantic import BaseModel, Field

T = TypeVar("T")

class ConfidenceField(BaseModel, Generic[T]):
    value: T
    confidence: Decimal = Field(ge=0, le=1)
    sources: list[str] = []

class Money(BaseModel):
    amount: Decimal = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)

class ExtractedItem(BaseModel):
    raw_description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    total_amount: Decimal | None = None
    confidence: Decimal = Field(ge=0, le=1)
    sources: list[str] = []

class DocumentExtraction(BaseModel):
    merchant_raw: ConfidenceField[str] | None = None
    date_raw: ConfidenceField[str] | None = None
    total: ConfidenceField[Money] | None = None
    subtotal: ConfidenceField[Money] | None = None
    tax: ConfidenceField[Money] | None = None
    tip: ConfidenceField[Money] | None = None
    payment_raw: ConfidenceField[str] | None = None
    items: list[ExtractedItem] = []
    raw_text: str | None = None

class AllocationCandidate(BaseModel):
    category_id: UUID | None
    category_name: str
    amount: Decimal = Field(ge=0)
    confidence: Decimal = Field(ge=0, le=1)
    rationale_code: str | None = None

class TransactionCandidate(BaseModel):
    direction: Literal["inflow", "outflow"]
    transaction_kind: Literal[
        "purchase", "income", "refund",
        "reimbursement", "transfer", "adjustment"
    ]
    amount: Decimal = Field(ge=0)
    currency: str
    occurred_on: date
    merchant_display_name: str | None = None
    source_name: str | None = None
    payment_method_hint: str | None = None
    notes: str | None = None

class SemanticProposal(BaseModel):
    transaction: TransactionCandidate
    allocations: list[AllocationCandidate]
    items: list[dict] = []
    candidate_reimbursement_group_ids: list[UUID] = []
    overall_confidence: Decimal | None = None
    needs_review: bool
    review_reasons: list[str] = []
```

Backend validation must reject proposals whose allocation sum does not equal the transaction amount after normalization. If the semantic model leaves a remainder, backend may add an `Unclassified` allocation only if the product rule explicitly allows that in the current flow.

---

# 8. Provider interfaces

## 8.1 OCR/objective extraction

```python
from typing import Protocol

class OCRProvider(Protocol):
    async def extract(
        self,
        *,
        bundle_id: UUID,
        files: list["ProcessedEvidenceFile"],
    ) -> DocumentExtraction:
        ...
```

## 8.2 Semantic model

```python
class SemanticModelProvider(Protocol):
    async def interpret(
        self,
        *,
        extraction: DocumentExtraction,
        context: "InterpretationContext",
        raw_user_input: str | None = None,
    ) -> SemanticProposal:
        ...
```

## 8.3 Storage

```python
class EvidenceStorage(Protocol):
    async def put_private(...): ...
    async def delete(...): ...
    async def create_download_url(...): ...
```

## 8.4 Auth verifier

```python
class IdentityVerifier(Protocol):
    async def verify(self, bearer_token: str) -> "ExternalIdentity":
        ...
```

Business services must depend on interfaces, not vendor SDKs directly.

---

# 9. Context retrieval contract

The semantic model receives a bounded `InterpretationContext`.

```text
InterpretationContext
- ledger category list
- explicit category preferences
- merchant identity/aliases
- merchant category stats
- exact merchant+descriptor mappings
- similar descriptor mappings
- known payment methods
- recent candidate transactions when relevant
- open reimbursement groups when relevant
```

Do not include unrelated complete transaction history.

The context service must be deterministic and testable.

---

# 10. API conventions

Prefix:
```text
/api/v1
```

Use JSON except multipart uploads.

All tenant endpoints require authentication.

Errors:
```json
{
  "error": {
    "code": "allocation_total_mismatch",
    "message": "Allocations must equal the transaction amount.",
    "details": {}
  }
}
```

Do not return stack traces.

---

# 11. Authentication APIs

## GET /api/v1/me

Returns local user + accessible ledgers.

```json
{
  "user": {
    "id": "uuid",
    "email": "user@example.com",
    "display_name": "Han"
  },
  "ledgers": [
    {
      "id": "uuid",
      "name": "Personal",
      "role": "owner",
      "base_currency": "USD",
      "timezone": "America/Denver"
    }
  ]
}
```

On first authenticated access:
- create local user if missing;
- create default Personal ledger if user has no membership;
- seed categories;
- create owner membership.

Provisioning must be idempotent.

---

# 12. Ledger APIs

```text
GET    /api/v1/ledgers
GET    /api/v1/ledgers/{ledger_id}
PATCH  /api/v1/ledgers/{ledger_id}
```

Membership/invitation endpoints are future unless sharing is intentionally enabled.

Every route checks membership.

---

# 13. Category APIs

```text
GET    /api/v1/ledgers/{ledger_id}/categories
POST   /api/v1/ledgers/{ledger_id}/categories
PATCH  /api/v1/ledgers/{ledger_id}/categories/{category_id}
DELETE /api/v1/ledgers/{ledger_id}/categories/{category_id}
```

Delete should deactivate if referenced historically.

---

# 14. Payment method APIs

```text
GET    /api/v1/ledgers/{ledger_id}/payment-methods
POST   /api/v1/ledgers/{ledger_id}/payment-methods
PATCH  /api/v1/ledgers/{ledger_id}/payment-methods/{id}
DELETE /api/v1/ledgers/{ledger_id}/payment-methods/{id}
```

Delete should normally deactivate.

---

# 15. Transaction APIs

```text
GET    /api/v1/ledgers/{ledger_id}/transactions
POST   /api/v1/ledgers/{ledger_id}/transactions
GET    /api/v1/ledgers/{ledger_id}/transactions/{id}
PATCH  /api/v1/ledgers/{ledger_id}/transactions/{id}
POST   /api/v1/ledgers/{ledger_id}/transactions/{id}/void
```

Query filters should include:

```text
date_from
date_to
direction
kind
category_id
merchant
payment_method_id
has_evidence
reimbursement_group_id
min_amount
max_amount
search
cursor/page
```

Transaction create request includes allocations.

PEI-024 staging: the implemented list subset is date_from/date_to/direction/kind/
category_id/payment_method_id plus status (all/confirmed/voided), limit (1–100,
default 50) and cursor. Ordering is occurred_on DESC, id DESC; cursors bind the
effective ledger/filters and are not authorization or cross-page snapshots.
PEI-083 extends that endpoint with repeatable merchant_id/category_id/payment_method_id
(up to 20 each), literal case-insensitive merchant_q (1–255 characters), inclusive
amount_min/amount_max decimal strings, has_evidence, reimbursement
(any/none/group:UUID/status:group_status) and refund_linked. Filters combine with AND;
each ID set matches any member. Child matches never duplicate transactions. Every
effective filter binds the cursor scope; legacy scalar/default scopes remain valid.
The History merchant typeahead reuses the ledger-scoped GET merchants (PEI-065).
Notes/item text search remains outside PEI-083's approved scope. See its design note
and ADR-0009 for the unchanged atomic aggregate/audit boundary.

Example:

```json
{
  "direction": "outflow",
  "transaction_kind": "purchase",
  "amount": "100.00",
  "currency": "USD",
  "occurred_on": "2026-09-27",
  "merchant_display_name": "Target",
  "payment_method_id": null,
  "notes": null,
  "allocations": [
    {"category_id": "uuid-home", "amount": "60.00"},
    {"category_id": "uuid-grocery", "amount": "40.00"}
  ]
}
```

The API transaction boundary must validate allocations atomically.

---

# 16. Evidence APIs

## POST /api/v1/ledgers/{ledger_id}/evidence/bundles

Create bundle.

```json
{
  "source_type": "receipt_photo",
  "title": null
}
```

Response:
```json
{
  "id": "uuid",
  "status": "uploaded"
}
```

## POST /api/v1/ledgers/{ledger_id}/evidence/bundles/{bundle_id}/files

Multipart file upload.

V1 limits, configurable:
- maximum 20 files per bundle;
- maximum 20 MiB per image/PDF upload;
- supported images: JPEG, PNG, WEBP, HEIC when decoder available;
- PDF accepted;
- reject executable/archive formats.

Validate MIME by content where practical, not filename alone.

## POST /api/v1/.../evidence/bundles/{bundle_id}/process

Queues processing. Must be idempotent.

## GET /api/v1/.../evidence/bundles/{bundle_id}

Returns status and metadata.

## GET /api/v1/.../evidence/files/{file_id}/download

Returns an authorized short-lived signed URL or streams the file.

## POST /api/v1/.../evidence/bundles/{bundle_id}/split

V1 optional UI; backend contract should be compatible.

## POST /api/v1/.../evidence/bundles/merge

V1 optional UI; backend contract should be compatible.

---

# 17. Processing states and jobs

RQ jobs:

```text
preprocess_evidence
extract_document
retrieve_context
interpret_document
validate_proposal
generate_thumbnails
update_personalization
```

A single orchestration job may call stages sequentially in early V1, but stage functions must remain independently testable.

Idempotency:
- reprocessing a bundle must not create duplicate confirmed transactions;
- processing may create a new proposal and supersede the previous pending proposal;
- accepting a proposal is an idempotent action keyed by proposal ID.

---

# 18. Proposal APIs

```text
GET    /api/v1/ledgers/{ledger_id}/proposals/{proposal_id}
PATCH  /api/v1/ledgers/{ledger_id}/proposals/{proposal_id}
POST   /api/v1/ledgers/{ledger_id}/proposals/{proposal_id}/accept
POST   /api/v1/ledgers/{ledger_id}/proposals/{proposal_id}/reject
```

Accept:
- validates candidate;
- creates transaction + allocations + optional items;
- links evidence;
- records corrections if user changed proposal;
- marks proposal accepted;
- updates bundle status saved;
- commits atomically.

---

# 19. Natural-language entry API

```text
POST /api/v1/ledgers/{ledger_id}/proposals/from-text
```

Request:
```json
{
  "text": "paid 18 cash for lunch at Panera yesterday"
}
```

Returns/creates a proposal, not a confirmed transaction.

The semantic provider receives:
- raw text,
- current date/time/timezone,
- categories,
- known payment methods,
- merchant memory where relevant.

---

# 20. Reimbursement APIs

```text
GET    /api/v1/ledgers/{ledger_id}/reimbursements
POST   /api/v1/ledgers/{ledger_id}/reimbursements
GET    /api/v1/ledgers/{ledger_id}/reimbursements/{id}
PATCH  /api/v1/ledgers/{ledger_id}/reimbursements/{id}

POST   /api/v1/ledgers/{ledger_id}/reimbursements/{id}/expenses
DELETE /api/v1/ledgers/{ledger_id}/reimbursements/{id}/expenses/{transaction_id}

POST   /api/v1/ledgers/{ledger_id}/reimbursements/{id}/payments
DELETE /api/v1/ledgers/{ledger_id}/reimbursements/{id}/payments/{transaction_id}
```

The service recomputes `reimbursed_amount` from applied payments.

Do not trust a client-computed reimbursement balance.

A reimbursement expense can specify an amount lower than the transaction amount.

---

# 21. Refund matching

V1 supports manual linking and optional proposal suggestions.

A refund relation may be partial.

Do not auto-link solely on equal amount.

---

# 22. Reporting APIs

```text
GET /api/v1/ledgers/{ledger_id}/reports/monthly?month=2026-09
GET /api/v1/ledgers/{ledger_id}/reports/categories?date_from=&date_to=
GET /api/v1/ledgers/{ledger_id}/reports/cash-flow?date_from=&date_to=
GET /api/v1/ledgers/{ledger_id}/reports/personal-spending?date_from=&date_to=
```

Monthly response should include:
- gross outflows,
- gross inflows,
- cash-flow net,
- adjusted personal spending,
- linked reimbursement/refund adjustments,
- unclassified amount,
- category totals,
- target/difference when configured.

Define formulas in backend tests.

---

# 23. Cash flow vs adjusted personal spending

Cash flow:
```text
sum(inflows by occurred_on) - sum(outflows by occurred_on)
```

Adjusted personal spending:
- starts from qualifying outflow allocations;
- subtracts linked refunds/reimbursement amounts according to their associated original expense, not reimbursement payment date;
- excludes transfers;
- does not erase the original transaction.

Reports must clearly name which view is shown.

---

# 24. Frontend routes

## Shared/auth

```text
/login
/auth/callback
```

## Mobile-oriented

```text
/
/add
/add/review/[proposalId]
/transaction/[id]
/evidence/[bundleId]
/search
/reimbursements
/reimbursements/[id]
/settings
```

## Desktop navigation

```text
/dashboard
/transactions
/transactions/[id]
/inbox
/reimbursements
/reimbursements/[id]
/reports
/categories
/learned-rules
/settings
```

Next.js may use responsive components while sharing route implementations where sensible.

---

# 25. Frontend components

Core components:

```text
AuthGuard
LedgerProvider
MobileBottomNav
DesktopSidebar

AddTransactionButton
CaptureSourceSheet
EvidenceUploader
MultiImagePreview
ProcessingStatus
ProposalCard
ProposalEditor
AllocationEditor
PaymentMethodPicker
CategoryPicker

TransactionList
TransactionTable
TransactionDetail
EvidenceGallery
EvidenceViewer
ItemList

MonthlySummaryCard
CategoryBreakdown
CashFlowSummary
AdjustedSpendingSummary

ReimbursementGroupCard
ReimbursementGroupEditor
ReimbursementExpensePicker
ReimbursementPaymentPicker

LearnedRuleList
MerchantProfileSummary
```

---

# 26. Frontend state flow for capture

```text
idle
→ selecting
→ uploading
→ queued
→ processing
→ proposal_ready
→ editing (optional)
→ saving
→ saved
```

Failures:
```text
upload_failed
processing_failed
```

Failure UI must allow:
- retry,
- manual transaction entry,
- keep evidence without extraction when possible.

---

# 27. Object storage contract

Bucket(s) are private.

Suggested keys:

```text
ledgers/{ledger_id}/evidence/{bundle_id}/archival/{file_id}.webp
ledgers/{ledger_id}/evidence/{bundle_id}/processing/{file_id}.png
ledgers/{ledger_id}/evidence/{bundle_id}/thumb/{file_id}.webp
```

Never expose raw object keys as authorization.

Backend must verify ledger access before generating a signed URL.

Signed URL TTL target: 5 minutes; configurable.

---

# 28. Image processing

For raster evidence:

1. decode;
2. apply orientation;
3. detect/crop document when high confidence;
4. preserve sufficient resolution for later verification;
5. create archival derivative;
6. create OCR/model derivative;
7. create thumbnail;
8. hash derivative/original as configured;
9. verify derivatives can be decoded;
10. strip unnecessary EXIF;
11. delete large temporary original only after successful derivative persistence.

Do not force grayscale for all evidence.

Suggested archival target:
- long edge ~1600–2200 px for typical receipts,
- quality chosen to preserve readable text,
- WEBP/AVIF where platform support and libraries are reliable.

Do not over-compress unreadable evidence to save insignificant storage.

---

# 29. Multi-image evidence

V1 requirements:
- file order is preserved;
- user can reorder before processing;
- extraction can see all pages;
- duplicated overlapping lines must not double-count;
- each extracted item retains source provenance where practical;
- the original optimized individual images remain viewable.

Stitching is optional and should not become the canonical stored representation.

---

# 30. Personalization update rules

User corrections create `correction_events`.

Personalization update job may:
- increment merchant/category statistics;
- create/update exact merchant-item mapping;
- update explicit concept preference only with sufficient repeated/explicit evidence.

Do not infer a durable explicit rule from one ambiguous model-generated label.

Recommended trust hierarchy:
1. explicit user rule;
2. repeated user-confirmed mapping;
3. exact product identity;
4. personal historical pattern;
5. current receipt context;
6. generic model inference.

---

# 31. Semantic reasoning policy

The large semantic model should:
- preserve uncertainty;
- return structured output;
- use user preferences as context;
- avoid hallucinating unseen receipt items;
- distinguish observation from inference;
- avoid forcing every item into a category;
- leave `Unclassified` when evidence is insufficient;
- suggest reimbursement only when relevant;
- never create debt/owe tracking.

The backend, not the model, decides whether a suggestion is auto-accepted/displayed/escalated.

V1 should require user Save for proposals. Auto-save can be evaluated later.

---

# 32. Auth flow

1. User signs in through hosted identity provider.
2. Frontend receives provider session.
3. API calls include bearer access token.
4. FastAPI auth dependency verifies JWT via cached JWKS.
5. Backend maps `sub` to local user.
6. Backend resolves ledger membership.
7. Requested `ledger_id` must be in authorized memberships.
8. Service executes ledger-scoped query.

No endpoint should trust `user_id` passed from the browser.

---

# 33. Authorization service

Create explicit domain authorization helpers.

Example:

```python
class LedgerAccess(BaseModel):
    user_id: UUID
    ledger_id: UUID
    role: Literal["owner", "editor", "viewer"]

async def require_ledger_access(
    ledger_id: UUID,
    minimum_role: RoleRequirement,
    identity: ExternalIdentity,
    session: AsyncSession,
) -> LedgerAccess:
    ...
```

All tenant API handlers obtain `LedgerAccess` before service calls.

Service methods accept `ledger_id` explicitly.

---

# 34. Cross-tenant tests

For every tenant-owned resource class:

```text
User A / Ledger A creates resource.
User B / Ledger B attempts:
- list leakage
- GET by known UUID
- PATCH
- DELETE/void
- download evidence
- attach relation
```

All must fail without revealing private content.

Include tests for malicious path IDs and foreign keys.

---

# 35. Duplicate protection

V1 warns rather than silently merges.

Signals:
- same ledger,
- same date,
- same amount,
- normalized merchant,
- same receipt/order number,
- same card last four,
- same file hash/perceptual hash.

Provide a duplicate candidate list to proposal UI when confidence is high enough.

---

# 36. Auditability

Persist:
- provider/model name,
- model version if known,
- extraction version,
- prompt version,
- proposal raw output,
- user correction events.

Do not make model output the only record of how a transaction was derived.

---

# 37. Logging

Use structured JSON logs in backend/worker.

Include:
- request/job ID,
- ledger ID when safe,
- resource IDs,
- processing stage,
- duration,
- model provider/model,
- token/image/cost telemetry when available.

Never log:
- bearer tokens,
- full receipt OCR text by default,
- full pay-stub contents,
- secrets,
- full card/account numbers.

---

# 38. Model cost telemetry

Persist or aggregate:

```text
provider
model
pipeline_stage
input_tokens
output_tokens
image_count
latency_ms
estimated_cost
success
```

Do not optimize models based on guesses. Use real usage.

---

# 39. V1 search

Implement structured search first:
- merchant/source text,
- notes,
- date range,
- amount range,
- category,
- payment method,
- evidence status,
- reimbursement.

PostgreSQL full-text/trigram can be added if needed.

Semantic embeddings are future unless structured search proves inadequate.

---

# 40. Export

V1 target:
- CSV transactions with category allocations represented clearly;
- JSON backup of structured data.

Evidence archive export may follow.

Never make export dependent on model availability.

---

# 41. Health endpoints

```text
GET /health/live
GET /health/ready
```

Readiness verifies:
- DB connectivity,
- Redis connectivity where required,
- object storage connectivity if configured.

Do not make external AI provider health a hard readiness dependency for manual entry.

---

# 42. Configuration

All runtime configuration through environment variables.

Required categories:
- environment/base URL
- database
- Redis
- object storage
- auth issuer/audience/JWKS
- semantic model provider
- OCR provider
- encryption/secret references
- logging
- feature flags

See `.env.example`.

---

# 43. Feature flags

Recommended:

```text
FEATURE_AI_PROCESSING=true
FEATURE_REIMBURSEMENTS=true
FEATURE_PERSONALIZATION=true
FEATURE_NATURAL_LANGUAGE_ENTRY=true
FEATURE_BANK_RECONCILIATION=false
FEATURE_SHARED_LEDGERS=false
```

This allows a safe manual-mode deployment even if AI configuration is absent.

---

# 44. Performance targets for personal V1

These are product targets, not hard SLAs.

- Manual transaction API: perceived immediate response.
- Upload acknowledgment: <2s under normal home/cloud networking after transfer completes.
- Receipt processing: asynchronous; UI polls/status updates.
- Monthly report over normal personal dataset: <1s server target.
- Transaction list: paginated/cursor-based.
- Evidence thumbnails: lazy-loaded.

Correctness is more important than shaving seconds from OCR.

---

# 45. Acceptance tests

V1 is not complete until:

### Auth/tenancy
- first login provisions default ledger;
- second user cannot access first user's ledger resources;
- evidence download is authorization checked;
- expired/invalid JWT rejected;
- viewer role cannot mutate if/when viewer membership is enabled.

### Transactions
- manual expense save;
- manual income save;
- multi-allocation transaction;
- unclassified remainder flow;
- cash payment method;
- Decimal precision preserved.

### Evidence
- single receipt image;
- three-image bundle;
- image viewing after save;
- failed OCR can still produce manual transaction;
- duplicate upload warning.

### AI
- objective extraction contract validated;
- semantic proposal contract validated;
- malformed model output does not persist;
- natural-language entry creates proposal;
- user correction is stored.

### Reimbursement
- group with multiple expenses;
- partial reimbursable expense;
- one reimbursement payment;
- multiple reimbursement payments;
- mismatched total remains visible;
- optional suggestion can be dismissed.

### Reporting
- monthly cash flow correct;
- adjusted spending updates when a later reimbursement is linked;
- transfers excluded from spending/income summary;
- unclassified amount reported.

### UX
- capture flow usable at phone viewport;
- transaction table/report usable at desktop viewport;
- proposal can be saved without item-level cleanup.
