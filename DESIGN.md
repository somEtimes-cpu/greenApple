# Personal Expense Intelligence
## Product & Technical Design Specification

**Status:** Initial comprehensive design  
**Primary audience:** Product owner / developer / Codex implementation agent  
**Canonical format:** Markdown  
**Product type:** Personal, receipt-first spending and income tracker  
**Primary principle:** Capture evidence first; let software construct the financial record.

---

## 1. Executive Summary

Personal Expense Intelligence is a mobile-first, desktop-capable web application for recording and understanding personal financial activity without becoming a full budgeting or banking product.

The core problem is not that existing finance apps cannot display transactions. The problem is that they often depend on card/account feeds, omit cash, do not preserve the evidence behind a purchase, and make users remember or manually reconstruct what happened.

This application instead treats **evidence**—receipts, screenshots, pay stubs, PDFs, handwritten notes, messages, and natural-language descriptions—as the starting point.

A user should be able to:

1. Photograph or upload almost any evidence of a financial event.
2. Have small specialized models extract objective facts.
3. Have a larger reasoning model interpret ambiguous or semantic meaning.
4. Review a compact proposed transaction when needed.
5. Save the transaction with its evidence preserved.
6. Search and analyze historical spending and income later.
7. Let the application learn personal categorization preferences over time.

The application intentionally does **not** aim to be a feature-heavy budgeting tool. Monthly spending targets may exist as reference values, but the application should not nag, score, or enforce a budget.

The application also intentionally avoids building a debt-tracking or “who owes whom” system. Reimbursements are modeled only to accurately represent the user's own financial history.

---

# 2. Product Philosophy

## 2.1 Core Product Statement

> A personal financial record system that turns receipts, screenshots, documents, and short notes into searchable, evidence-backed income and expense records.

## 2.2 Design Principles

### 2.2.1 Evidence first
The source material is preserved. A transaction is not just a number in a database; the user can later open it and see what caused that record to exist.

### 2.2.2 Minimum required user effort
The user should normally provide the evidence and confirm the result, not fill out a form.

### 2.2.3 Intelligence should remove work, not create cleanup
Item extraction, product recognition, and personalization are enrichment. They must not make transaction entry dependent on perfect OCR or perfect categorization.

### 2.2.4 Unknown is a valid state
The system must be allowed to say:
- unknown item,
- uncertain category,
- possible reimbursement,
- no reliable match.

It must not invent missing financial facts merely to produce a complete-looking record.

### 2.2.5 Strong models reason; small models observe
Small/specialized models should perform bounded extraction tasks. Higher-level semantic decisions should be handled by a stronger model.

### 2.2.6 Application code controls orchestration
No model should be the application orchestrator. Normal application logic decides:
- what data to retrieve,
- when to call a model,
- what confidence threshold applies,
- what validation must pass,
- whether a result can be saved automatically.

### 2.2.7 Personal history is first-class context
The system should learn how this user categorizes spending and what they typically buy at specific merchants.

### 2.2.8 Financial math must be deterministic
Models may interpret meaning, but totals, balances, allocation sums, reimbursement balances, and validation must be computed by normal code.

### 2.2.9 Mobile capture; desktop understanding
The phone experience optimizes capture. The desktop experience optimizes review, search, reporting, and correction.

---

# 3. Scope

## 3.1 V1 Goals

V1 should support:

- Expense tracking.
- Income tracking.
- Receipt/photo upload.
- Multi-image evidence bundles.
- Screenshots.
- PDFs.
- Natural-language entry.
- Cash transactions.
- Card/payment metadata.
- AI extraction of transaction facts.
- AI semantic interpretation.
- Category allocation across one or more categories.
- Optional item-level extraction.
- Personal categorization memory.
- Merchant-specific learned mappings.
- Reimbursement groups/claims.
- Refund relationships.
- Monthly overview.
- Historical transaction search/filtering.
- Evidence viewing.
- Desktop and mobile responsive UI.
- Export capability.

## 3.2 Explicit Non-Goals for V1

Do not make V1 depend on:

- Bank/card account linking.
- Automatic bank synchronization.
- Investment portfolio accounting.
- Debt collection / “people owe me money” tracking.
- Splitwise-style group expenses.
- Tax filing.
- Full double-entry bookkeeping.
- Hard budgeting or spending enforcement.
- Subscription cancellation.
- Credit-score features.
- Financial advice.
- Merchant loyalty integrations.
- Training custom neural networks.

These can be reconsidered later.

## 3.3 Future-Compatible but Not Required in V1

The architecture should leave room for:

- Bank/card transaction imports.
- Reconciliation against external transactions.
- Email ingestion.
- Automated receipt forwarding.
- Local-only/private inference.
- Shared household mode.
- Native mobile application.
- Commercial multi-user deployment.
- More advanced recurring transaction recognition.
- Additional document types.
- Merchant catalog integrations.

---

# 4. Primary User Experience

## 4.1 Mobile Home

The mobile home screen should be intentionally sparse.

Suggested layout:

```text
September 2026

Spent           $2,842
Income          $5,902
Net             +$3,060

[ + Add ]

Recent
--------------------------------
Costco              -$142.37
Grocery · Home · Health
Receipt

Panera                -$12.86
Food
Receipt

Paycheck            +$2,943.10
Income
Pay stub
```

The **Add** action is the dominant control.

## 4.2 Add Flow

```text
+ Add
├── Camera
├── Photos
├── File / PDF
├── Type
└── Speak (future or optional V1)
```

For image selection, multiple images must be supported in a single capture session.

## 4.3 Normal Happy Path

```text
Capture evidence
      ↓
Processing
      ↓
Proposed transaction card
      ↓
Save
```

Example proposal:

```text
Costco
Sep 27, 2026

$142.37   Expense

Grocery        $82.19
Home           $35.20
Health         $24.98

Visa •1234
Receipt · 3 images

[ Save ]
```

The user should not be forced into a detailed edit screen unless something needs correction.

## 4.4 Review Only When Needed

When confidence is insufficient:

```text
Target
$126.84

Grocery        $58.21
Home           $24.99
Personal       $18.42
Unclassified   $25.22

The receipt contains two items I could not identify.

[ Edit allocation ]   [ Save anyway ]
```

Unknowns must not block saving.

---

# 5. Conceptual Domain Model

The application separates **evidence**, **financial facts**, **classification**, and **optional item detail**.

```mermaid
flowchart TD
    EB[Evidence Bundle] --> EF[Evidence Files]
    EF --> DE[Document Extraction]
    DE --> TP[Transaction Proposal]
    TP --> T[Transaction]
    T --> A[Transaction Allocations]
    T --> TI[Transaction Items - Optional]
    T --> TR[Transaction Relations]
    T --> RG[Reimbursement Groups]
    PM[Payment Methods] --> T
    PP[Personalization Profile] --> TP
    MM[Merchant Memory] --> TP
```

---

# 6. Evidence Model

## 6.1 Why Evidence Is Separate from Transactions

