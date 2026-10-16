# PEI-027 — Monthly Basic Cash-Flow Report Design

Date: 2026-10-16. Status: **Written spec and implementation plan human-approved; execution bootstrapped.**

## 1. Intent, authority and scope

Show the selected month's inflows, outflows, net and allocation-based category
totals, separately for every currency. This written design is not implementation
or implementation-plan approval. Source base:
`f335257ad7d8ea2bf2765a94b1035fe5b05e1de7` (validated PEI-026 plus engineering
standards); unaccepted Decision-1 proposal documents are outside this branch.

Authority: [AGENTS](../../../AGENTS.md), [start here](../../../CODEX_START_HERE.md),
[DESIGN](../../../DESIGN.md) §§11–13, 20–23, 42, 55;
[V1 specification](../../../V1_ENGINEERING_SPEC.md) §§4.2, 6.13–6.15, 22–23, 44–45;
[SECURITY](../../../SECURITY.md) §§4–5, 19–20; [PEI-027](../../../IMPLEMENTATION_PLAN.md#pei-027-monthly-basic-report)
and [ADR-0007](../../adr/0007-pei-022-transaction-schema.md). Existing role, privacy,
Decimal and allocation rules remain authoritative.

V1 §22 describes the eventual monthly response, including targets and linked
adjustments. PEI-027 supplies its basic cash-flow subset; PEI-028 targets and later
adjusted-spending/linkage work remain deferred, not fabricated as zero fields.
No new ADR is proposed: this stages existing requirements without changing them.
No FX, AI/Decision-1, schema/migration, infrastructure, dependencies, trends,
merchant/payment breakdown, export or unrelated workspace refactor is included.

## 2. Financial and calendar contract

A contributing transaction belongs to the authorized ledger, has status
`confirmed`, kind other than `transfer`, and stored `occurred_on` within the
selected calendar month. `occurred_at`, created/updated timestamps and subsequent
ledger timezone changes never move a stored business date between months.

Within each currency independently:

- `inflows` = sum of contributing parent magnitudes with direction `inflow`.
- `outflows` = sum of contributing parent magnitudes with direction `outflow`.
- `net` = inflows minus outflows; it may be negative.
- A category's inflows/outflows sum its actual contributing allocation magnitudes
  by parent direction; its net uses the same subtraction. Category sums reconcile
  exactly with currency inflows/outflows. A split never repeats the parent amount.

Purchases contribute outflows; income, refunds and reimbursements contribute
inflows in their actual received month. Adjustments contribute according to their
stored direction. Exclude both transfer directions and all voided facts, including
their allocations. This is **gross cash flow**, not earned income or adjusted
personal spending; no later refund/reimbursement retroactively reduces an expense.

Keep all four fractional places; never apply currency-specific rounding or FX.
Currency is the stored three-uppercase-letter code, including representable legacy
codes accepted by existing read boundaries. No implicit base-currency fallback.
Inactive categories retain their money and current labels. Unclassified uses the
actual ledger category UUID and protected fallback identity, never a sentinel or
inferred remainder. A valid zero transaction has no allocations and still counts.

`month` is exactly ASCII `YYYY-MM`, years 0001–9999 and months 01–12. Reject year
0000, whitespace, suffixes and invalid forms. Use first/last business dates with
inclusive comparisons; compute the last day without constructing year 10000.
Leap February, December 9999 and January 0001 are supported. The API requires the
month; the UI initializes it once per new ledger scope from that ledger's IANA
timezone and current instant. Invalid timezone metadata fails visibly without a
browser-local/UTC fallback. No midnight-generated transaction instants are needed.

## 3. Strict API and typed records

`GET /api/v1/ledgers/{ledger_id}/reports/monthly?month=2026-09`

Authorize first using `require_ledger_role("viewer")`; owner/editor/viewer may read.
The service also requires a `LedgerAccess` and checks viewer minimum role. Resolve
membership per request, not from a client role or cached `/me` membership. Parse
only after authorization. Require exactly one `month`; reject duplicate, unknown
or missing query keys and query strings over the existing 4096-byte resource bound.
No request body, currency filter, transaction pagination or additional endpoint.

Proposed strict records (all fields required; unknown fields rejected):

```text
MonthlyReport
  month: MonthString
  transaction_count: CountString
  currencies: CurrencyReport[]

CurrencyReport
  currency: string matching [A-Z]{3}
  transaction_count: CountString
  inflows: AggregateMagnitude
  outflows: AggregateMagnitude
  net: AggregateSignedMoney
  categories: CategoryReport[]

CategoryReport
  category_id: canonical UUID string
  name: current category name
  direction_scope: inflow | outflow | both
  is_active: boolean
  is_unclassified: boolean
  inflows: AggregateMagnitude
  outflows: AggregateMagnitude
  net: AggregateSignedMoney
```

`CountString` is the canonical unsigned decimal spelling of a PostgreSQL BIGINT
count (0 through 9223372036854775807). Strings avoid JS integer precision loss.
Counts include contributing zero transactions, once per parent; they are not
allocation counts. Overall count equals the sum of currency counts, never a cross-currency
money total. Categories have no count field to invite summing overlapping splits.

Money strings have exactly four fractional digits, no exponent, grouping, leading
plus or redundant leading zeros. Magnitudes are non-negative; signed net permits
one leading minus only for nonzero values. Zero is `0.0000`, never `-0.0000`.
Permit up to 34 integer digits: BIGINT's maximum count multiplied by the existing
15-integer-digit per-transaction bound fits that range. This is a derived wire
bound, not a new transaction limit or capacity claim. Dedicated report types and
formatting must not reuse the per-transaction maximum/19-digit Decimal context.

Currencies sort by code ascending; category rows sort by canonical UUID ascending.
Return only currencies with contributing parents and categories with contributing
allocations, not every category or ledger base currency. Empty month is exactly
`{"month":"2026-09","transaction_count":"0","currencies":[]}`. A month containing
only a zero transaction has its currency bucket with zero totals/count `"1"` and
an empty category list. `is_unclassified` derives from the scoped protected system
fallback, not merely a matching ordinary label. An incompatible protected fallback
referenced by a contributing allocation is a state conflict. Names/active flags are current
metadata in the same report snapshot, not historical label snapshots.

Success and failures use `Cache-Control: no-store`. Fixed house error envelopes:
400/401 authentication failures; existing fixed 403 permission-denial envelope;
private identical 404 for absent/nonmember ledger;
422 `validation_error` / `Invalid monthly report request.`; 409
`report_state_conflict` / `Stored transaction state requires correction.`; 503
`report_unavailable` / `Monthly report unavailable.` with `Retry-After: 1`; unexpected
defects remain fixed 500 `internal_error`. Details are empty objects, never inputs,
SQL, amounts, category IDs or exception bodies. Cancellation remains control flow.

## 4. Consistent, scoped aggregation and failure

Use a cohesive report service/contracts/HTTP boundary, matching current flat
backend modules; register only this router/error handler. Keep financial rules
testable separately from HTTP coordination. Do not import transaction-resource
private helpers or introduce generic repository/adapter layers.

Use one fresh clean PostgreSQL/psycopg transaction, REPEATABLE READ / READ ONLY,
UTC, existing 5s lock and 10s statement timeouts. Keep parent totals, allocation
validation and category aggregates within that coherent snapshot; publish detached
validated results only after successful transaction completion. Every source and
join is constrained to the authorized ledger, including allocation/category joins.
Use the existing ledger/business-date index and a constant number of aggregate
queries; materialize only currency/category groups, never all monthly/history rows.
Sum NUMERIC in PostgreSQL; subtraction/formatting use exact Decimal arithmetic with
sufficient isolated precision for the derived aggregate bound. No float path.

Validate each contributing parent's allocation set before returning any totals:
missing positive allocations, unequal sum, orphan/foreign category references,
invalid stored direction/kind/money or otherwise incompatible contributing state
fail the entire report with 409. Validate ownership with scoped outer joins/checks
so an invalid category cannot silently disappear through an inner join. Preserve
existing same-ledger composite FK protections; do not weaken constraints to read.
Do not repair, invent Unclassified money, truncate, return partial plausible totals
or merely compare grand totals (opposite per-parent errors could cancel). Excluded
voided/transfer/out-of-month facts do not poison the report. No business writes or
read-generated audit mutations occur. Availability mapping remains narrow; an
arbitrary programming defect is not converted into a retryable state conflict.

Existing statement/connection limits bound work; output cardinality follows the
month's currency/category groups, not transaction count. No silent row cap. If
available resource limits prevent a complete report, fail rather than truncate.
V1's sub-second personal-report target remains a target, not a measured result or
guarantee; caches, new indexes and materialized summaries require evidence later.

## 5. `/reports` interaction and privacy lifecycle

Use the existing authenticated shell, ledger picker and active-ledger authority.
Add Reports navigation beside Transactions/Home without discarding financial drafts
or replaying uncertain saves/voids. Use the approved neutral/pastel tokens, existing
focus/button patterns and concise heading **Monthly cash flow**. No new UI library.

A labeled month control (`YYYY-MM`, with native month input where supported) has
separate draft and applied values. Editing makes no request. **Apply month**
validates a snapshot; invalid input focuses its associated error and preserves the
current applied month/results. Valid Apply clears previous totals before loading.
**Refresh report** uses the applied month and preserves draft edits. Initial entry
loads the ledger's current month; return navigation reloads the scoped applied month.

Show the applied month and explicit **Currencies are shown separately; no currency
conversion** copy. Each currency section presents Inflows, Outflows and Net cash
flow, then category directional totals. Desktop uses a semantic table with caption
and scoped headers; mobile uses labeled rows/cards with all the same values and
no horizontal page overflow. Render exact returned money/count strings without JS
financial arithmetic or rounding. Identify inactive categories; keep Unclassified
visible and explain these are current category labels, not archived names.

Distinct states: loading (no old totals), empty (no contributing transactions),
ready including genuine zero totals, sanitized failure and explicit Retry. Announce
applied month and loading/result/error state accessibly without forcing focus on
ordinary refresh. Keep Apply/Refresh focus; associate errors and focus first invalid
input. During bounded 503 cooldown, retain focus with guarded `aria-disabled`
actions; handlers enforce the same guard before changing applied state. No automatic
retry/poll loop. After expiry one explicit action makes one report request.

Keep month, result and request ownership in a report-specific in-memory controller,
not in the financial draft. Reuse authenticated request/schema validation and a
minimal explicit subscription to existing active-ledger/lock lifecycle; do not copy
authorization logic or expose another module's private internals. Bind each request
to user, ledger, auth/scope epoch, applied month and sequence. Abort superseded reads
and navigation-away work; suppress stale successes AND errors even if abort loses
a race. Before publication/actions, check current synchronous auth/scope snapshots.

Synchronously purge report controls/results on sign-out, privacy lock, user change,
ledger switch/removal or lost membership; do not retain hidden private report data.
Authentication-required failures close protected state; missing collection/ledger
access clears the affected scope. No report values, months or IDs enter navigation
URLs, history state, browser storage, logs, telemetry or captures. Only the private
authenticated API request carries ledger/month. Use no-store and existing token,
redirect and referrer protections. Preserve financial draft/uncertain-operation
semantics; scoped report cleanup must not become a financial mutation.

## 6. Acceptance evidence required later

- Exact `0.1000 + 0.2000 = 0.3000`, negative/positive/zero net, four-place fractions,
  multiple maximum-sized parents exceeding transaction limits, hostile ambient
  Decimal context, no float conversion, mixed currencies with no combined total.
- Purchases/income/refunds/reimbursements/adjustments, both transfer directions,
  confirmed/voided facts, genuine zero versus no transactions; counts match parents.
- Business date versus disagreeing timestamp/UTC date, timezone changes, adjacent
  month exclusion, leap/non-leap February, year 0001 and December 9999; malformed,
  duplicate, unknown, missing and oversized query input after authorization.
- Split allocations with no parent multiplication, inactive/renamed categories,
  actual canonical Unclassified, both-direction categories, stable order; each
  inconsistent contributing parent fails without partial data, including offsetting
  imbalances. Excluded inconsistent facts cannot poison the selected report.
- Owner/editor/viewer allowed; exact A/B totals, unrelated/missing equal private
  404, same-token committed revocation, no foreign IDs or labels, scoped aggregate
  SQL, coherent concurrent read snapshot and unchanged complete database snapshot.
- Frontend strict signed/large money boundary; month draft/applied behavior,
  invalid preservation, refresh, accessible cooldown and retry, loading/empty/error,
  stale success/error and navigation races, user/ledger/auth lifecycle purge and
  absence from URLs/storage/logs; existing draft/uncertain-write behavior preserved.
- Actual desktop and mobile Playwright report flows with meaningful category/currency
  values, keyboard labels/focus/status semantics and no overflow. Synthetic fixtures
  only; scoped application locators and privacy-safe reporter/captures remain.

Mac writes source only; Dell runs approved unit, PostgreSQL HTTP/isolation,
lint/type/build and browser validation. Use separate fresh unit/security test
authors and fresh Astra/high security review before completion. No runtime evidence
exists for PEI-027 yet. **Human functional acceptance: NOT RUN. Monitor: PAUSED.**
Execution follows the human-approved implementation plan and its test-first gates
using the selected lead/Mac/Dell method. PEI-028 and later ticket
order remain unchanged; this document marks no ticket implemented or accepted.