Evidence answers:

> How do we know this happened?

A transaction answers:

> What happened financially?

They are not equivalent.

One transaction may have:
- a receipt photo,
- a card screenshot,
- an email confirmation.

One piece of evidence may also contain more than one relevant financial fact.

A multi-page receipt may require several images.

Therefore evidence must be independently modeled.

---

## 6.2 EvidenceBundle

An `EvidenceBundle` represents files that collectively describe one source document or one capture event.

Examples:

- Three screenshots of one long receipt.
- Front and back of a handwritten reimbursement form.
- Several images of one damaged receipt.
- One PDF.
- One screenshot.
- One pay stub.

Suggested fields:

```text
EvidenceBundle
- id
- user_id
- bundle_type
- source_type
- status
- title
- created_at
- capture_started_at
- processing_started_at
- processing_completed_at
- user_notes
- model_summary
- failure_reason
```

Possible `source_type` values:

```text
receipt_photo
receipt_screenshot
email_screenshot
payment_screenshot
pay_stub
pdf
handwritten_note
bank_screenshot
other
```

Possible `status` values:

```text
uploaded
preprocessing
extracting
interpreting
review_required
ready
saved
failed
```

---

## 6.3 EvidenceFile

Each actual image/PDF/page is an `EvidenceFile`.

Suggested fields:

```text
EvidenceFile
- id
- evidence_bundle_id
- file_order
- original_filename
- media_type
- source_width
- source_height
- archival_storage_key
- processing_storage_key
- thumbnail_storage_key
- sha256
- perceptual_hash
- byte_size_archival
- byte_size_processing
- created_at
```

### Important storage rule

The initial upload may be temporary.

After successful preprocessing:

1. Correct orientation.
2. Detect/crop document bounds where appropriate.
3. Remove unnecessary surrounding background.
4. Produce a compressed archival derivative.
5. Produce a model/OCR processing derivative.
6. Verify both are readable.
7. Delete the large original upload if configured to do so.

Do **not** automatically discard useful color information in every case.

For thermal receipts, grayscale may be ideal.

For:
- Venmo screenshots,
- email screenshots,
- highlighted statements,
- handwritten annotations,
- visually encoded payment status,

color may carry semantic information.

Therefore preprocessing should produce an optimized archival image, not blindly convert every upload to monochrome.

---

# 7. Multi-Image Receipt Processing

## 7.1 Core Behavior

If the user selects multiple images in one Add operation, default to treating them as one evidence bundle.

The system should attempt to determine:

- whether images belong to one document,
- their logical order,
- whether screenshots overlap,
- what text/items are duplicated,
- whether the same total/date/merchant appears across pages.

The user must be able to split an incorrectly grouped bundle.

---

## 7.2 Do Not Depend on Permanent Image Stitching

The application does not need to permanently create one giant stitched image.

Instead:

```text
Evidence Bundle
├── page_1.webp
├── page_2.webp
├── page_3.webp
└── reconstructed extraction
```

The reconstructed extraction records which page/region supports each field.

---

## 7.3 Overlap Deduplication

For scrolling screenshots:

```text
Screenshot 1 ends:
Bananas     3.99
Milk        4.29
Toothpaste  6.99

Screenshot 2 starts:
Toothpaste  6.99
Shampoo     9.99
...
```

The extraction pipeline should detect the overlapping `Toothpaste 6.99` region and avoid double-counting it.

Useful signals:

- OCR text similarity.
- Item ordering.
- Repeated line descriptions.
- Repeated price.
- Image feature overlap.
- Bounding-box geometry.
- Receipt subtotal/total consistency.

Every deduplicated item should retain source provenance.

Example:

```text
ExtractedItemSource
- evidence_file_id
- bounding_box
- raw_text
- extraction_confidence
```

---

# 8. Document Extraction Layer

## 8.1 Responsibility

Small/open-source/specialized models extract what the document literally contains.

They should not make broad semantic decisions.

Tasks include:

- OCR.
- Receipt boundary detection.
- Deskew.
- Rotation correction.
- Layout recognition.
- Merchant text extraction.
- Date/time extraction.
- Currency extraction.
- Total/subtotal/tax/tip extraction.
- Payment method text extraction.
- Card last-four extraction.
- Line-item extraction.
- Quantity extraction.
- Discounts.
- Refund lines.
- Barcode/UPC/GTIN recognition.
- Page overlap detection.

---

## 8.2 Structured Extraction Contract

Example:

```json
{
  "merchant_raw": {
    "value": "COSTCO WHSE #1029",
    "confidence": 0.99,
    "sources": ["file-1:box-23"]
  },
  "date_raw": {
    "value": "09/27/26",
    "confidence": 0.98,
    "sources": ["file-1:box-41"]
  },
  "total": {
    "value": 142.37,
    "currency": "USD",
    "confidence": 0.99,
    "sources": ["file-3:box-19"]
  },
  "payment_raw": {
    "value": "VISA XXXX1234",
    "confidence": 0.95,
    "sources": ["file-3:box-24"]
  },
  "items": [
    {
      "raw_description": "KS ORG EGGS",
      "quantity": 1,
      "amount": 7.49,
      "confidence": 0.91,
      "sources": ["file-1:box-72"]
    }
  ]
}
```

This is **raw extraction**, not yet the final transaction.

---

# 9. AI Architecture

## 9.1 Principle

> Small AI = eyes.  
> Large AI = brain.  
> Database = memory.  
> Application code = nervous system.

---

## 9.2 Layer 1: Deterministic Processing

Use ordinary code for:

- image resizing,
- image compression,
- file hashing,
- arithmetic,
- date normalization,
- allocation validation,
- duplicate detection rules,
- database lookups,
- confidence routing,
- exact descriptor matching,
- reimbursement balance calculations,
- monthly aggregation.

No LLM should be used to perform arithmetic that application code can perform exactly.

---

## 9.3 Layer 2: Small Specialized Models

Use small/open-source models for objective bounded tasks.

Examples:

- OCR.
- document layout.
- item-line parsing.
- image overlap.
- barcode recognition.

They should return extracted facts plus confidence.

---

## 9.4 Layer 3: Context Retrieval

Before semantic reasoning, retrieve a compact context package.

Potential context:

- user category preferences,
- merchant-specific category distribution,
- exact merchant item mappings,
- similar descriptor history,
- recent related transactions,
- open reimbursement groups,
- known payment methods,
- known merchant aliases,
- current monthly targets if relevant,
- prior corrections.

Do **not** provide the model with the user's full financial history unless necessary.

---

## 9.5 Layer 4: Large Semantic Model

The large model performs higher-level reasoning.

Responsibilities:

- normalize merchant identity,
- determine financial direction,
- determine transaction kind,
- interpret ambiguous receipt content,
- infer categories,
- decide whether category splitting is useful,
- interpret unknown abbreviated items using context,
- interpret handwritten or irregular evidence,
- understand natural-language input,
- recognize likely refund/reimbursement meaning,
- rank candidate reimbursement groups,
- reason across multiple screenshots,
- decide whether multiple source files describe one event,
- explain uncertainty.

The large model must return **structured output**, not free-form text only.

---

## 9.6 Model Escalation

Known deterministic cases should not invoke a large model unnecessarily.

Example:

```text
Planet Fitness
Exact recurring merchant match
14 prior confirmed entries
All categorized Subscription
Amount within known range
```

Application logic may directly reuse the known mapping.

However:

> Whenever semantic reasoning is required, prefer the strong model rather than delegating meaning to a weak classifier solely to save cost.

---

# 10. Confidence and Uncertainty

## 10.1 Per-Field Confidence

Confidence must be attached to individual fields where possible.

```json
{
  "merchant": {
    "value": "Costco",
    "confidence": 0.99,
    "reason": "merchant header + alias match"
  },
  "amount": {
    "value": 142.37,
    "confidence": 0.99,
    "reason": "receipt total"
  },
  "category": {
    "value": "Grocery",
    "confidence": 0.73,
    "reason": "merchant prior + receipt context"
  }
}
```

## 10.2 Confidence Is Not Solely Model Self-Reported

Application confidence should combine:

- extraction model confidence,
- exact database matches,
- historical consistency,
- arithmetic consistency,
- source count,
- semantic model confidence,
- validation rules.

## 10.3 Suggested Initial Routing

These thresholds are placeholders and must be calibrated using real data.

```text
>= 0.95    high confidence
0.80-0.95  normal accepted suggestion
0.60-0.80  visible suggestion / possible review
< 0.60     leave unknown, escalate, or ask user
```

The UI should not expose arbitrary percentages everywhere. Confidence is primarily a backend concept.

---

# 11. Transaction Model

## 11.1 Purpose

A `Transaction` represents a movement of money that the user wants recorded in financial history.

Evidence is the source.

The transaction is the financial fact.

---

## 11.2 Proposed Transaction Schema

```text
Transaction
- id
- ledger_id
- created_by_user_id
- direction
- transaction_kind
- amount
- currency
- occurred_on
- occurred_at
- merchant_id
- merchant_display_name
- source_name
- payment_method_id
- notes
- status
- created_at
- updated_at
```

PEI-022 clarifies direct ledger ownership and creator provenance, non-negative
money including zero, and an authoritative business date with optional precise
instant. See [ADR-0007](docs/adr/0007-pei-022-transaction-schema.md) for the approved
persistence constraints and staging of the eventual merchant/proposal references.
These are schema guarantees, not transaction operations or future API isolation.

### `direction`

```text
inflow
outflow
```

### `transaction_kind`

```text
purchase
income
refund
reimbursement
transfer
adjustment
```

Transfers should exist to prevent internal money movement from being incorrectly counted as income/spending, even if transfers receive little UI emphasis in V1.

### `status`

Suggested:

```text
confirmed
voided
```

Transaction proposals should preferably be stored separately rather than using a long-lived “draft transaction” status.

---

# 12. Transaction Proposal

AI output before user confirmation should be represented separately.

```text
TransactionProposal
- id
- evidence_bundle_id
- raw_model_output
- normalized_candidate_json
- overall_confidence
- requires_review
- created_at
- accepted_at
- rejected_at
```

On Save:

1. validate proposal,
2. write confirmed transaction,
3. write allocations/items/relations,
4. link evidence,
5. preserve proposal for audit/debugging,
6. record any user changes as correction events.

This makes model evaluation much easier.

---

# 13. Categories and Allocations

## 13.1 Categories Do Not Belong Directly on Transactions

A single purchase may span multiple categories.

Therefore:

```text
Transaction
    ├── Grocery $82.19
    ├── Home $35.20
    └── Health $24.98
```

Use `TransactionAllocation`.

---

## 13.2 TransactionAllocation

```text
TransactionAllocation
- id
- ledger_id
- transaction_id
- category_id
- amount
- source
- confidence
- user_confirmed
- created_at
- updated_at
```

Possible `source`:

```text
model
user
learned_rule
item_rollup
default_unclassified
```

The concrete V1 ledger-owned allocation boundary, positive-row/zero-empty-set
rule and caller-owned exact replacement contract are recorded in
[ADR-0008](docs/adr/0008-pei-023-transaction-allocation.md). This does not establish
future transaction HTTP behavior or backfill existing facts.

---

## 13.3 Allocation Invariant

For outflow/inflow transactions:

```text
sum(allocation.amount) == transaction.amount
```

Always.

If the system only understands $82 of a $100 transaction:

```text
Grocery        $52
Home           $30
Unclassified   $18
-------------------
Total         $100
```

The transaction total is authoritative.

Unknown classification must never cause money to disappear from reports.

---

# 14. Transaction Items

## 14.1 Optional by Design

`TransactionItem` exists for enrichment and better categorization.

It must never be mandatory for saving a transaction.

```text
TransactionItem
- id
- transaction_id
- raw_description
- normalized_description
- quantity
- unit_price
- total_amount
- category_id
- product_identifier
- confidence
- user_confirmed
```

---

## 14.2 Why Items and Allocations Are Separate

Items answer:

> What was purchased?

Allocations answer:

> How should the money count?

Example receipt:

```text
ITEM 837492       $18.99
ITEM 192837       $12.49
ITEM 284731        $8.99
```

The user may remember only:

> Those were skincare.

They should be able to assign:

```text
Health/Medical   $40.47
```

without identifying each product.

---

# 15. Adaptive Itemization

The system should decide whether item-level understanding adds value.

### Single-category merchant

```text
Panera
Sandwich
Soup
Drink
```

Store raw items if extracted, but one Food allocation is sufficient.

### Mixed-category merchant

```text
Costco
Eggs
Chicken
Lotion
Garbage bags
Shampoo
USB cable
```

Use item information to produce useful allocations.

### Rule

Item extraction may always occur when inexpensive, but **user-visible itemization and semantic item reasoning should be adaptive**.

---

# 16. Product/SKU Resolution

## 16.1 Layered Resolver

For each unclear item:

```text
1. Exact personal merchant+descriptor match
2. Exact recognized UPC/EAN/GTIN match
3. External product lookup
4. Merchant-specific catalog/source if available
5. Similar personal descriptor history
6. Receipt context
7. User merchant-category prior
8. Large-model semantic inference
9. Unknown
```

The order can be tuned, but exact personal history and authoritative product identifiers should be highly weighted.

---

## 16.2 Merchant Codes Are Not Always Public Identifiers

Receipt strings may be:

- UPC/GTIN,
- internal merchant SKU,
- POS shorthand,
- abbreviated product name,
- store-local identifier.

Do not assume every code is externally resolvable.

---

# 17. Merchant-Specific Personal Dictionary

## 17.1 Goal

When the user corrects or confirms a merchant item mapping, remember it.

Example:

```text
Merchant: Costco
Raw descriptor: "KS ORG EGGS"
Normalized item: "Organic eggs"
Preferred category: Grocery
```

Suggested table:

```text
MerchantItemMapping
- id
- user_id
- merchant_id
- normalized_descriptor_key
- raw_descriptor_example
- normalized_product_name
- preferred_category_id
- observation_count
- correction_count
- confidence
- first_seen_at
- last_seen_at
```

## 17.2 Personal Rules Override Generic Conventions

If the user consistently categorizes skincare as `Health/Medical`, that preference should override a generic system convention such as `Personal Care`.

---

# 18. Personalization Profile

The system should learn preferences without requiring the user to manually configure a profile.

## 18.1 Explicit Rules

High-trust learned or user-defined rules:

```text
Skincare → Health/Medical
Planet Fitness → Subscription
Verizon → Utilities
```

## 18.2 Behavioral Priors

Probabilistic history:

```text
Target
Home             62%
Health           21%
Grocery           5%
Clothing         12%
```

These influence inference but are not absolute rules.

---

## 18.3 Merchant Category Statistics

Suggested structure:

```text
MerchantCategoryStat
- user_id
- merchant_id
- category_id
- transaction_count
- allocated_amount
- weighted_score
- last_seen_at
```

Use recency weighting.

Recent history should matter more than very old behavior.

Example conceptual weighting:

```text
0-3 months     high
3-12 months    medium
>12 months     lower
```

Exact repeated merchant-item mappings can retain high confidence longer.

---

## 18.4 Correction History

Every meaningful user correction should be recorded.

```text
CorrectionEvent
- id
- user_id
- entity_type
- entity_id
- field_name
- previous_value
- corrected_value
- context_json
- created_at
```

This supports:

- learning,
- debugging,
- future model evaluation,
- undo,
- identifying systematic model errors.

---

## 18.5 Learned Rules UI

Eventually expose a lightweight management page:

```text
Learned from you

Skincare → Health/Medical
Planet Fitness → Subscription
Verizon → Utilities

Target
Usually: Home, Health
Rarely: Grocery

Amazon
Usually: Home, Electronics, Personal
Very rarely: Grocery
```

Allow removal/reset of incorrect learned rules.

---

# 19. Payment Methods

## 19.1 Purpose

Payment methods are optional metadata.

They are useful for:

- cash identification,
- historical filtering,
- future bank reconciliation,
- receipt-to-card matching,
- duplicate detection.

## 19.2 Suggested Model

```text
PaymentMethod
- id
- ledger_id
- type
- network
- nickname
- last_four
- institution
- active
```

Examples:

```text
Cash
Visa •1234
Mastercard •9912
Amex •3001
Bank Transfer
Other
```

Never store full card numbers.

V1 uses ledger membership ownership, not direct user ownership. See
[ADR-0006](docs/adr/0006-pei-021-ledger-payment-methods.md) for the approved
Cash/card boundary and optional singleton Cash policy.

---

# 20. Refunds

Refunds are financial events related to prior purchases.

```text
Purchase
-$200

Refund
+$200
```

Use a transaction relation:

```text
TransactionRelation
- id
- from_transaction_id
- to_transaction_id
- relation_type
- amount
- confidence
- user_confirmed
```

`relation_type` may include:

```text
refund_of
duplicate_of
reversal_of
related_to
```

Partial refunds must be supported.

---

# 21. Reimbursements

## 21.1 Conceptual Difference from Refunds

Refund:
> The seller returns money from a purchase.

Reimbursement:
> Another party ultimately bears some or all of a cost initially paid by the user.

These should remain distinct.

---

## 21.2 Reimbursement Group / Claim

A reimbursement group represents a set of expenses expected to be reimbursed together.

Example:

```text
CPE Trip — Chicago — Sep 12-15

Hotel                  $412.18
Uber                     38.22
Dinner                   27.84
Breakfast                12.40
Parking                  18.00
Uber                     31.19
                       --------
Submitted               $539.83
```

Suggested schema:

```text
ReimbursementGroup
- id
- user_id
- name
- description
- group_type
- start_date
- end_date
- status
- submitted_amount
- approved_amount
- reimbursed_amount
- created_at
- closed_at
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

---

## 21.3 Expense Membership

Use a join table:

```text
ReimbursementExpense
- reimbursement_group_id
- transaction_id
- reimbursable_amount
- claim_status
```

A transaction may be partially reimbursable.

---

## 21.4 Reimbursement Income Membership

```text
ReimbursementPayment
- reimbursement_group_id
- transaction_id
- applied_amount
```

This supports:

- many expenses,
- multiple reimbursement payments,
- partial payments,
- rejected amounts,
- mismatched totals.

---

## 21.5 Capture UX

When saving an expense:

```text
□ Reimbursable
```

If selected:

```text
Reimbursement

○ CPE Trip - Chicago
○ Customer Visit - Milwaukee
+ New reimbursement group
```

If only one active group is strongly relevant, surface it as a one-tap suggestion.

Do not require reimbursement metadata for ordinary expenses.

---

## 21.6 Forgotten Reimbursable Expenses

If reimbursement income arrives and no group exists, the application may optionally show:

```text
Possible reimbursement

This incoming payment may relate to recent expenses.

[ Review ] [ Dismiss ]
```

Review may propose candidate expenses.

This feature is **never mandatory**.

Dismissal must leave the income transaction untouched.

---

## 21.7 Multiple Trips / Claims

The matching unit is the reimbursement group, not an arbitrary collection of transactions.

The application should prefer:

1. exact claim amount,
2. payer/source,
3. date relationship,
4. claim submission metadata,
5. open/closed status,
6. semantic similarity,
7. user confirmation.

If no reliable match exists, leave the reimbursement unlinked.

---

# 22. Monthly Spending Semantics

This application should distinguish **cash flow** from **adjusted personal cost**.

## 22.1 Cash Flow View

What actually entered or left the user's money during the month.

Example:

```text
August
Outflows       $4,100
Inflows        $5,000
Net cash flow    $900
```

If a work trip expense occurred in August but reimbursement arrived in September, this view reflects that timing.

---

## 22.2 Adjusted Personal Spending View

What spending ultimately belongs economically to the user after linked refunds/reimbursements.

Example:

```text
August gross travel spend      $440.59
Reimbursed later               $440.59
Personal travel cost             $0.00
```

Historical reports may update retroactively when a reimbursement is linked.

Both views are useful and should not be conflated.

---

# 23. Monthly Targets

Targets are reference values, not hard budgets.

Example:

```text
Monthly spending target       $3,600
Actual personal spending      $3,438
Difference                     -$162
```

Category targets may be optional.

Avoid punitive language such as:

- failed budget,
- overspent badly,
- score.

Prefer neutral language:

- target,
- actual,
- difference,
- trend.

---

# 24. Income Handling

The application should support evidence such as:

- pay stubs,
- screenshots of payments,
- reimbursement notifications,
- refunds,
- interest,
- cash income,
- natural-language notes.

For pay stubs, the application may extract:

- employer,
- pay date,
- pay period,
- gross,
- net,
- taxes,
- deductions.

The default transaction should usually represent **net deposited income**.

Other fields may remain document metadata unless the user later wants payroll analysis.

---

# 25. Natural-Language Entry

Examples:

```text
paid 18 cash for lunch at Panera
```

Possible result:

```text
direction: outflow
kind: purchase
amount: 18
merchant: Panera
category: Food
payment_method: Cash
```

More complex:

```text
I paid for the hotel during the Chicago trip but work is paying me back
```

If a matching reimbursement group exists:

```text
purchase
Hotel
reimbursable = true
group = Chicago Trip
```

Natural-language entry should use the semantic model.

---

# 26. Search

Search is a primary feature, not an afterthought.

Users should be able to find:

- Costco purchases.
- Cash expenses.
- All transactions with receipts.
- Unclassified transactions.
- Reimbursed travel.
- Expenses over $100.
- Purchases from a specific month.
- Transactions paid with a certain card.
- Historical receipts.
- Items if item data exists.

V1 should provide structured search/filtering.

Semantic/natural-language search can be added using embeddings or a large model over retrieved records.

Example future query:

```text
What did I buy around August 12?
```

---

# 27. Desktop Experience

Desktop should optimize analysis.

Primary areas:

- Dashboard.
- Transactions.
- Evidence inbox.
- Reimbursements.
- Categories.
- Search.
- Learned rules.
- Settings.

## 27.1 Transaction Table

Suggested columns:

```text
Date
Merchant/Source
Amount
Direction
Category / allocations
Payment
Evidence
Reimbursement status
```

Support filtering and sorting.

---

# 28. Evidence Inbox

The Inbox is useful when the user uploads several pieces of evidence at once.

Example:

```text
8 items processed

6 ready
2 need review
```

The user can:

- save all high-confidence proposals,
- review uncertain items,
- dismiss irrelevant evidence,
- merge/split evidence bundles.

V1 may still require explicit Save per proposal if simpler.

---

# 29. Architecture Recommendation

## 29.1 Suggested Initial Stack

A pragmatic stack:

### Frontend
- Next.js
- React
- TypeScript
- Responsive PWA
- Tailwind or equivalent component styling

### Backend
- Python
- FastAPI
- Pydantic
- SQLAlchemy or SQLModel

### Database
- PostgreSQL

### Object storage
- S3-compatible storage
- MinIO locally
- S3/R2/etc. in hosted environments

### Image processing
- Pillow
- OpenCV where needed

### Background processing
Start simple:
- FastAPI background worker or lightweight job runner.

When necessary:
- Redis + RQ/Celery/Dramatiq.

Do not introduce a heavy queue until processing latency or reliability requires it.

### AI adapters
- `OCRProvider`
- `SemanticModelProvider`
- `EmbeddingProvider` (future)

Avoid coupling business logic directly to one vendor API.

---

# 30. Backend Service Boundaries

Suggested internal modules:

```text
app/
├── api/
├── auth/
├── transactions/
├── evidence/
├── extraction/
├── interpretation/
├── categories/
├── merchants/
├── personalization/
├── reimbursements/
├── payments/
├── reporting/
├── search/
├── storage/
└── ai/
```

AI providers:

```text
ai/
├── ocr/
│   ├── base.py
│   └── local_provider.py
├── semantic/
│   ├── base.py
│   └── api_provider.py
└── schemas/
```

---

# 31. Processing Pipeline

```mermaid
flowchart TD
    A[User Capture] --> B[Create Evidence Bundle]
    B --> C[Preprocess Files]
    C --> D[Small Model Extraction]
    D --> E[Normalize Objective Facts]
    E --> F[Retrieve Personal Context]
    F --> G[Large Semantic Model]
    G --> H[Deterministic Validation]
    H --> I{Valid?}
    I -->|Yes| J[Create Proposal]
    I -->|No| K[Escalate / Mark Review]
    J --> L[User Save]
    L --> M[Confirmed Transaction]
    M --> N[Update Personal Memory]
```

---

# 32. Validation Rules

Before presenting/saving a proposal:

- amount must be non-negative and direction indicates sign semantics,
- currency must be known or explicitly unknown,
- transaction date must be valid,
- allocations must sum to amount,
- duplicate items must not be counted twice,
- total should be compared against subtotal/tax/tip if available,
- payment last-four must be exactly four digits if stored,
- reimbursement applied amount must not exceed logical available amount unless user overrides,
- duplicate transaction warnings should be generated when appropriate.

Model output is never directly persisted without schema and business validation.

---

# 33. Model Context Package

The semantic model should receive compact structured context.

Example:

```json
{
  "document": {
    "merchant_raw": "TARGET T-1234",
    "date": "2026-09-27",
    "total": 126.84,
    "items": [...]
  },
  "user_preferences": {
    "skincare_category": "Health/Medical"
  },
  "merchant_profile": {
    "merchant": "Target",
    "category_distribution": {
      "Home": 0.62,
      "Health/Medical": 0.21,
      "Grocery": 0.05,
      "Clothing": 0.12
    }
  },
  "exact_item_memory": [...],
  "similar_item_memory": [...],
  "open_reimbursement_groups": [...]
}
```

The prompt must explicitly instruct:

- do not invent unseen items,
- preserve unknowns,
- distinguish evidence from inference,
- return confidence/reason metadata,
- ensure allocations cover the full amount,
- use user preferences over generic assumptions when reasonable.

---

# 34. Prompt/Model Output Contract

Suggested semantic output:

```json
{
  "transaction": {
    "direction": "outflow",
    "transaction_kind": "purchase",
    "amount": 126.84,
    "currency": "USD",
    "occurred_at": "2026-09-27",
    "merchant_display_name": "Target",
    "payment_method_hint": "Visa •1234"
  },
  "allocations": [
    {
      "category": "Grocery",
      "amount": 58.21,
      "confidence": 0.95
    },
    {
      "category": "Home",
      "amount": 43.41,
      "confidence": 0.82
    },
    {
      "category": "Unclassified",
      "amount": 25.22,
      "confidence": 1.0
    }
  ],
  "items": [...],
  "reimbursement": {
    "is_likely_reimbursable": false,
    "candidate_group_ids": []
  },
  "needs_review": true,
  "review_reasons": [
    "Two line items could not be semantically identified."
  ]
}
```

The backend must validate and normalize this output.

---

# 35. Database Outline

Suggested core tables:

```text
users
categories
monthly_targets
merchants
merchant_aliases
payment_methods

evidence_bundles
evidence_files
document_extractions
transaction_proposals

transactions
transaction_evidence
transaction_allocations
transaction_items
transaction_relations

reimbursement_groups
reimbursement_expenses
reimbursement_payments

merchant_item_mappings
merchant_category_stats
user_category_preferences
correction_events

external_transactions   # future
external_accounts       # future
```

---

# 36. Merchant Model

```text
Merchant
- id
- canonical_name
- normalized_name
- website
- merchant_type
```

Aliases:

```text
MerchantAlias
- merchant_id
- alias
- source
```

Examples:

```text
"COSTCO WHSE #1029" → Costco
"AMZN Mktp US" → Amazon
"PANERA BREAD #..." → Panera
```

Personal merchant history is separate from global merchant identity.

---

# 37. Category Model

Categories should be editable.

Initial examples based on current usage:

```text
Food
Grocery
Gifts
Health/Medical
Home
Transportation
Personal
Investment
Utilities
Travel
Insurance
Subscription
Rent
Other
Unclassified
```

Income categories may include:

```text
Paycheck
Bonus
Interest
Reimbursement
Refund
Other Income
```

The schema should allow hierarchy later, but V1 does not require nested categories.

---

# 38. Privacy & Security

Financial evidence may contain highly sensitive data.

## 38.1 Data Minimization

Do not intentionally store:

- full credit card number,
- CVV,
- full bank account number,
- SSN,
- authentication secrets.

Store card last-four only when useful.

## 38.2 Sensitive Document Redaction

Before sending a pay stub or financial screenshot to an external model, consider detecting/redacting:

- SSN,
- routing numbers,
- full account numbers,
- home address where unnecessary,
- employee identifiers where unnecessary.

The original archival evidence can remain private storage while the external model sees a minimally sufficient derivative.

## 38.3 Encryption

Use:

- TLS in transit,
- encrypted object storage,
- encrypted database storage where hosting supports it,
- secret management via environment/secret manager.

## 38.4 EXIF

After applying required orientation, strip unnecessary EXIF metadata from stored derivatives unless explicitly useful.

## 38.5 Model Provider Abstraction

Keep the external model behind an adapter so a user can later choose:

- best-accuracy cloud model,
- privacy-focused provider,
- local model.

---

# 39. Deduplication

The app should warn about likely duplicates.

Signals:

- same amount,
- same merchant,
- same date/time,
- same card last-four,
- perceptually similar receipt,
- same receipt/order number,
- same external bank transaction in future.

Do not silently merge transactions without strong evidence.

---

# 40. Recurring Transactions

Not a V1 core requirement.

Architecture should allow detection later.

Possible future model:

```text
RecurringPattern
- merchant
- expected_interval
- expected_amount_range
- category
```

Use cases:

- subscriptions,
- phone bill,
- rent,
- internet,
- gym.

Recurring recognition should initially be informational, not auto-create transactions unless explicitly enabled.

---

# 41. Future Bank/Card Integration

Bank/card integration is a reconciliation layer, not the source of truth.

Future flow:

```text
Captured Transaction
        ↕
External Transaction
```

Potential matching evidence:

- amount,
- date,
- merchant,
- card last-four,
- transaction type,
- receipt order number,
- semantic similarity.

Useful future feature:

```text
3 card transactions may be missing evidence.
```

Bank integration must not be required to use the application.

---

# 42. Reporting

## 42.1 Mobile Summary

Keep concise:

```text
September

Spent          $2,842
Income         $5,902
Net            +$3,060

Target         $3,600
Difference       $758 under reference
```

## 42.2 Desktop Report

Possible components:

- gross outflows,
- personal adjusted spending,
- income,
- net cash flow,
- category totals,
- monthly trends,
- merchant totals,
- payment method breakdown,
- reimbursed vs personal travel,
- unclassified amount,
- evidence coverage.

Avoid dashboard overload.

---

# 43. Evidence Coverage Metric

A useful non-budgeting metric:

```text
92% of September spending has supporting evidence
```

This directly measures the application's primary goal: remembering what transactions were.

This should not be framed as a score or judgment.

---

# 44. Error Handling

Model or OCR failure must not prevent manual entry.

If extraction fails:

```text
I couldn't reliably read this receipt.

[ Enter amount manually ]
[ Retry ]
[ Keep image only ]
```

A user should always be able to create:

```text
$24.18
Costco
Grocery
```

and keep the receipt attached.

---

# 45. Auditability

For each transaction, retain enough internal provenance to answer:

- Which evidence created this?
- Which extraction produced the field?
- Was the category model-generated or user-selected?
- Was it later corrected?
- Which reimbursement group is linked?
- What model/version created the proposal?

Suggested metadata:

```text
model_provider
model_name
model_version
prompt_version
extraction_version
created_at
```

This is important for debugging and future migration.

---

# 46. API Sketch

## Evidence

```text
POST   /api/evidence/bundles
POST   /api/evidence/bundles/{id}/files
GET    /api/evidence/bundles/{id}
POST   /api/evidence/bundles/{id}/process
POST   /api/evidence/bundles/{id}/split
POST   /api/evidence/bundles/merge
```

## Proposals

```text
GET    /api/proposals/{id}
POST   /api/proposals/{id}/accept
POST   /api/proposals/{id}/reject
PATCH  /api/proposals/{id}
```

## Transactions

```text
GET    /api/transactions
POST   /api/transactions
GET    /api/transactions/{id}
PATCH  /api/transactions/{id}
DELETE /api/transactions/{id}
```

## Reimbursements

```text
GET    /api/reimbursements
POST   /api/reimbursements
GET    /api/reimbursements/{id}
PATCH  /api/reimbursements/{id}
POST   /api/reimbursements/{id}/expenses
POST   /api/reimbursements/{id}/payments
```

## Reporting

```text
GET /api/reports/monthly
GET /api/reports/categories
GET /api/reports/cash-flow
GET /api/reports/personal-spending
```

## Personalization

```text
GET    /api/personalization/rules
DELETE /api/personalization/rules/{id}
GET    /api/personalization/merchant/{merchant_id}
```

---

# 47. Processing Jobs

Suggested jobs:

```text
preprocess_evidence
extract_document
resolve_products
retrieve_context
interpret_document
validate_proposal
generate_thumbnail
update_personalization
```

Jobs must be idempotent where practical.

A retry should not create duplicate transactions.

---

# 48. Object Storage Layout

Example:

```text
users/{user_id}/evidence/{bundle_id}/
    archival/
        001.webp
        002.webp
    processing/
        001.png
        002.png
    thumbnails/
        001.webp
```

Never expose private object storage paths directly to the client without authenticated/signed access.

---

# 49. Suggested Development Phases

## Phase 0 — Repository/Foundation

Build:

- monorepo or coordinated frontend/backend repos,
- local Docker environment,
- PostgreSQL,
- object storage,
- migrations,
- auth,
- basic CI,
- lint/test tooling.

Deliverable:
application boots locally and persists data.

---

## Phase 1 — Manual Transaction Journal

Build:

- categories,
- transactions,
- allocations,
- payment methods,
- monthly summary,
- transaction list,
- manual/natural-language-independent forms.

Deliverable:
the application can replace the spreadsheet for manual entry.

Do this before AI.

---

## Phase 2 — Evidence Storage

Build:

- evidence bundle model,
- image/file upload,
- compression,
- thumbnailing,
- receipt viewer,
- attach evidence to transaction,
- multi-image bundles.

Deliverable:
transactions can preserve evidence reliably.

---

## Phase 3 — Objective Extraction

Build:

- preprocessing pipeline,
- OCR adapter,
- document extraction schema,
- merchant/date/amount extraction,
- line-item extraction,
- multi-image overlap handling.

Deliverable:
evidence becomes structured raw data.

---

## Phase 4 — Semantic Interpretation

Build:

- context retrieval,
- large-model provider interface,
- structured semantic output,
- transaction proposals,
- proposal review UI,
- validation.

Deliverable:
upload → proposed transaction → Save.

This is the first version that demonstrates the product's central value.

---

## Phase 5 — Personalization

Build:

- correction events,
- merchant-category stats,
- merchant item mappings,
- user category preferences,
- context injection.

Deliverable:
the system improves with repeated use.

---

## Phase 6 — Reimbursements and Refunds

Build:

- reimbursement groups,
- claim membership,
- reimbursement payments,
- refund relations,
- reimbursement UI,
- optional matching suggestions.

Deliverable:
work travel and similar expenses are correctly represented.

---

## Phase 7 — Reporting/Search Polish

Build:

- cash-flow vs adjusted-spending views,
- detailed desktop reporting,
- search,
- evidence filters,
- unclassified review,
- export.

---

## Phase 8 — Optional Reconciliation

Only after core product is stable:

- external transaction import,
- bank/card connectors,
- matching,
- missing-entry suggestions.

---

# 50. MVP Acceptance Criteria

A usable first major release should pass all of these:

1. A user can photograph one receipt on a phone.
2. The app stores an optimized readable copy.
3. The app extracts merchant/date/total.
4. The app proposes an expense transaction.
5. The user can correct it and Save.
6. A transaction can have one or multiple category allocations.
7. The user can save even if some items are unknown.
8. The user can upload a long receipt as multiple screenshots.
9. Overlapping lines are not double-counted.
10. The user can enter `paid 18 cash for lunch` and receive a proposal.
11. Income can be captured from text or evidence.
12. Evidence remains viewable from historical transactions.
13. A reimbursement group can contain many expenses.
14. A reimbursement group can receive one or more reimbursement payments.
15. Reimbursements and refunds are not treated as the same semantic type.
16. Monthly summary displays income, outflow, and net.
17. Historical reporting can show adjusted personal spending.
18. User corrections influence future categorization.
19. The application never requires item-level cleanup to save a transaction.
20. Unknown classification is preserved rather than fabricated.

---

# 51. Test Dataset Strategy

Before optimizing models, create a representative private evaluation set.

Include:

- clean thermal receipts,
- crumpled receipts,
- angled photos,
- poor lighting,
- grayscale receipts,
- multi-page receipts,
- overlapping screenshots,
- Amazon screenshots,
- payment app screenshots,
- handwritten notes,
- pay stubs,
- restaurant receipts,
- Costco/Target mixed-category receipts,
- receipts with cryptic item codes,
- refunds,
- partial refunds,
- reimbursement evidence,
- cash-only notes.

For every sample, maintain expected:

- merchant,
- date,
- total,
- item extraction where relevant,
- transaction kind,
- allocation,
- reimbursement relation if applicable.

Metrics:

```text
merchant accuracy
date accuracy
total accuracy
line-item precision/recall
allocation accuracy
unknown-rate
false-confidence rate
proposal correction rate
average user edits per transaction
processing cost per transaction
```

The most important product metric may be:

> How often can the user save a correct transaction with zero or one edits?

---

# 52. Cost Observability

Log model usage per pipeline run:

```text
provider
model
input tokens
output tokens
image count
latency
estimated cost
pipeline stage
success/failure
```

Create a private developer dashboard later.

Optimization decisions should be based on observed cost, not speculation.

---

# 53. Failure Philosophy

The system should degrade gracefully.

Ideal hierarchy:

```text
perfect extraction + automatic proposal
        ↓
partial extraction + suggestion
        ↓
manual amount/category with evidence preserved
        ↓
evidence-only storage
```

Never make a receipt unusable simply because AI failed.

---

# 54. UX Rules for AI

1. Do not show long model explanations during normal entry.
2. Do not ask the user to verify every field.
3. Ask only when uncertainty materially changes the record.
4. Allow Save with `Unclassified`.
5. Make corrections fast.
6. Preserve user corrections.
7. Never silently replace explicit user input with model guesses.
8. Never require reimbursement cleanup.
9. Never require item identification.
10. Never treat model confidence as proof.

---

# 55. Important Accounting Semantics

## 55.1 Amount Sign

Store amount as a positive decimal.

Use `direction` to determine inflow/outflow.

Avoid mixed negative/positive amount conventions internally.

## 55.2 Currency

Use decimal/numeric database types, never floating point.

Recommended:

```text
NUMERIC(19,4)
```

Store ISO currency code.

## 55.3 Time

Store normalized timestamp/date plus original extracted representation where useful.

For receipts without meaningful time, the date is sufficient at product level.

## 55.4 Deletion

Prefer soft-delete/void for financial records if audit history matters.

Evidence deletion should be explicit and privacy-aware.

---

# 56. Suggested Frontend Screens

## Mobile

```text
/home
/add
/add/review/{proposal_id}
/transaction/{id}
/evidence/{bundle_id}
/reimbursements
/reimbursement/{id}
/search
/settings
```

## Desktop

```text
/dashboard
/transactions
/transactions/{id}
/inbox
/reimbursements
/reimbursements/{id}
/reports
/categories
/learned-rules
/settings
```

Responsive routing can share components.

---

# 57. Transaction Detail View

Suggested structure:

```text
Costco
Sep 27, 2026
-$142.37

Grocery             $82.19
Home                $35.20
Health              $24.98

Paid with Visa •1234

Evidence
[ receipt image 1 ]
[ receipt image 2 ]
[ receipt image 3 ]

Items (optional/collapsible)
...

Reimbursement
Not reimbursable

Notes
...

History
Created from receipt
Category Home corrected from Personal
```

The evidence should be prominent.

---

# 58. Reimbursement Detail View

```text
CPE Trip — Chicago
Sep 12-15

Submitted           $539.83
Reimbursed          $527.83
Difference           $12.00

Expenses
Hotel               $412.18
Uber                  $38.22
Dinner                $27.84
Breakfast             $12.40
Parking               $18.00
Uber                  $31.19

Payments
Epic                 +$527.83

Status
Partially reimbursed
```

Allow the user to mark a difference as:

- not reimbursed,
- rejected,
- personal portion,
- unresolved.

---

# 59. Future External Transaction Reconciliation

When implemented, use a separate entity:

```text
ExternalTransaction
- id
- external_account_id
- provider
- provider_transaction_id
- posted_at
- amount
- direction
- merchant_raw
- merchant_normalized
- status
```

Relationship:

```text
TransactionExternalMatch
- transaction_id
- external_transaction_id
- confidence
- user_confirmed
```

Never collapse imported bank records directly into evidence-backed transactions without a clear matching layer.

---

# 60. Export

Support at minimum:

- CSV transactions,
- CSV allocations,
- JSON backup,
- evidence archive export later.

The user should not be trapped in the application.

A spreadsheet-compatible export should be easy to generate.

---

# 61. Backup and Restore

For a personal application this matters.

Minimum:

- PostgreSQL backup.
- Object storage backup.
- Versioned schema migrations.
- Restore documentation.

Future:
- full encrypted user export bundle.

---

# 62. Implementation Guardrails for Codex

Codex should treat these as product requirements, not suggestions.

## Must not simplify away:

- evidence/transaction separation,
- multi-file evidence bundles,
- category allocations,
- optional transaction items,
- reimbursement groups,
- correction history,
- personal merchant/item memory,
- raw extraction vs semantic interpretation,
- unknown/unclassified states,
- model-provider abstraction.

## Must not introduce without explicit product decision:

- bank linking as a core dependency,
- debt tracking,
- mandatory item classification,
- mandatory reimbursement matching,
- automatic transaction creation without review policy,
- hard budgeting,
- full accounting ledger complexity.

## Prefer:

- explicit typed schemas,
- migrations,
- testable service boundaries,
- deterministic validation,
- idempotent processing,
- provider abstractions,
- audit metadata,
- simple UI.

---

# 63. Suggested Repository Structure

```text
personal-expense-intelligence/
├── README.md
├── DESIGN.md
├── docker-compose.yml
├── .env.example
├── frontend/
│   ├── app/
│   ├── components/
│   ├── lib/
│   ├── types/
│   └── tests/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── services/
│   │   ├── evidence/
│   │   ├── extraction/
│   │   ├── interpretation/
│   │   ├── transactions/
│   │   ├── reimbursements/
│   │   ├── personalization/
│   │   ├── reporting/
│   │   └── storage/
│   ├── alembic/
│   └── tests/
├── docs/
│   ├── ai-contracts/
│   ├── api/
│   └── decisions/
└── evals/
    ├── fixtures/
    └── expected/
```

---

# 64. Architecture Decision Records

Create ADRs as implementation decisions become concrete.

Suggested first ADRs:

```text
ADR-001 Evidence is independent from transactions
ADR-002 Transactions use allocations instead of one category
ADR-003 Itemization is optional enrichment
ADR-004 Reimbursements use claim groups
ADR-005 Small models extract; large model interprets
ADR-006 Application code orchestrates models
ADR-007 Personal preferences are stored explicitly
ADR-008 Raw original upload is ephemeral after verified archival derivative
ADR-009 Bank integration is reconciliation, not foundation
ADR-010 Cash flow and adjusted personal spending are separate report concepts
```

---

# 65. Initial Codex Work Order

Codex should **not begin by integrating AI**.

Recommended order:

### Milestone A
Create the repository, database, backend API, frontend shell, Docker environment, migrations, and basic authentication.

### Milestone B
Implement:
- categories,
- payment methods,
- transactions,
- allocations,
- monthly summary,
- responsive transaction list/detail.

### Milestone C
Implement:
- evidence bundles,
- multi-file upload,
- object storage,
- image optimization,
- evidence viewer,
- transaction-evidence linking.

### Milestone D
Implement the processing interfaces without yet depending on one specific model:

```python
class OCRProvider(Protocol):
    async def extract(self, files: list[ProcessedFile]) -> DocumentExtraction:
        ...

class SemanticModelProvider(Protocol):
    async def interpret(
        self,
        extraction: DocumentExtraction,
        context: InterpretationContext,
    ) -> TransactionProposalData:
        ...
```

### Milestone E
Add real OCR and semantic provider implementations.

### Milestone F
Add personalization and reimbursements.

Each milestone should ship with tests before proceeding.

---

# 66. Definition of “Simple”

The application may have a sophisticated backend.

The user experience is still considered successful only if common entry looks approximately like:

```text
Take picture
    ↓
Looks correct
    ↓
Save
```

or:

```text
"paid 18 cash for lunch"
    ↓
Looks correct
    ↓
Save
```

Backend sophistication is justified only when it reduces user effort or improves historical accuracy.

---

# 67. Open Product Questions

These should not block the initial foundation.

1. Exact category taxonomy.
2. Whether the user wants category-level monthly targets or only total spending target.
3. Whether high-confidence proposals may eventually auto-save.
4. Whether voice entry belongs in V1.
5. Which OCR implementation performs best on the user's real receipts.
6. Which large semantic model/provider offers the desired quality/cost/privacy balance.
7. Whether external UPC/product lookup should ship in V1 or later.
8. Whether pay-stub details beyond net income should be retained.
9. Whether reimbursement groups can contain only expenses or arbitrary transaction relations.
10. Whether recurring transaction detection becomes a Phase 7 or later feature.

---

# 68. Final Product Rule Set

The design can be summarized with these rules:

1. **Every financial record is a transaction.**
2. **Every piece of source material is evidence, not the transaction itself.**
3. **Multiple evidence files may support one transaction.**
4. **One transaction may span multiple categories.**
5. **Itemization is optional enrichment.**
6. **The receipt total is more authoritative than imperfect item extraction.**
7. **Unknown is allowed.**
8. **User corrections are durable knowledge.**
9. **Personal behavior informs ambiguous categorization.**
10. **Exact personal memory outranks generic assumptions.**
11. **Small models extract facts.**
12. **Large models handle semantic reasoning.**
13. **Application code performs validation and orchestration.**
14. **Reimbursements belong to explicit reimbursement groups/claims when known.**
15. **Refunds and reimbursements are different concepts.**
16. **Reimbursement suggestions are optional.**
17. **Cash must be a first-class payment method.**
18. **Bank integration is future reconciliation, not the core product.**
19. **Mobile optimizes capture; desktop optimizes understanding.**
20. **The app must remain useful even when AI fails.**

---

# 69. North-Star Scenario

The product is successful when this is routine:

The user leaves Costco, photographs a long receipt in three overlapping screenshots, and uploads them together.

The application:

1. detects that the images belong to one receipt,
2. removes overlap,
3. extracts Costco, the date, total, tax, card last-four, and line items,
4. recognizes several previously seen Costco descriptors,
5. looks up relevant personal merchant history,
6. asks the semantic model to interpret remaining ambiguous items,
7. determines that the purchase spans Grocery, Home, and Health,
8. leaves two uncertain items unclassified instead of inventing them,
9. proposes category allocations totaling exactly the receipt total,
10. stores optimized receipt images,
11. shows one compact confirmation card,
12. requires at most one correction,
13. remembers that correction for next time.

Months later, the user can find the transaction, see the receipt, understand what was purchased, filter by category or card, and view both gross cash flow and personal adjusted spending.

That is the product.
