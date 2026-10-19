# PEI-025 — Manual Entry UI Design

**Current disposition — 2026-10-16:** follow the sole lead and Dell worker roles
in [development coordination](../../../CODEX_START_HERE.md#development-coordination)
and [ADR-0010](../../adr/0010-pei-025-coordination-and-review-policy.md).
Historical CONTROL approvals/handoffs and mandatory human keyboard-only/VoiceOver
sign-offs below are superseded. Labels, keyboard operation, focus, announcements,
automated accessibility regressions and financial/security requirements remain
required. **Human functional acceptance: NOT RUN**; no accessibility certification
or ticket acceptance is asserted. The [approved October 16 visual direction](../../design/2026-10-16-approved-visual-direction.md)
supersedes Folio and the earlier exclusion of visual branding wherever they differ.
Mac R2.1 remains **CLOSED BLOCKED**.

The dated design, checkout observations and approval history below are retained
as historical evidence; they do not assign current work or authorize runtime.

Date: 2026-10-08. Author: PEI DESIGN. Status: **Revised for CONTROL rulings;
architecture and primary UX conditionally approved; awaiting final design approval.**

This is one design document, not an implementation plan or authorization to implement.
CONTROL's explicit rulings below are binding design constraints; their inclusion
does not authorize implementation. Remaining detailed proposals await final design
approval. No production code, tests, migrations, configuration, dependencies or
predecessor documents change.

**Required** means established product/security authority, an accepted contract or
an explicit CONTROL ruling. **Proposed** means a detailed PEI-025 design choice
subject to final approval. **Deferred** means
excluded from this delivery. Proposed acceptance criteria describe future evidence;
they are not results from this design session.

## 1. Checkout, authority and evidence

### Checkout inspection

| Observation | Evidence at design start |
|---|---|
| Repository | `/Users/hanchen/Desktop/Personal-Expense-Intelligence` |
| Accepted baseline supplied by PEI CONTROL | `8f82c055b30037d48bb9d4dcf3290dbf7cf61d9f` |
| HEAD | Exactly `8f82c055b30037d48bb9d4dcf3290dbf7cf61d9f` |
| Branch | `pei-024-transaction-api` |
| Ancestry | Baseline is HEAD; `merge-base --is-ancestor` succeeded; symmetric commit counts `0 / 0` |
| Tracked differences from baseline | None, including index and working tree |
| Initial worktree status | Clean; no untracked files |
| Other worktrees | Existing PEI-002, PEI-003, PEI-004 and PEI-005 checkouts were listed and left untouched |
| Design mutation | Only this new Markdown document; no branch change or commit |

At revision start, HEAD/branch remained identical to the baseline, symmetric commit
counts remained `0 / 0`, and the only worktree entry was this untracked design file.
This revision modifies that existing document only; it preserves the original
clean-checkout evidence above rather than describing the revision checkout as clean.

Repository instructions permit a design document and contain no more-specific
`AGENTS.md` under the inspected source/documentation tree. The requested
`docs/specs/YYYY-MM-DD-pei-NNN-…-design.md` path is used. Earlier accepted designs
live under `docs/superpowers/specs/`; none is moved or rewritten.

**Required authority read:** [AGENTS.md](../../../AGENTS.md),
[CODEX_START_HERE.md](../../../CODEX_START_HERE.md),
[DESIGN.md](../../../DESIGN.md) §§2–4, 11–13, 19–20, 24, 26–27, 37–38, 44–45;
[V1_ENGINEERING_SPEC.md](../../../V1_ENGINEERING_SPEC.md) frontend/tenancy/schema,
API §§10–15, frontend §§24–25, auth/security/acceptance §§32–37, 44–45;
[SECURITY.md](../../../SECURITY.md), especially §§4–6, 9, 12–13, 19, 25; and
[IMPLEMENTATION_PLAN.md](../../../IMPLEMENTATION_PLAN.md) PEI-015 and PEI-020–027.
Deployment is unchanged; no deployment design or deployment validation is claimed.

The accepted predecessor designs, their approval clarifications, actual code and
resource author guides were compared rather than treating a proposed design as
the implemented API:

| Ticket | Inspected design and implementation authority | Relevant recorded evidence, not rerun here |
|---|---|---|
| PEI-015 | [Design](2026-10-02-pei-015-frontend-login-session-design.md), [ADR-0004](../../adr/0004-pei-015-browser-session-storage.md), [session guide](../../testing/frontend-auth.md); `frontend/lib/auth/{session,provider,config}.ts`, `lib/{api,me}.ts`, root/auth views, proxy and browser tests | [Validation](../../validation/pei-015.md): 147 frontend unit tests, 48 mocked-provider browser tests across two viewports; separate real PostgreSQL/backend browser acceptance. Live hosted Supabase remains outstanding. |
| PEI-020 | [Design](2026-10-04-pei-020-category-schema-api-design.md), [ADR-0005](../../adr/0005-pei-020-customizable-defaults.md), [guide](../../testing/categories.md); category contracts/HTTP/service and fallback manifest | [Validation](../../validation/pei-020.md): final recorded backend 695 tests, category privacy corrections, separate browser regression; no Category frontend. |
| PEI-021 | [Design](2026-10-05-pei-021-payment-method-schema-api-design.md), [ADR-0006](../../adr/0006-pei-021-ledger-payment-methods.md), [guide](../../testing/payment-methods.md); PaymentMethod contracts/HTTP/service | [Validation](../../validation/pei-021.md): 881 backend tests, separate browser acceptance; optional Cash and finite descriptor defenses, no PaymentMethod frontend. |
| PEI-022 | [Design](2026-10-06-pei-022-transaction-schema-design.md), [ADR-0007](../../adr/0007-pei-022-transaction-schema.md), [schema guide](../../testing/transactions.md) | [Validation](../../validation/pei-022.md): 1005 backend tests; stored versus typed money boundaries and a retained predecessor coverage limitation. |
| PEI-023 | [Design](2026-10-06-pei-023-transaction-allocation-design.md), [ADR-0008](../../adr/0008-pei-023-transaction-allocation.md), allocation guide; `transactions/allocations.py` eligibility/balance/replacement | [Validation](../../validation/pei-023.md): 1238 backend tests; exact-set primitive and inactive retention, no public allocation-row API. |
| PEI-024 | [Design](2026-10-07-pei-024-transaction-crud-api-design.md), [ADR-0009](../../adr/0009-pei-024-transaction-api-audit.md), [API guide](../../testing/transaction-api.md); `transactions/{contracts,http,service,cursor,currency}.py` | [Validation](../../validation/pei-024.md): final correction records 1586 backend tests and seven locked-state PATCH regressions. No manual-entry browser acceptance, idempotency or stale-edit protection. |

Historical documents retain “awaiting acceptance” language. The exact baseline
acceptance in this assignment supplies the current acceptance boundary; this
document does not retroactively edit their evidence. Their test counts are not
cumulative and do not certify this proposed UI. Dependency advisories recorded
in PEI-015/020 remain a separate follow-up (recorded review date 2026-10-11);
this design neither reruns an audit nor asserts current vulnerability status.

### CONTROL rulings and resolved authority questions

**Required — scope ruling:** PEI-025 delivers the complete manual-entry journey:
create, basic responsive history, Detail, edit, void and basic cursor pagination.
All history filter controls, including dates, direction, kind, status, Category and
PaymentMethod, and richer history-specific functionality are **Deferred to PEI-026**.
PEI-026 must extend the shared PEI-025 history implementation, not replace it.
The narrower original ticket wording in `IMPLEMENTATION_PLAN.md` is acknowledged;
CONTROL's explicit ruling resolves the overlap for this design. No new scope ADR
or further scope ruling is a prerequisite imposed by this document. Existing ADRs,
authority documents and PEI-026 implementation remain unchanged.

**Required — API query privacy ruling:** CONTROL approves the exact PEI-024
allowlisted query parameters on authenticated same-origin API requests. Browser
navigation URLs, browser history (including history state), analytics, logs and
diagnostics must contain no financial filter values or cursors. Cursors are private
navigation data, never authentication or authorization tokens. Preserve no-store
and backend ledger authorization. This approval does not pull filter UI into
PEI-025 or allow arbitrary query keys, financial payloads or client authority claims.
PEI-025 sends only the basic pagination parameters specified in §9; accepted
Category/PaymentMethod list status queries remain unchanged.

**Required — recovery/lifetime rulings:** preserve drafts on Category-load failure
and require valid classifications before positive-amount create/edit submission;
never synthesize IDs or fallback rows. Keep financial drafts in memory only and
synchronously invalidate private state before any cross-account rendering. Preserve
an uncertain create draft during history inspection, with no automatic POST replay
or field-match proof of success. Real authenticated PostgreSQL-backed browser,
mobile/accessibility, security/privacy and predecessor acceptance remain mandatory.

The accepted `/me` timezone contract was reverified for this revision (§5). No
unresolved authority question remains from the two conflicts in the initial draft.
ADRs 0004–0009 continue to govern session storage, fallback protection, optional
Cash, zero money, schema staging and API semantics. Final design approval and
separate implementation authorization are still required.

## 2. Scope and actual frontend inventory

### Scope matrix

| Required objective / proposed delivery | Boundary |
|---|---|
| Authenticated manual create | Confirmed Transaction plus complete allocations; no evidence prerequisite |
| Inspect/history/edit/void | Required PEI-025 basic responsive history, Detail, edit, void, refresh and cursor pagination through existing five API operations |
| History filters and richer history | Deferred to PEI-026; extend shared PEI-025 history components/client and preserve their acceptance guarantees rather than replace them |
| Exact classification | One Category or split; explicit Unclassified; no invented money |
| Existing PaymentMethod or no method | Active cash/card selections; exact historical inactive retention |
| Error/session recovery | Preserve drafts when safe; private stale work is suppressed; no mutation replay |
| Responsive/accessibility | Phone entry and readable tablet/desktop history; semantic native controls |
| Deferred | Receipt/camera/OCR/AI, evidence, items, claims, refund links, paired transfers, recurrence, banks, reports, merchant normalization, audit UI, account/ledger/member administration, new backend APIs |

Refund/reimbursement/transfer **kind labels already in the API** remain available.
Their relationships, claims and second legs remain deferred. A transfer is one
explicit directional observation, not an inferred expense/income or balanced pair.

### Installed and reusable

| Existing file/capability | What can actually be reused |
|---|---|
| `frontend/app/layout.tsx` | One root `AuthProvider`; static generic metadata; neutral server shell |
| `app/page.tsx`, `app/login/page.tsx`, `app/auth-view.tsx` | Dynamic home/login; existing-account email/password; loading/recovery/sign-out; home currently lists all returned ledger summaries |
| `app/auth-provider.tsx`, `lib/auth/session.ts` | `useAuth().request`, `state`, `getSnapshot`, sign-in/out and bounded bootstrap retry. Coordinator owns generation/revision, cross-tab logout barrier and restoration. |
| `lib/api.ts` | Zod response validation, same-origin path guard, bearer closure, cookie omission, redirect rejection, 20-second deadline, safe `ApiFailure`; no generic request replay |
| `lib/me.ts` | Strict `/me` schema; Zod jitless setting for CSP; user ID and ordered membership summaries in memory |
| `next.config.ts` | Fixed `/api/v1/:path*` rewrite; forwards to private configured upstream; no BFF authorization or cookie session |
| `proxy.ts` | Production nonce CSP, currently matched only on `/` and `/login` |
| `app/globals.css`, `auth-view.tsx` | Tailwind import; neutral gray borders, blue focus ring, 44px minimum controls; no component library/design system |
| `package.json` | Next 16.3.8, React 19.3.0, Supabase 2.117.2, React Hook Form 7.89.0, Zod 4.6.5; Tailwind 4.3.3; no decimal, query-cache or dialog library |
| `tsconfig.json` | Strict TypeScript, ES2017 target with esnext types; BigInt constructor/operator use must avoid BigInt literal syntax requiring a newer target |
| Existing tests | Vitest 4.1.11/jsdom, Testing Library React, Playwright 1.63.0; desktop Chrome and Pixel 7 Chromium projects; safe reporter, privacy controls, real-backend runner |

**Required findings:** there is no Transaction/Category/PaymentMethod UI, active
ledger selector, route guard for financial pages, financial response schema,
generic modal library, decimal library, TanStack Query installation, or currency
catalog endpoint. Do not pretend the V1 component list is already implemented.
No installed axe/accessibility scanner is claimed.

`/me` usually provisions one Personal ledger, but supports existing membership
graphs and returns multiple ordered ledgers without a `personal` marker. Current
home displays all of them. Do not infer the active ledger from the name “Personal,”
the first array item, a URL parameter, or a JWT claim.

**Proposed selection:** automatically use the sole returned membership; for more
than one, require an explicit “Open transactions” action on the existing ledger
cards. Retain that choice only in this tab's memory and show its current name in
the financial header. Deep links with no selected scope show the chooser first.
Switching ledger while dirty offers stay/discard; confirmed switching clears the
old draft, data and cursors before fetching the new ledger. No create/rename/share
ledger functionality or persistent preference is added.

## 3. Accepted API contract to preserve

**Required.** Source of truth is the accepted implementation, particularly
`backend/app/transactions/contracts.py`, `transactions/http.py`,
`transactions/service.py` and the resource guides linked above.

### Operations and DTOs

| Operation | Minimum role | Request / success |
|---|---|---|
| GET ledger `/transactions` | viewer | Accepted filters only; 200 `{transactions: Summary[], next_cursor: string|null}` |
| POST ledger `/transactions` | editor (owner allowed) | Complete create DTO; 201 Detail, Location header |
| GET ledger `/transactions/{id}` | viewer | No query keys; 200 Detail |
| PATCH ledger `/transactions/{id}` | editor | Nonempty partial DTO, omission semantics; 200 Detail |
| POST ledger `/transactions/{id}/void` | editor | **No body**, including no `{}`; 200 Detail |

Every route is prefixed `/api/v1/ledgers/{ledger_id}`. The service rechecks the
minimum role. Backend JWT and fresh membership checks are authoritative. No
DELETE, restore, bulk, allocation-row, audit or Category/PaymentMethod detail
endpoint is available to this UI.

Summary fields: `id`, `direction`, `transaction_kind`, `amount`, `currency`,
`occurred_on`, nullable `occurred_at`, `merchant_display_name`, `source_name`,
`payment_method_id`, `status`, `created_at`, `updated_at`. Detail adds `notes` and
`allocations: [{category_id, amount}]`. There is no ledger/creator field in these
DTOs, no Category name, no allocation ID/provenance and no count/total.

Success schemas must validate structure, UUIDs, exact four-place money, date and
aware UTC timestamps; nullable values are present as null. **Read schemas must
not apply new-write currency/text/100-row/balance rules to legacy responses.**
Representable legacy history remains readable. A list summary is not evidence
that the underlying allocation set is balanced. Metadata dictionaries are
separate requests and are not a historical-label snapshot.

### Form/write field contract

| Field | Accepted wire rules |
|---|---|
| `direction` | `outflow` or `inflow`; required on create, non-null if patched |
| `transaction_kind` | `purchase`, `income`, `refund`, `reimbursement`, `transfer`, `adjustment`; matrix below |
| `amount` | Strict nonnegative decimal **string**, max `999999999999999.9999`; no numeric JSON tokens |
| `currency` | Three uppercase ASCII letters in the backend's pinned current/historical ISO catalog, excluding XTS/XXX; no FX, minor-unit rounding or date-range inference |
| `occurred_on` | Real Gregorian `YYYY-MM-DD`, years 0001–9999; future dates allowed; independent business date |
| `occurred_at` | Optional/null aware `YYYY-MM-DDTHH:MM:SS[.1–6 digits](Z\|±HH:MM)`; reject `-00:00`, invalid time/date, leap seconds, 24:00 and UTC-range overflow |
| `merchant_display_name`, `source_name` | Optional/null; reject Unicode Cc/Cs before trimming; then 1–255 Unicode code points; preserve internal case/spacing |
| `payment_method_id` | Optional/null UUID; new/changed selection active and same ledger; unchanged inactive reference allowed |
| `notes` | Optional/null; CRLF/CR → LF; Cc except LF/TAB and Cs invalid; trimmed 1–4000 code points, at most 16000 UTF-8 bytes |
| `allocations` | Required create array, at most 100 explicit rows; each has only Category UUID and positive decimal-string amount; unique Categories; exact sum |

Strict wire money grammar is full-match
`(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,4})?`.
Responses use four fractional digits, timestamps UTC with six fractional digits
and `Z`. Zero Transaction amount requires `[]`, not a zero-valued Category row.
Missing money is not zero. There is no backend automatic remainder.

POST/PATCH bodies are strict JSON objects capped at 65,536 streamed UTF-8 bytes;
unknown keys, duplicate keys and all JSON numeric tokens are rejected. Use only
the allowed DTO fields. No client status, ledger/user authority, row timestamps,
allocation identity, `source`, confidence or confirmation fields may be sent.

| Kind | Inflow | Outflow |
|---|---|---|
| purchase | No | Yes |
| income, refund, reimbursement | Yes | No |
| transfer, adjustment | Yes | Yes |

### Lookup resources

GET `/categories?status=all` returns `{categories: [...]}` with
`id,name,direction_scope,is_active,is_system,sort_order,created_at,updated_at`.
GET `/payment-methods?status=all` returns `{payment_methods: [...]}` with
`id,type,network,nickname,last_four,institution,active,created_at,updated_at`.
Both allow viewer, are no-store, have no pagination, and accept only the
`active|inactive|all` status filter (default active). Preserve server order in
selectors; do not reproduce database collation in JavaScript.

Categories sort active first, sort_order, lower(name), UUID. PaymentMethods sort
active first, Cash first, lower(coalesced nickname/network/type), last_four then
UUID. Category direction is immutable through its API. Ordinary defaults may be
renamed/deactivated. `is_system` rows are protected; a name match alone is not
Unclassified identity. Cash is identified by `type=cash`, not its nickname.

## 4. Navigation, journeys and page states

**Proposed:** dedicated responsive pages, shared form and persistent in-memory
draft owner. Canonical routes for all viewports:

| Route | Presentation |
|---|---|
| `/` | Existing authenticated home/ledger cards, “History” and “New transaction” for selected ledger |
| `/transactions` | Basic responsive history with refresh and bounded cursor pagination; no filter controls in PEI-025 |
| `/transactions/new` | New manual Transaction form |
| `/transactions/[id]` | Detail, status and permitted actions |
| `/transactions/[id]/edit` | Same form initialized from authoritative Detail |

Use one detail route rather than parallel singular mobile/plural desktop routes;
V1 §24 explicitly permits shared responsive implementations. `/add` capture and
proposal routes remain deferred. IDs in route paths locate requests and grant no
authority. No financial values, filters, cursors, tokens or ledger selection go in
the browser address query/hash or history state. Detail links use only the UUID.

| Presentation alternative | Tradeoff |
|---|---|
| **Dedicated pages, recommended** | Full-height mobile keyboard space, ordinary headings/back links, direct detail access and room for 100 rows; requires explicit memory draft ownership across route changes |
| Modal | Fast context switch but awkward scrolling/keyboard and split forms; more focus/inert/back-navigation work |
| Drawer | Useful on desktop but still needs a mobile page and two navigation behaviors; unnecessary complexity now |

Only discard and void use small confirmation dialogs; entry/edit does not.

### Journeys

1. **Manual outflow:** home → history → New → review visible defaults → amount →
   select one eligible Category (full amount), or explicitly choose Unclassified
   → optionally merchant/method/notes → Save → returned Detail with “Transaction
   saved.” Focus the detail heading/status. Do not synthesize a local ID or insert
   an optimistic history row. No evidence or item step.
2. **Income or another kind:** choose Money in and its compatible kind explicitly;
   enter source/amount and matching allocations. Kind is independent of Category.
   Choosing the Refund Category does not change kind or establish a refund link.
3. **Split:** switch Category section to Split, keep the existing selection and
   amount, add rows, edit exact amounts, explicitly assign remaining unknown money
   to Unclassified, save only when complete and balanced.
4. **Edit:** Detail → Edit → fetch a fresh Detail baseline → change fields → save
   the minimal PATCH. Valid success replaces the baseline and returns to Detail.
   Existing values are not replaced with create defaults.
5. **Void:** Detail → Void → read confirmation → deliberate confirm → bodyless POST
   → returned Detail marked Voided. Remain on detail, retain the fact and hide Edit.
6. **Uncertain create:** stay with the preserved draft and uncertain banner → View
   history → refresh/inspect existing records → Resume draft → either discard or
   deliberately choose “Save as another transaction” after duplicate warning.

No “save and add another,” bulk edit, duplicate detection or totals are needed.

### State behavior

| State | Presentation and actions |
|---|---|
| Auth/bootstrap/ledger choice pending | Existing neutral auth/recovery or chooser; no old financial content flashes |
| Initial history loading | Heading plus `role=status` “Loading transactions…”; no invented rows/count |
| Empty unfiltered history | “No transactions yet”; New action if allowed |
| Empty continuation page after concurrent changes | “No more transactions on this page”; Previous/Newest actions; do not imply the ledger has no records |
| Read/network error | Safe inline explanation and explicit Retry; retain current page position; prior same-scope page may remain clearly marked “Could not refresh” unless auth/access is invalid |
| Loading detail/edit | Neutral skeleton/text; do not initialize edit from a summary missing notes/allocations |
| Lookup failure | Distinguish failed load from empty list; Retry that lookup; preserve all draft text; Category failure blocks positive-amount create/edit submission until classification validation recovers |
| Local invalid submit | No network call; error summary + field associations; expand advanced section containing an error |
| Save pending | Synchronous submission latch, `aria-busy`; disable duplicate submit/edit inputs; retain input DOM and focus |
| Successful create/edit/void | Trust validated returned Detail in current scope; invalidate history pages/cursors; fresh GET when history is next opened |
| Definite rejection | Preserve input/focus; inline safe recovery; no clearing or replay |
| Uncertain mutation | Distinct state (§11); pending latch transitions to deliberate recovery, not ordinary Retry |

### Draft navigation

One unfinished create **or** edit draft per tab/selected ledger is sufficient.
Opening another form asks Resume or Discard before replacing it. Intentional
in-app navigation with a dirty draft offers Stay, Keep draft and leave, or Discard;
the small dialog describes the action without embedding financial data in URLs.
An uncertain create's View history explicitly keeps its draft and uncertainty.
Navigation back to a saved form creates no implicit resubmission.

Use in-memory state above route pages so client navigation/back does not destroy
the draft; show “Resume unsaved transaction” in the selected ledger's private
header. Native `beforeunload` is a best-effort warning only while dirty/uncertain;
the browser chooses its text and may not show it on mobile. Do not build a custom
browser-history trap or promise reliable interception of browser Back/swipe.
Client Back is safe because the retained draft remains resumable. Reload, tab
close, process eviction or definitive sign-out can lose it. Say “Draft kept in
this tab only.” No localStorage/sessionStorage/IndexedDB persistence.

## 5. Form layout, defaults and validation

**Proposed:** a single-column form with visible amount/currency, direction/kind,
business date, primary counterparty, Category section, PaymentMethod and Notes.
“More details” discloses the secondary counterparty and exact timestamp. Existing
nonempty secondary/time values and errors automatically expand that disclosure.
Do not conceal an existing value that may affect the user's edit.

| Field label | Presentation/default proposal | Rationale and limitation |
|---|---|---|
| Money out / Money in | Native radio group; new draft starts visibly at Money out | Common purchase path; a reviewable draft default, never evidence of actual direction |
| Transaction kind | Visible select; new draft starts Purchase | Full matrix is available; no hidden refund/reimbursement/transfer inference |
| Amount | Blank, prominent text input, `inputMode=decimal` | No invented zero; four places supported; never type=number/valueAsNumber |
| Currency | Visible short text input prefilled from selected `/me` ledger `base_currency` | Explicit editable draft choice, not server fallback or inferred currency; backend catalog still validates |
| Date | Native date control plus format help; initial “today” using the selected ledger's verified `timezone` in `/me.ledgers[]` | Device clock supplies a proposed date; display its ledger-zone basis; do not reset at midnight/rerender; unusable zone means blank/manual date with explicit help, not silent device-zone fallback |
| Merchant | Visible primary for outflow; blank | Keep separate from Source; no normalization/entity lookup |
| Source | Visible primary for inflow; blank | Merchant remains available under More details; both may coexist and either may be unknown |
| Category | No initial classification; select active compatible Category or explicit Unclassified action | Unknown is valid, but saving a positive amount requires an explicit complete set |
| Payment method (optional) | “No payment method recorded,” encoded null | Does not mean Cash or that no method existed; no last-used/card guess |
| Notes (optional) | Blank multiline textarea | Avoid requesting account/card secrets; no character-based categorization |
| Exact time (optional, with UTC offset) | Blank advanced text field with format example and ledger timezone context | No default time, inferred midnight or naive datetime-local conversion |

Currency input may visibly uppercase ASCII letters on blur; never silently
truncate, substitute a symbol, copy another Transaction's currency, or convert
money. Check shape locally; do not copy the backend ISO catalog or call an
invented currency endpoint. A shaped code can still fail server validation.
Changing currency shows “Amounts are unchanged; no currency conversion is made”
and requires explicit review of the full allocation set before save.

**Verified accepted contract:** `/api/v1/me` includes `timezone` on every ledger
summary. `MeLedger` and `_ledger_response` in
[backend/app/provisioning/service.py](../../../backend/app/provisioning/service.py)
require and return the stored value; `_ledger_response` calls `validate_timezone`
in [backend/app/provisioning/settings.py](../../../backend/app/provisioning/settings.py),
which checks the IANA timezone database via `available_timezones()` and `ZoneInfo`.
An invalid stored zone causes provisioning conflict, not a guessed value. The
accepted [frontend/lib/me.ts](../../../frontend/lib/me.ts) also requires a nonempty,
bounded timezone string, although it does not independently validate IANA membership.
Existing `test_stored_timezone_currency_and_order` and `/me` HTTP timezone cases
were inspected as source evidence; no tests were executed for this revision.

Therefore retain the new-draft ledger-zone today proposal; the timezone is supplied
by the accepted API rather than invented by the UI. Show “Suggested date: today in
[ledger timezone]” as escaped text, and keep the date editable. Browser/device clock
accuracy is not backend authority. If the browser cannot apply an otherwise returned
zone, leave a new date blank and show “We could not determine today's date in this
ledger's timezone. Enter the transaction date.” Do not substitute UTC, the device
zone or this design session's timezone. Do not erase an already entered or loaded
business date. Missing `timezone` is a malformed `/me` response and must retain the
existing bootstrap contract failure, not be worked around with an authenticated form.

Business date is a date string, never `new Date(dateOnly)` followed by local
formatting. Derive a new draft's default using the selected IANA timezone and
calendar parts; never recompute saved dates from timestamps. Exact-time entry
requires seconds and an explicit offset; do not guess DST folds/gaps. Preserve
the original UTC microsecond string on untouched edits; JavaScript Date's
millisecond precision must not truncate it. A user-edited timestamp is validated
as input and sent separately from `occurred_on`; a differing calendar day is legal.

Validation uses local feedback for usability and accepted DTO shape, then backend
validation as final authority. Explain requiredness in text, not an asterisk alone.
Validate on blur and submit; avoid error banners for each intermediate keystroke.
Blank optional text deliberately becomes null when cleared; whitespace-only input
does not go to the API as an empty string. Use Unicode code-point counts and UTF-8
bytes for limits rather than JS UTF-16 `.length` alone. Do not auto-trim or reject
unchanged legacy read values merely to open or save another field.

The client does exact local balance/compatibility checks but does not reproduce
backend ownership, provenance, catalog maintenance, locking, audit or reporting.
The HTTP payload is measured as UTF-8 JSON before sending to catch an oversized
request without exposing its contents in diagnostics.

## 6. Exact-money representation

**Required:** never use JS binary floating point for financial parsing,
calculation, comparison, persistence or formatting. No `Number(amount)`,
`parseFloat`, `valueAsNumber`, numeric Zod coercion, `toFixed`, epsilon or implicit
currency-minor-unit rounding. Backend Decimal remains authoritative.

**Proposed:** draft text plus exact integer ten-thousandths with built-in `BigInt`.
No library is installed or needed for addition/subtraction/comparison at fixed
scale. Use `BigInt("10000")` and other constructor constants under the existing
ES2017 TypeScript target, not `10000n` literals. BigInt never enters JSON, React
rendered values or browser storage; serialize to strict decimal strings first.
Verify support in the existing real Chromium browser acceptance. An unsupported
browser gets a fixed unsupported-browser message, never a Number fallback.

### Parsing and normalization

Keep the exact user's text until blur/submit; do not reset the caret while typing.
Track blank, incomplete, invalid and valid separately. Blank is not zero.

| Draft input | Treatment |
|---|---|
| `""`, `"."` | Intermediate; cannot save, no financial value |
| `"12."` | Intermediate while focused; on blur/submit normalize visibly to `12.0000` |
| `".5"`, `"00012.30"` | Permitted typing conveniences; normalize visibly to `0.5000`, `12.3000` |
| `"12"`, `"12.3"`, `"12.3456"` | Exact valid values; pad to four places for wire/edit baseline |
| More than four fractional digits, including trailing zero | Error; never round or truncate |
| Signs, negative zero, exponent, whitespace, comma/group separator, symbol, non-ASCII digits | Error with “Use digits and a decimal point”; never guess a decimal separator |
| Too long/out of bound | Error; raw text is bounded to 32 characters, normalized integer part to at most 15 digits and value to the storage maximum |

After checking bounded ASCII draft grammar, remove leading integer zeros, supply
zero before a leading dot, remove an empty trailing fractional delimiter on
commit, pad the fractional part to four digits, and parse integer/fraction strings
directly as BigInt. Every resulting wire value must independently pass the strict
API grammar. API response parsing is stricter: exactly four fractional places,
no convenience forms. Preserve all nonzero fractional digits on edit.

Scale is 10,000. Zero is `BigInt("0")`. Maximum units are
`BigInt("9999999999999999999")`; this is deliberately above Number's safe integer
range. Allocation units must be positive. Sums may temporarily exceed the parent
bound; BigInt can compute the diagnostic without overflow. Reject any individual
out-of-bound value and any unequal final sum.

Addition sums units. Remaining units = parent units minus sum of valid rows;
negative means over-allocated. If any row is blank/invalid, show “Complete the
allocation amounts to calculate the balance,” not a misleading exact remainder.
Comparison is integer equality. Serialization uses integer quotient/remainder
by 10,000 and four-digit zero padding, without conversion through Number.

**Proposed display:** show code plus plain ASCII exact value, e.g. `USD 12.3400`,
everywhere money is editable or inspected. History also retains four places;
direction appears as Money in/out and a separate optional +/− visual sign. The
sign is not persisted in amount. Use tabular digits; do not let locale currency
formatters silently round to two places. Locale can format calendar dates and
nonfinancial text; decimal entry remains explicitly dot-based. Broader localized
number entry/grouping is Deferred. This chooses predictable precision over a
more familiar but potentially rounded currency display.

## 7. Allocation editor and explicit Unclassified

### Strategy comparison

| Choice | Benefits | Costs / difficult cases |
|---|---|---|
| A: visible automatic draft remainder | Few clicks; quick unknown classification | Amount changes can silently move money into Unclassified, particularly on edit; zero/over-allocation/inactive history need extra modes; visibility alone is not deliberate classification |
| **B: explicit assignment, recommended** | User chooses where every residual goes; stable edit baseline; simple exact rules | One extra action for an unknown remainder; save remains blocked until resolved |
| Hybrid A for create, B for edit | Fast initial entry | Two policies to learn and test; not justified for this smallest coherent UI |

**Proposed B:** no automatic Unclassified row at initial load, read, amount change,
direction change or failed save. A positive remainder displays its exact amount
and “Assign remainder to Unclassified.” An entirely unknown new entry has the
same action for the full amount. The action visibly adds/increases the actual
fallback row once; subsequent amount changes do not keep it automatically in sync
in Split mode. It is a user choice, not backend `default_unclassified` provenance.

### Single Category and split behavior

Single mode is explicitly labeled “One category — full amount.” Choosing a
Category assigns the current valid positive total to it. Its amount is read-only
and visibly equals the total. Subsequent total edits in **this clearly labeled
mode** update that one active eligible row; this coupling is not an automatic
Unclassified remainder rule. Choosing Unclassified explicitly can also be the
single full-amount choice. Until amount and selection are complete, save is invalid.

Edit loads a one-row valid active allocation as Single; multiple rows as Split.
Inactive or deficient legacy sets open in Split/preserved-history mode, avoiding
implicit changes to an inactive amount. Users can choose Split from Single at
any time; keep its current Category/amount and add a blank row only on “Add split.”
Returning from multiple populated rows to Single requires a deliberate replacement
confirmation and Category selection; never collapse a split silently.

Split rows have Category, exact Amount, and named Remove controls. Category selects
omit already-chosen IDs except their own; validate duplicate IDs again at submit.
Adding a row focuses its Category control. Removing a row is the user's explicit
removal of that allocation; keep Transaction total unchanged and show the resulting
remainder. Do not redistribute/rescale other rows. Preserve row keys and focus
independent of Category choice; client row keys are not sent as allocation IDs.

Show Total, Allocated and Remaining/Over by, each with currency and four places.
The Unclassified action is available only for a valid positive remainder and a
verified usable fallback. If a fallback row exists, add the remainder exactly to
that row rather than create a duplicate. No action on zero/negative remainder.
Enforce at most 100 explicit rows, including Unclassified. At the limit, a new
fallback row cannot be added; an existing one can be increased. Never silently
drop the 101st row or truncate historic rows.

When total becomes zero and allocations exist, keep their input visible as invalid
pending resolution. Offer “Clear allocations for zero amount,” an explicit action
with a short confirmation when rows contain saved/typed data; serialize `[]` only
after clearing. A fresh zero draft with no populated rows needs no Category.
Changing back to positive requires deliberate allocations; never resurrect cleared
rows as persisted facts. Incomplete blank rows must be completed or removed before
save, not silently discarded by serialization.

### Protected Category resolution and history

**Required:** resolve fallback from the authorized ledger's Category list. Require
one unambiguous row with `is_system=true`, `is_active=true`,
`direction_scope=both`, and the reserved case-insensitive name `Unclassified`.
Use that row's UUID. Do not trust a matching ordinary name, assume a hardcoded UUID,
pick an arbitrary system row or reconstruct seed defaults. Ambiguous/malformed/
missing fallback disables the fallback action and shows “Unclassified is
unavailable; this ledger needs attention.” No repair/creation calls.

A correctly selected and balanced ordinary Category set does not depend on an
unrelated fallback. Permit it if the user otherwise has access; `/me` may itself
block an established owner ledger with invalid fallback. A Category-list failure
does not justify pretending an empty list or inferring the fallback.

**Required Category-load recovery:** preserve all draft strings, allocation row
keys/amounts/selected IDs, baseline, dirty state and any uncertain-create flag on
load/refresh failure. Show a local “Categories could not be loaded” message and an
explicit Retry. Existing labels may remain marked stale, but a failed list is not
validation of eligible classifications. Positive-amount create/edit submission is
blocked until a successful, schema-valid list for the current account/ledger lets
the complete set pass exact balance, uniqueness, scope and active/historical-retention
checks. This includes metadata-only positive edits; classification validity is not
bypassed merely because allocations would be omitted. Retry never reinitializes
the form, replays a save, creates Unclassified or synthesizes a Category UUID.

Zero with `[]` requires no Category; read-only Detail/history and dedicated void of
a legacy deficient record remain available under their separate contracts. A valid
ordinary positive set may still proceed after successful lookup even if an unrelated
protected fallback is unavailable. Backend validation and locked eligibility checks
remain authoritative after local checks succeed.

New/changed selections must be active and `direction_scope` equal to direction or
`both`, for every kind. Preserve an inactive original Category/amount pair with
“Inactive — retained from this transaction.” Its amount is locked while retained;
user may remove/replace it, not change its value under the inactive ID. Within an
unsaved edit, restoring the exact original pair is restoration of the draft, not
a new server selection; after a saved removal it is unavailable. Direction scope
and protected-fallback checks still apply. Server decides eligibility under locks.

The Category API provides current names, not historical names. Use `status=all`
for current detail labels and edit eligibility; future history filters belong to
PEI-026. If a lookup fails or an ID is absent, display
“Category unavailable” with the exact amount, and distinguish loading/error from
successful-list absence. Never relabel it Unclassified. Unknown references block
positive-amount submission until resolved explicitly. After successful lookup and
local classification validation, unchanged metadata-only edits still omit allocations
and let the backend revalidate; do not force a fabricated replacement.

Legacy positive-but-unallocated, unbalanced, zero-with-children, incompatible or
over-100-row details render honestly with “Allocations need attention.” Show the
actual rows and exact discrepancy, not a reconstructed valid set. “Correct
allocations” enters explicit replacement editing. More than 100 existing rows
remain fully readable and may be omitted on otherwise valid metadata PATCH;
replacement requires the user to produce at most 100 rows deliberately. No
automatic consolidation or backfill. An invalid retained set may cause even a
metadata edit to fail with `transaction_state_conflict`; offer explicit correction
or return/void, not a bypass.

### Direction/kind changes

**Proposed:** both controls stay explicit. A change never silently changes the
other control, counterparty fields or allocations. If incompatible, preserve the
requested values and explain the allowed combination beside both controls; block
save until the user chooses a valid kind/direction. Do not select Income just
because Money in was clicked, or Purchase when Money out is clicked.

Keep each existing Category/amount row after direction changes. Compatible `both`
rows remain; incompatible rows stay visible with a message and must be explicitly
replaced/removed. Preserve amounts when Category is replaced. No automatic
conversion to Unclassified, no lost notes/source/merchant and no inferred refund
relationship. Changed direction/currency/amount requires a full set even when
the visible Category/amount pairs did not otherwise change.

## 8. PaymentMethod and Cash

**Proposed:** selection only. There is no existing creation page to link to;
do not create an inline manager or a broken Settings link merely because POST
exists. Cash acceptance uses an already-created active cash resource. It is
optional and never provisioned by this form, `/me`, list loading or a failed save.

The first option is “No payment method recorded” → null. List active methods in
server order. Cash displays `Cash` and its optional nickname; a card nicknamed
Cash must still display card type and masked last-four. Card label preference:
nickname, then network, then “Card,” with `••1234`; institution is secondary text
when useful to distinguish entries. Distinct UUIDs with identical descriptors
remain distinct options; do not merge them or treat metadata as identity. If
indistinguishable, add stable option ordinals within this loaded list rather than
invent account details. Detail may show all provided safe descriptors as text.

An unchanged inactive original method remains shown as “Inactive — retained.”
The user may keep, clear or change it to an active one. The select must not offer
other inactive methods as new choices. Reverting to the original ID before saving
is permitted; saving a replacement ends that historical exception for later edits.

No methods: “No saved payment methods. You can save without one.” No automatic
Cash selection. Fetch failure: “Payment methods could not be loaded” with Retry;
a create with explicitly null method can still be saved, and an untouched edit
reference can remain omitted. Missing historical metadata displays “Payment method
unavailable,” never “Cash” or “No method.” No PAN/CVV/expiry entry or display is added.

## 9. History, detail and cursor behavior

**Required scope; proposed presentation:** PEI-025 supplies basic responsive history,
Detail, refresh and cursor pagination. It requests `status=all`, `limit=50` and only
adds `cursor` for continuation; it sends no optional financial filters. Show voided
records and transfers explicitly. All history filter controls are deferred to
PEI-026, which must extend this shared implementation rather than replace it.
Phone cards show business date, merchant/source or “No merchant or source recorded,”
exact signed-for-display amount/currency, kind and textual Voided status; optional
PaymentMethod label may follow. Desktop table columns are Date, Merchant/Source,
Amount, Direction, Kind, Payment and Status. Detail links are actual links, not
click-only table rows. No Category column, category chips, notes preview or
allocation-balance badge on history: Summary lacks those fields. Avoid N+1 detail
fetches to fabricate an enriched history page.

Detail shows both labels when present, exact amount/currency, business date,
optional exact instant, kind/direction, method, notes and actual allocations.
Absent text is “Not recorded,” not an invented merchant/source. Row created/updated
timestamps may appear as “Record created/updated” in More details, never as an
audit trail or occurrence time. Do not show creator, model confidence, user-confirmed
status, allocation provenance/IDs, receipt indicator or audit events absent from
the DTO. Notes are escaped plain multiline text with wrapping, not HTML/Markdown.

### Deferred filters and shared extension boundary

**Deferred to PEI-026:** date, direction, kind, status, Category and PaymentMethod
filter controls, filter drafts/Apply/Clear and richer history-specific functionality.
No hidden filter state, unused filter form components or speculative filter engine
is part of PEI-025. Future PEI-026 work must extend the same history view, scoped API
client and cursor ownership behavior, retaining PEI-025's tests and privacy controls.
Its control design/implementation is not started by this document.

**Required accepted API reference, not PEI-025 UI scope:** the complete PEI-024 query
allowlist is `date_from`, `date_to`, `direction`, `kind`, `status`, `category_id`,
`payment_method_id`, `limit`, `cursor`. Do not transmit any unknown or duplicate key.
The API's dates are inclusive; filters are ANDed and cursors bind effective filters/
ledger. Missing/foreign filter IDs yield the same empty result; historical inactive
IDs may be filtered without making them eligible for new selections. No null-method
shorthand, text/merchant/amount/currency search, page/offset, custom sort or totals
endpoint is available. This contract remains intact, including its predecessor
regressions, while the frontend filter controls are deferred.

### Basic cursor navigation

Next/Older uses `next_cursor` verbatim with fixed `status=all`, `limit=50`. Previous
uses an in-memory stack of prior page-start cursors; Start over/Refresh discards
the stack. Keep only the displayed page, not an unbounded appended history cache.
Ledger change resets cursor and page stack atomically. Hide/disable Next
when cursor is null. Do not decode, modify, log, persist or trust cursors as access.
An invalid/expired-context cursor gives “History changed or this page is no longer
available. Start from newest,” not an automatic mutation or invented offset.

Ordering is backend `occurred_on DESC, id DESC`. UUID tie order is not an occurrence
time. Concurrent writes can move records between requests, causing repeats or
omissions; pages are not a snapshot. State this near pagination help and provide
Refresh. Successful mutations restart history from newest. A backdated saved row
may be on a later page; its returned Detail remains directly inspectable. Do not
inject it into the first page and break backend ordering.

**Required approved query privacy:** only exact accepted parameters may appear on
authenticated same-origin API GETs. PEI-025 uses the basic pagination subset above;
approval of the complete allowlist does not authorize PEI-026 filter controls now.
Financial filter values and cursors never enter browser navigation URLs, browser
history/history state, analytics, logs or diagnostics. Keep page cursor stacks only
in private memory, not router query/hash/history state. Do not log API URLs/query
strings. Cursors are private navigation data, not authentication/authorization
tokens. Ledger UUIDs in request paths route to backend membership checks and grant
no authority. Preserve request/response no-store; no new search endpoint is needed.

## 10. Edit baseline, dirty state, PATCH and void

### Draft and serialization

**Proposed:** store the validated raw Detail baseline separately from editable
strings/row keys. Track user touch for UX, but compute actual outgoing changes by
normalized value comparison. A pristine field is omitted even if its legacy value
would fail current new-write validation. Rendering does not mutate the baseline.
Never initialize form with all-new defaults or spread the Detail object into PATCH.

Compare amount by exact units; direction by enum; currency by the visibly committed
uppercase input. Compare allocation sets as Category UUID → exact units maps,
independent of UI/server order; row IDs, user interaction order and numeric spelling
do not make a change. Reject duplicate Categories before map comparison. Compare
nullable text using accepted normalization when the user edits it; absent versus
null is tracked at serialization. Touch then revert should create no request if
the resulting normalized fields equal baseline. Cosmetic row reordering is not
a classification edit.

| Draft change | PATCH behavior |
|---|---|
| No normalized change | “No changes to save”; no empty PATCH |
| Metadata only | Only changed fields; omit allocations, amount/direction/currency |
| Kind only | Kind only, provided matrix valid; allocations may be omitted and backend revalidates them |
| Amount, direction or currency actually differs from baseline | Changed scalars **and the complete explicitly reviewed final allocations**, including `[]` for zero |
| Allocation content changes | Full final array, never just altered rows; unchanged parent fields omitted |
| Nullable value cleared | Explicit null for occurred_at, merchant/source, payment_method_id or notes |
| Required value blank/null | Local error; never serialize null for required fields/allocations |
| Equal amount spellings / reordered equal set | Omit; equality is exact, not JS string or float equality |
| Existing noncatalog currency / long legacy text untouched | Preserve by omission; any supplied new value must meet current rules |

New/changed rows get server-owned manual provenance; equal Category/amount pairs
retain stored provenance even in a full replacement. Client sends only UUID/amount.
Client cannot promise what hidden provenance says or reset it using guessed fields.
Within one unsaved draft, removing then restoring an exact original pair has not
removed it server-side; identity/provenance is still determined by locked state.

### Concurrent edits

**Required limitation:** there is no version/ETag/If-Match or optimistic stale-edit
protection. `updated_at` is informative, not a precondition. Same-field writes may
overwrite; full allocation replacement is last valid serialized set, not row merge.

**Proposed:** fresh GET on Edit entry; keep the baseline stable while dirty. Do not
poll or refetch into the form on focus. Offer “Load latest saved version,” warning
that it replaces unsaved edits, and keep a short edit help note: “Changes from
another tab may be overwritten.” Do not claim that a pre-save GET would close the
race. Minimal PATCH reduces accidental overwrite of untouched fields but cannot
eliminate lost updates. A waiting request can be compared against newer locked
financial values and receive 422 even if the client thought a field unchanged;
preserve its draft, offer latest-version review, and require another deliberate save.

On `transaction_state_conflict`, load detail separately for review without silently
replacing draft text. Correct the complete set explicitly when representable; if
GET itself returns state conflict, show the fixed needs-attention state and do not
invent repair. A `transaction_voided` response disables edit and offers reload
read-only detail. Never turn these into automatic resubmissions or status PATCH.

### Void confirmation

**Proposed:** native dialog with heading “Void this transaction?” and text:
“This keeps the transaction in your history and marks it voided. You cannot restore
it through this app.” Cancel is initially focused; separate Void transaction button
is explicit. Escape/cancel returns focus to the triggering button. Confirm latches
once and calls the dedicated bodyless endpoint. Do not call it Delete or present
an Undo action. Voided Detail retains all fields/allocations and is read-only.

Repeated void is backend-stable, but the client still does not automatically replay
it. On uncertain void, keep the transaction ID, GET latest detail explicitly; if
confirmed, show a fresh confirmation before another deliberate void. On uncertain
PATCH, similarly GET latest and let the user review/reapply changes. Matching
fields or timestamps can inform review but are not an idempotency receipt.

## 11. Failure handling and uncertain create outcomes

### Uncertain POST is its own state

**Required:** a timeout, cancellation, lost response, malformed success or 500/503
may follow commit. Aborting fetch does not roll back a worker. A request/correlation
ID, matching values or a later audit event is not an idempotency token. Never
automatically retry POST after refresh, reconnect, mount, focus, Strict Mode, navigation
or a generic error handler. No queue/service-worker retry/background sync.

**Proposed state model:** editing → submitting → succeeded, definite-rejection or
uncertain. Local validation/preflight failures before invoking `request` stay in
editing. Once invoked, the existing client does not expose reliable dispatch
evidence; conservatively treat unavailable/contract/cancelled outcomes as uncertain,
even if some actually happened during credential acquisition. That false-positive
warning is preferable to claiming no write. A validated current-owner expected
4xx rejection may be handled as a rejection; raw/unparseable intermediary errors
are not proof. 500 and all 503 create outcomes remain uncertain.

After a lost create result show, in current authorized scope:

> Saving may have succeeded, but we could not confirm it. Do not save again yet.
> Check your transaction history. A matching entry is not proof that this attempt
> created it.

Actions: **View history**, **Resume draft**, **Discard draft**, and a separate
**Save as another transaction**. That last action opens confirmation: “This may
create a duplicate. Save this draft as another transaction?” The default focus is
Cancel; the user must deliberately confirm a new attempt. Its success clears the
draft but cannot prove the original attempt failed. Do not automatically mark a
history candidate as the result or delete/void it as duplicate cleanup.

Preserve the submitted draft and uncertainty flag in memory across same-account
client navigation, ordinary token rotation and safe temporary hiding (§12). While
submitting, prevent another form attempt. If session/credential cancellation
invalidates a pending mutation, mark uncertainty before the old response can
publish. A stale account's result must neither toast nor navigate the new account.
After logout/reload the draft may be gone; do not promise a durable recovery queue.

**Required CONTROL boundary:** opening basic history, paging, refreshing it, opening
a candidate Detail and returning to the form must preserve that exact uncertain
create draft/flag while account/ledger ownership remains valid. These are read
actions, never implicit discard, adoption of a matching row or POST replay. Only
deliberate discard, a validated success for the exact current save attempt or the
private-state invalidation rules may clear it. Matching amount/date/merchant or an
apparently unique candidate is never proof that the uncertain attempt created it.

### Error mapping

Map allowlisted status/code to local fixed text. Never render arbitrary backend
message, details, caught exception, stack, body or Zod issue containing values.
Current public errors have empty details; do not promise server field paths.

| Result | Proposed recovery |
|---|---|
| 400 `invalid_request` | Fixed request/auth integration error; no token loop; preserve draft when scope remains valid |
| 401 `authentication_required` / `invalid_token` | Hide protected results, lock draft; show session verification required. Existing generic request does not refresh/replay. Offer existing Sign out/Sign in flow, explicitly warning it clears the draft; coordinator's bootstrap-only retry remains unchanged. |
| 403 `insufficient_ledger_role` | “You do not have permission to save changes in this ledger”; switch mutation UI read-only, preserve same-scope draft for deliberate discard/review; no inferred owner elevation or sign-out loop |
| 404 `not_found` | “This transaction or a selected reference is unavailable, or access changed”; no foreign/existence diagnosis. Reload authorized detail/lookups explicitly; never identify which foreign ID exists. Ledger-level inability hides/purges its private workspace. |
| 409 `transaction_voided` | Stop edit, offer current read-only detail; keep rejected draft only until deliberate discard/navigation policy resolves it |
| 409 `transaction_state_conflict` | Explain stored allocations/state need review; explicit full-set correction if readable; no automatic balancing |
| 409 `allocation_state_conflict` | Selected classification state cannot be used; refresh Categories, keep rows; no fallback repair |
| 422 `allocation_total_mismatch` | Focus/associate Allocation section; show exact locally calculated balance if valid; preserve all row text |
| 422 `allocation_category_ineligible` | Refresh lookup, mark known inactive/incompatible choices; generic section message if exact row cannot be identified; never guess from UUID order |
| 422 `payment_method_ineligible` | Keep selection marked unavailable; choose active/null explicitly; no silent Cash/null replacement |
| 422 `validation_error` | Safe form summary; run local checks for specific errors, otherwise ask review of fields/references/latest version. Do not falsely identify currency/one field from an empty error detail. |
| 413 `request_body_too_large` / 415 `unsupported_media_type` | Safe size/integration message; preserve draft; no identical retry loop |
| GET 500/503/network/contract | Fixed read error, explicit retry; 503 honors bounded Retry-After cooldown from existing client |
| Mutation 500/503/network/contract | Uncertain create, or uncertain edit/void with explicit GET review; Retry-After never authorizes replay |
| Read cancelled/stale | Ignore stale publication, cancel owned spinner; current scope may start an explicit read; no old error toast |
| Mutation cancelled/stale | Suppress stale UI; preserve uncertain flag only in still-owned safe draft, or purge on scope loss; never interpret cancellation as rollback |

Use `category_unavailable`, `payment_method_unavailable`, `authorization_unavailable`,
`transaction_unavailable` and existing identity/provisioning codes only as verified
safe error classifications. Lookup failures do not become payment/category facts.
Unknown codes/statuses retain generic handling. A resource 401 is **not** currently
handled by `session.ts` as a bootstrap refresh; this design does not assume otherwise.

## 12. Session, tenancy and private draft lifetime

**Required reuse:** one root coordinator and provider adapter; every resource call
uses `useAuth().request({path, method, json, schema, signal, cache: "no-store"})`.
Do not create a Supabase client in a feature, read SDK storage/JWTs, pass bearer
tokens in props, or let a feature choose role/user/headers. Fetches use the accepted
same-origin rewrite with cookies omitted and redirects rejected. All financial
resource successes/errors are no-store. No private server rendering, Next server
actions fetching user data, shared cache, persisted MeResponse or service worker.

**Proposed workspace ownership:** one narrow `TransactionWorkspace` under the root
AuthProvider owns the selected membership, lookup dictionaries, displayed page,
cursor stack and at most one draft. It does not store credentials. Key private
content by backend `/me.user.id`, selected ledger UUID and a local workspace
revision. Those keys isolate UI memory; backend membership remains authority.

The current coordinator already has a synchronous `subscribe` method but AuthContext
does not expose it. **Proposed small additive bridge:** expose a cleanup-only
subscription to its existing state snapshots through AuthProvider for this workspace.
It must bind/unbind with the same coordinator lifetime and immediately observe the
current snapshot. This observes every logout/identity transition, including a state
React might batch past; it exposes no credential/principal/SDK storage. No second
coordinator, token revision API, custom refresh or public auth event bus is needed.
This addition is a design choice requiring approval and dedicated regression proof.

**Required CONTROL ordering:** private-state invalidation is synchronous and must
finish before any cross-account render, request-result publication or navigation.
The observer clears the old account's draft/baseline, lookup dictionaries, selected
ledger, pages/cursors and operation state and invalidates old request owners before
publishing the new account's private workspace. A passive React effect after a
render is insufficient; never render the new account with an old private snapshot
and then clean it up. Memory-only retention during same-account verification does
not relax this rule. Test this ordering even when React batches intermediate states.

| Lifecycle event | Draft and data policy |
|---|---|
| Same-session usable token rotation | Keep rendered form/draft and baseline; API owns revision cancellation; cancelled mutation becomes uncertain, never replayed |
| Temporary provider outage while usable credential remains | Existing coordinator retains authenticated shell; form stays; API failures preserve input |
| Initializing/bootstrapping/temporarily unavailable after an established scope | Immediately hide/inert private content, abort feature reads, advance workspace request revision; retain one **locked, invisible** draft only in this tab while session is not definitively lost |
| Successful fresh `/me` with same local user and selected membership | Unlock preserved draft; fetch fresh lookups/read data; do not reinitialize dirty form or replay an uncertain save; role can now make it read-only |
| Successful `/me` for another user or missing selected membership | Purge old draft, baseline, selections, dictionaries, pages/cursors and operation state before rendering new private content |
| `unauthenticated`, explicit sign-in/account replacement, terminal auth/config/storage error, provisioning conflict | Purge private memory immediately through the lifecycle observer, independent of React render timing; no automatic restoration of old draft |
| Explicit local sign-out | Clear workspace before invoking existing signOut; no draft dialog can delay security clearing; warn beside sign-out when unsaved work exists |
| Cross-tab sign-out/provider loss | Existing barrier/provider observations drive the same purge; no financial draft is broadcast to other tabs |
| Visibility/pageshow restoration | Existing coordinator reboots verification; hide previous content, retain locked draft only under above rules, revalidate ownership before any reveal |
| Confirmed ledger switch/discard or validated save | Clear relevant draft; ledger switch clears all resource state; save uses current-owner returned Detail |
| Reload/tab close/process eviction | No recovery guarantee; memory-only draft ends; native leave warning is best effort |

Do not cache auth states to continue displaying private content during unavailability.
Locked draft retention is not authorization to view or send it. A failed permission
check must not become an infinite rebootstrap/repair loop. Shared-membership roles
are supported in presentation without adding membership administration.

Requests have AbortControllers for page/ledger changes, superseding detail loads and
unmount. Cancellation is resource cleanup, not the only stale-work defense. Capture
workspace revision, selected scope, operation sequence and relevant page/draft
revision. Recheck all before setting data/error/loading state, replacing draft,
toasting or navigation; after awaited request fulfillment compare against the
current auth snapshot/scope, not just the closure captured on submit. Same-ledger
out-of-order page responses must not overwrite newer results. Save attempts are
never effects; one user intent owns one call and latch.

Navigation intent also gates late redirects: leaving a submitting form must not
let its eventual response pull the user away from history. The workspace retains
the pending attempt independently of the form. A validated current-scope success
can clear that exact draft without redirecting; losing/cancelling delivery marks it
uncertain. An explicit discard while a save is in flight warns that saving may
still complete; it clears local work only and never promises server cancellation.

React server pages/layouts render generic shells only, each private route dynamic
for nonce compatibility. Client workspace controls all financial rendering and
draft logic. Avoid private page titles/OpenGraph/metadata, RSC props or hydration
payloads. Extend the existing CSP matcher explicitly to the new route family;
verify nonces on direct load, navigation and error/loading presentations. Do not
broaden provider destinations or enable production unsafe-eval for form validation.

## 13. Proposed component/API boundaries

This is a concrete boundary map, not ordered implementation tasks. File names are
proposals; no files in this table have been created or changed by this assignment.

| Existing / proposed path under `frontend/` | Responsibility and reach |
|---|---|
| Reuse/extend `app/auth-provider.tsx` | Existing state/request facade plus narrow synchronous cleanup subscription; coordinator ownership/SDK policy unchanged |
| Reuse/extend `app/auth-view.tsx` | Reuse existing auth/recovery/sign-out rendering; allow protected children/home actions without duplicating auth screens |
| Reuse/extend `app/layout.tsx`, `app/page.tsx` | Mount one in-memory workspace below AuthProvider; home actions/ledger choice; no SSR private values |
| Proposed `app/transactions/layout.tsx`, `page.tsx`, `new/page.tsx`, `[id]/page.tsx`, `[id]/edit/page.tsx` | Thin dynamic shells routing to client history/detail/form; protected route loading/error UI shares fixed messages |
| Proposed `features/transactions/workspace.tsx` | Small context for scope, one draft, lookup data, pagination and lifetime cleanup; no global store dependency or generic cache engine |
| Proposed `features/transactions/contracts.ts` | Zod strict read DTOs for Transactions/Categories/PaymentMethods; distinct new-write validation; Zod jitless preserved |
| Proposed `features/transactions/api.ts` | Narrow list/detail/create/patch/void and two list helpers over injected `useAuth().request`; UUID paths, basic `status=all`/`limit=50`/cursor list query, accepted lookup status, no-store, AbortSignal; no headers/retry/SDK access or unused advanced-filter machinery |
| Proposed `features/transactions/money.ts` | Bounded draft parse, exact units, canonical wire/display and balance; no reporting/FX/tax semantics |
| Proposed `features/transactions/draft.ts` | Baseline/editable values, normalization, dirty set comparison, complete create/minimal PATCH serializer; no persisted draft model |
| Proposed `features/transactions/transaction-form.tsx` | Shared create/edit form with installed React Hook Form; progressive fields, validation summary, submit latch and result states |
| Proposed `features/transactions/allocation-editor.tsx` | Single/Split rows and exact balance; explicit fallback action and historical retention |
| Proposed `features/transactions/reference-selectors.tsx` | Native Category/PaymentMethod selects over actual scoped dictionaries; no management UI |
| Proposed `features/transactions/history.tsx`, `detail.tsx` | Shared basic summary cards/table, refresh/cursors, actual Detail and legacy annotations; PEI-026 extends these components/client rather than replacing them; no filter-control component in PEI-025 |
| Proposed `features/transactions/confirm-dialog.tsx` | Small native dialog reused only for void/discard/uncertain resend; named actions/focus behavior, no generic modal framework |
| Reuse/extend `lib/api.ts` | Extend fixed safe status/code allowlist for resource errors; preserve path/auth/serialization/privacy/no-replay contract |
| Reuse/extend `proxy.ts` | Explicit new financial page matcher with existing nonce CSP; no new config/env/dependency |
| Existing tests and proposed transaction tests | Vitest under `tests/unit/`; Playwright mocked flows under `tests/e2e/`, real flows under `tests/backend/`; backend-owned browser fixture/runner extension only for acceptance |

React Hook Form is already used for login. Keep string fields and local row keys;
use explicit parsing/validation with installed Zod, without adding a resolver
package, schema generator, decimal package, query cache, state framework, UI kit or
generic form engine. Do not key/remount the whole form on each auth state object,
credential rotation or lookup refresh. Do not unregister hidden advanced values.

`lib/api.ts` currently keeps only auth/provisioning codes; the proposed safe list
adds the exact 403/409/413/415/422/503 resource codes described above. It still
discards raw messages/details. Existing request cache only forces `/me`; each new
helper must explicitly request no-store. Mutations validate the full returned
Detail before success. JSON serialization handles strings, never BigInt directly.
The response UUID is used for navigation only in the current operation scope.

## 14. Security, accessibility and responsive requirements

### Threat model and mitigations

| Threat | Required mitigation / proposed proof |
|---|---|
| XSS in notes, merchant/source, Category, payment or ledger names | React escaped text only; no `dangerouslySetInnerHTML`, Markdown HTML, auto-linked arbitrary URLs or eval. Hostile labels remain inert in component/browser tests. Preserve nonce CSP on every new route. |
| Unsafe server/validation error rendering | Fixed local allowlisted copy; discard raw details/Zod payloads/exception causes. Exercise malicious/malformed success and error bodies without DOM/log disclosure. |
| Bearer or provider credential disclosure | Feature uses only root request facade. No credential props, URL/header overrides, logs or duplicated SDK storage. Existing ADR-0004 XSS risk remains; no HttpOnly claim. |
| CSRF/proxy misconceptions | Backend uses explicit bearer, browser fetch omits cookies and rejects redirects, rewrite adds no identity. Do not introduce cookie authorization/server actions or a CORS workaround. If auth changes, a separate CSRF design is required. |
| Cross-account/ledger stale UI or writes | Synchronously invalidate all old private state/request owners before cross-account rendering, then current-scope/sequence checks plus abort and fresh backend membership; test batched transitions and old success/error after B login. UI role hiding never grants authority. |
| Unauthorized references / ID tampering | Use scoped API, strict UUIDs, no global metadata lookup. Backend 404 privacy retained; test foreign transaction/Category/method, viewer and revoked access. |
| Private caching/storage/history | no-store calls/responses; neutral SSR/dynamic nonce pages; memory-only drafts; no query/hash/history-state financial payloads, analytics, service worker or browser cache persistence by app. BFCache restoration hides/revalidates through existing coordinator. |
| API query disclosure / cursor-as-authority | CONTROL permits exact PEI-024 query parameters only on authenticated same-origin API requests. Keep financial filter values/cursors out of browser navigation URLs/history, analytics, logs and diagnostics. Cursors are private navigation data only; no-store and backend ledger authorization always apply. PEI-025 uses basic pagination; filter controls remain PEI-026. |
| Duplicate create through retry/double action | Immediate latch, no effect-based mutation or automatic retry; uncertain-outcome state and deliberate resend. Lost-ack real-backend test proves only one create before explicit new intent. |
| Sensitive diagnostics/test artifacts | No raw request/response/URL/console/DOM dumps, sensitive test names, financial values or tokens in logs. Privacy controls inspect success and deliberate failure/teardown paths (§15). |
| Free-text secrets | Do not request PAN/CVV/SSN or full account identifiers; short explanatory help by Notes. Safe card metadata only. No universal DLP claim; arbitrary text can still encode secrets. |
| Stale edit / concurrent revocation | Explain lack of optimistic version and authorization-in-flight revocation guarantee; backend next-request membership applies. No version, atomic revoke or snapshot guarantees invented by UI. |

No new backend endpoint/resource, permission rule, storage bucket or infrastructure
is required. No user financial data is migrated, normalized or deleted by this
design. Browser compromise/provider compromise and malicious host administrators
remain outside accepted guarantees. TLS/deployment validation is not claimed.

### Responsive and accessibility specification

**Proposed acceptance sizes:** 360px phone, 768px tablet and 1440px desktop; also
320px width/reflow and 200% zoom. Existing Pixel 7/Desktop Chrome projects remain
the mandatory automated base, with explicit viewport cases for tablet/reflow.

- Phone: one column, full-width amount and selects, allocation rows stacked as
  Category then Amount/Remove. No sideways form scrolling. Primary Save after
  the fields in normal flow; an optional sticky duplication is unnecessary.
  The on-screen decimal keyboard must not cover the only submit/error control.
- Tablet: same logical order with roomier rows, optionally paired amount/currency
  and direction/kind controls. Desktop form remains a readable ~48rem maximum;
  use width for allocation rows, not unrelated panels or a dashboard.
- History: cards below tablet/table threshold, semantic table at wider widths.
  One accessible instance per view; hidden duplicates must not remain tabbable or
  have duplicate IDs. Long names/notes wrap; exact amounts are never ellipsized.
- Every input/select/textarea has a persistent label; groups use fieldset/legend.
  Row-specific accessible names include position and action (“Remove allocation
  2”), never icon-only meaning. Native radios/selects/buttons, no custom combobox
  library. Touch targets at least 44×44 CSS px; visible focus rings and sufficient
  contrast; non-color labels for Inactive, Voided, Remaining and Over allocated.
- `aria-invalid` and `aria-describedby` tie messages to fields. Failed submit
  focuses a summary with links to affected fields; the first error can then be
  reached without losing typed input. Advanced errors expand their section.
  Background lookup updates do not steal focus/reset selection/caret.
- Balance display updates visually as users type. Use one polite live region
  announced on amount blur, row add/remove, Unclassified action and submit, not
  each digit. Announce “Remaining …,” “Over allocated by …,” or “Balanced,” plus
  currency. Invalid row text announces that balance cannot yet be computed.
- After row deletion focus the next row's Category, otherwise previous row or
  Add split. Save success focuses Detail heading/status; read/route load focuses
  the new page heading once. Recoverable inline errors preserve current field
  focus until user submits or chooses a recovery action.
- Native modal dialog has accessible name/description, focus contained while
  open, background inert, Escape/cancel, return focus and initially focused Cancel.
  Pending confirmation prevents double send; dismissal/cancellation never claims
  server rollback. Test keyboard and real browser dialog behavior, not just jsdom.
- Respect reduced motion; no essential animation, flashing toast, auto-dismissed
  error or color-only status. Screen-reader check with VoiceOver or equivalent
  complements DOM-role tests; automated role tests alone are not certification.

Use existing Tailwind/control conventions. No new visual branding, UI dependency,
navigation sidebar system or speculative global component library.

## 15. Proposed testing and measurable acceptance

**Required:** repository UI work is incomplete without relevant Playwright flows
and mobile/desktop checks. Tests below are future acceptance requirements if this
design is approved. **No implementation validation was run for this document.**

### Unit — mandatory Vitest

| Area | Required examples/results |
|---|---|
| Money parser/formatter | Every grammar class in §6, zero/max/one-unit over, `0.0001`, four-place trailing zeros, 15-digit integers beyond Number safe range; canonical round trip loses no unit |
| Arithmetic | `0.1000 + 0.2000 = 0.3000`; 100-row exact sums; positive/zero/negative remainder, maximum totals, no rounding; string-only JSON |
| Allocation policy | Duplicate Category rejection, scope matrix, no implicit fallback, explicit full/remainder assignment, existing fallback increment, row-100 boundary, zero-clearing intent, invalid-row incomplete balance |
| Legacy/inactive | Exact inactive pair retention, changed amount rejection, failed/missing lookup distinct from Unclassified, protected identity properties, no truncation of >100 read rows |
| Category recovery | Initial/refresh failure preserves the whole draft and blocks positive create/edit; successful current-scope list revalidates without resetting input or replaying POST; zero/empty and legacy void exceptions stay explicit |
| Date/timezone | Required `/me` timezone; ledger versus device date around midnight, browser zone failure gives blank/manual date without guessing, missing timezone remains bootstrap failure, draft date does not reset, business date stays independent of optional microsecond instant |
| Dirty/PATCH | Metadata omission, clear→null, zero→`[]`, no empty PATCH, equivalent money/reorder no-op, amount/direction/currency full-set requirement, untouched legacy strings/currency omitted, microseconds untouched |
| Errors and ownership | All safe codes/generic fallback, no raw payload; create uncertainty for timeout/500/503/contract/cancellation; no automatic replay; stale request sequence suppressed |
| Basic history/query privacy | Fixed status/limit and opaque cursor only for PEI-025 list requests; no unknown/duplicate query keys; in-memory page stack/reset, no financial values/cursors in browser URLs/history or diagnostics; no filter controls/state |

Assertions check independently expected values/behavior, not implementation
structure. No need for a property-test dependency or duplicated backend financial
service logic. Validate fallback/name properties against contract fixtures; do not
copy default Category UUIDs into production.

### Component — mandatory Vitest + Testing Library

Create expense/income, all legal kinds, optional advanced fields, single/split,
100 rows, explicit zero, over/under-allocation, unknown classification, inactive
references, no methods and Cash/card/no-method selection. Verify failed validation
preserves typed values/caret, error associations, disclosure, role labels, dialog
focus intent, no duplicate submit, and untouched historical metadata preservation.
History/detail fixtures must differ: summary lacks notes/allocations and cannot
produce category chips. Cover basic empty/error/history refresh/pagination,
read-only viewer, voided and deficient legacy Detail, and lookup partial failures.
Assert Category failure preserves row text/IDs/baseline and blocks positive saves;
successful Retry revalidates without replacing the draft. Assert no advanced history
filter controls are rendered. Their controls and filter-result UX tests are PEI-026.

Synchronous lifecycle tests must cover every intermediate logout/authenticate event,
not just final rendered auth state; hide locked draft and reveal only after the
same-account/membership verification. Account/ledger change, failed cleanup, stale
GET/error/mutation and draft resumption must not expose another scope. Observe that
private-state clearing completes before the first cross-account render, including
batched transition cases. Distinguish
ordinary usable token refresh from visibility restoration/definitive session loss.

### Integration — mandatory actual contracts and PostgreSQL boundaries

Reuse the installed SDK/mock-provider HTTP setup and accepted same-origin Next
rewrite. Extend resource-specific browser acceptance with a pytest-owned guarded
fresh PostgreSQL database, actual FastAPI, locally signed JWTs and mocked JWKS;
do not replace identity dependencies or inject `LedgerAccess` on acceptance paths.
Add synthetic owned Categories/methods/history through accepted fixture ownership.
No production backend changes are implied by test fixture/runner extension.

Acceptance must prove:

1. All five Transaction operations plus Category/PaymentMethod lists through the
   real proxy, real DTOs and no-store; exact money and persisted allocations agree.
2. Owner and editor mutations/read; viewer reads but real API rejects mutations,
   even when UI role metadata is tampered. A/B ledger paths, foreign Transaction
   item IDs and selected Category/method IDs deny without private existence detail.
3. Same-token role change/revocation affects the next operation. Complete financial
   state remains unchanged on definitive denied mutations; inherited tests are
   not a substitute for this feature's actual browser/request wiring.
4. Stale account/page/detail success and error delivery are gated deterministically;
   cancellation alone is not the assertion. No token/private data remains visible
   after logout/account switch or in neutral server HTML/RSC.
5. A real create commits, then test transport drops/delays/corrupts its response.
   UI reports uncertainty; independent observer counts exactly one operation
   before deliberate resend. Inspecting/paging/refreshing history and candidate
   Detail preserves the exact uncertain draft/flag and creates none; a second
   deliberate confirmed submission may create a second distinct record. Matching financial
   fields are never used as operation identity or cleanup ownership.
6. Real metadata-only PATCH omits allocations and preserves server provenance;
   whole-set changes preserve unchanged pairs. Inactive retention, zero empty set,
   legacy deficient repair/void and concurrent void/stale financial PATCH errors
   reach the UI with the documented safe recovery. Do not introduce ETag semantics.
7. Basic history uses only its allowlisted API pagination parameters through the
   real proxy, with opaque private cursors and no-store. Browser navigation URLs,
   browser history/history state, analytics/logs/diagnostics contain no cursor or
   financial filter values. Advanced filter-control acceptance remains PEI-026;
   existing backend filter/cursor contract regressions remain mandatory and unchanged.

Uncertain-commit fixtures require the accepted transaction test owner rules:
operation-specific generated keys and acknowledged commit plus independent
observation, never matching merchant/amount or response ID alone. Intentionally
ambiguous commit controls belong in an exclusively owned disposable database;
ambiguity does not grant row cleanup rights. Release gates, join workers and
remove hooks/listeners before exact cleanup; preserve unrelated resources.

### Browser — mandatory production build

Mocked-provider/mocked-resource tests are fast UI evidence, explicitly labeled
**mocked**. Required real-backend acceptance is a separate suite and cannot be
replaced by them. Both use the production Next build/nonce CSP and installed SDK.

Mandatory desktop and mobile journey: existing-account login → choose current
ledger → create manual purchase → history → detail → metadata edit → split edit
→ void → read preserved voided detail/history. Additional mandatory cases:

- Income and compatible kinds; exact four-place/maximum-value input, including
  browser numeric-keyboard behavior without Number conversion.
- Explicit full/remainder Unclassified, over-allocation, zero→empty and direction
  changes retaining incompatible row text until deliberate correction.
- Active Cash fixture, card fixture, no method and zero-method ledger; optional
  Cash is not automatically created. Inactive Category/method history still reads.
- More than 50 seeded records for basic cursor continuation/Previous/Newest;
  refresh and ledger changes reset cursor. Voided records and transfers remain
  visible under fixed `status=all`. No Category inference in Summary, filter
  controls or cross-page snapshot promise. PEI-026 owns advanced filtering acceptance.
- Viewer read-only UI and direct API denial; editor/owner successful save. Account
  switch/two tabs/logout/refresh/expiry/storage cleanup and stale response cases.
- Definite validation rejection, network read recovery, expired session, uncertain
  create after real commit, no duplicate request on double tap/Enter or token refresh.
- Category initial/refresh failure retains all typed input; positive Save remains
  blocked until successful classification validation. History/Detail inspection
  preserves an uncertain create draft and flag across return, without replay.
- Verified ledger timezone default versus device timezone near midnight; unsupported
  browser zone shows explicit manual-date fallback and never fabricates a timestamp.
- Keyboard-only flow, focus after errors/row operations/dialogs, 320px/200% reflow,
  768px tablet, long strings, reduced motion, visible desktop/mobile controls;
  manual screen-reader and mobile keyboard review records limits honestly.

Existing configured browser projects are Chromium only. Firefox/WebKit and real
device testing are desirable follow-ups, not falsely claimed by mobile emulation.
Hosted nonproduction Supabase validation remains a separately supplied-account
environment check: it is not normal CI, not established by mocked JWKS, and not
permission to use private real financial data. Its inherited outstanding status
must remain explicit; no production-deployment certification from PEI-025.

### Diagnostics and acceptance gates

**Required privacy policy:** synthetic financial/profile/card fixtures only, with
recognizable private sentinels. No real receipts/accounts/tokens in repository or
normal CI. Retain safe counts/classifications/source locations, not body values,
query URLs, SQL, DOM, cookies, storage snapshots or bearer tokens.

Preserve existing Playwright trace/video/screenshots/HAR/storage-state/HTML-report
disablement, safe reporter and `preserveOutput: "never"`. Authenticated screenshots
are private artifacts even with synthetic fixtures; do not quietly enable them
for visual acceptance. Perform responsive visual inspection in the running
synthetic browser and retain only a sanitized checklist. If CONTROL requires a
retained screenshot, obtain a separate explicit privacy-policy amendment defining
a fully redacted capture; screenshots are not an exception inferred from this brief.
This resolves the requested screenshot safety concern by retaining none under
the accepted PEI-015 boundary.

JUnit, when generated for backend/parent controls, must use harmless case IDs and
fixed failure descriptions. Captured native logs/JUnit/output live only in
owner-only test temporary storage and are scanned for fixture money, names,
IDs, notes, last-four, tokens, cursor/URL and database sentinels; delete in finally
on pass, failure, callback failure, teardown failure and interruption. A scanner
failure cannot print the needles. Browser runner diagnostics stay payload-free;
do not add a raw JUnit/HTML reporter bypass. Test privacy boundary failures must
actually fail child tests while the parent verifies no disclosure and no artifact
retention. Do not suppress failed status to make diagnostics look safe.

Future PEI-025 acceptance requires installed lint/strict-type/unit/build gates
(`make check-frontend`), relevant ordinary Playwright suites, real authenticated
PostgreSQL-backed resource browser acceptance, existing PEI-015 explicit browser
regression and complete backend regression as **separate** guarded invocations.
The accepted runner's `backend/tests/frontend_session_e2e.py` must remain separately
invoked from the directory suite; pinned pytest does not combine their coverage
as a reader might expect. No skips/xfails substitute for unavailable PostgreSQL,
browser or required configuration. Missing prerequisites block implementation
acceptance, not this design delivery. Test/build commands are criteria, not an
execution sequence or implementation plan, and none was run here.

**Deferred to PEI-026:** advanced history filter controls and richer history-specific
acceptance. PEI-026 must extend the PEI-025 history/client/pagination and preserve
its journey, authorization and privacy regressions. Do not implement or test those
future controls as a condition of PEI-025 acceptance; existing PEI-024 backend
filter tests still run as predecessor regression.

**Other deferred acceptance:** capture/evidence, itemization, claims/refund linking,
paired transfers, recurrence, banks, reports, audit/management UI, offline drafts,
cross-browser certification and live-provider/deployment certification outside
the scoped environment checks. No PEI-026+ implementation acceptance is asserted.

## 16. Review status, limitations and exact change boundary

This existing document is the only revised file. It records CONTROL's rulings and
the complete revised UI design, not tasks, estimates, an implementation sequence,
test code or final design/implementation approval. The accepted HEAD/branch is
unchanged; the final worktree status remains this single untracked Markdown file.
Repository scope/whitespace/link inspection only is
appropriate here; runtime/build/browser/database validation remains unexecuted.

CONTROL has resolved the history/PEI-026 scope and API-query privacy questions.
The accepted `/me` IANA ledger timezone is verified, with a transparent browser
fallback specified. Category recovery, synchronous private-state invalidation,
memory-only uncertain drafts and basic-history acceptance are explicit throughout.
Decisions 1–16 below reflect those rulings. No unresolved design question or
authority conflict remains; final approval of this revised design and separate
implementation authorization are still pending. No environment blocker prevents
design. Proposed frontend changes remain visible: route CSP coverage, resource
error allowlist/no-store callers, ledger selection and draft-lifecycle observation.

Residual limits to carry into review: memory drafts can be lost on reload/eviction/
sign-out; duplicate creation remains possible after deliberate uncertain resend;
concurrent edits can overwrite; cursors are not snapshots; lookup labels are current
metadata; no new PaymentMethod creation UI; generic 401 cannot transparently replay
work; SDK persistence remains exposed to same-origin XSS; no hosted-provider/device
or current dependency-audit assurance is added by reading previous evidence.

## 17. Decisions 1–16 reconciled for final PEI CONTROL approval

CONTROL has conditionally approved the architecture and primary UX; the explicit
rulings in §1 are **Required**, not reopened choices. All sixteen decisions below
have been reconciled to those rulings. “Approval required” refers to final review
of the revised detailed design, not a request to reapprove settled scope/privacy
constraints or permission to implement. Alternatives explain tradeoffs only.

1. **Navigation and create/edit presentation.** Recommend shared dedicated pages
   `/transactions`, `/transactions/new`, `/transactions/[id]` and `/edit`, with
   one in-memory draft owner. Alternatives: modal or desktop drawer/mobile page.
   Rationale: split rows and mobile keyboard/focus need space; same component avoids
   divergent flows. Compatible with shared responsive routes allowed by V1 and
   existing APIs and CONTROL's required basic history/Detail/edit/void journey.
   Risk: new route CSP/guard and draft navigation work is necessary.
   **Approval required** for canonical routes and page-based presentation.

2. **Form layout/defaults.** Recommend visible Money out/Purchase, ledger currency
   and ledger-zone today for new drafts only, using the verified required IANA
   timezone from accepted `/me`; blank amount, labels, time and notes;
   no Category, null method; secondary fields disclosed as specified. Alternative:
   every field blank, or remembered classifications/methods. Rationale: few common
   clicks without inventing hidden facts. Compatible because all saved required
   values are explicit and server validated. Risks: user must review proposed
   direction/date/currency; explicit-offset time entry is less convenient. An
   unusable browser timezone leaves the date blank with explicit manual-entry help;
   missing `timezone` in a `/me.ledgers[]` entry remains a bootstrap failure. Business date and optional
   precise instant remain independent; neither is inferred from the other.
   **Approval required** for defaults, layout and exact-time input.

3. **Exact money.** Recommend BigInt ten-thousandths plus raw draft strings,
   four-place plain-code display and narrowly specified convenience normalization.
   Alternative: decimal library, or currency-specific localized formatting.
   Rationale: fixed-scale arithmetic needs no dependency and must exceed Number's
   range safely. Compatible with NUMERIC(19,4)/strict strings; no authoritative
   backend rule is replaced. Risks: dot-only entry/four-place display and BigInt
   browser support; ES2017 target requires constructor syntax. **Approval required**
   for representation, grammar and display policy.

4. **Allocation/Unclassified strategy.** Recommend explicit B, Single full-amount
   mode and Split with an action assigning the exact remainder. Alternatives:
   visible automatic remainder or create-only hybrid. Rationale: stable edits and
   transparent residual classification. Compatible with complete-set/zero/100-row
   API limits and actual protected ID. Risk: extra action and unsaved invalid
   balance until resolved; no silent rescaling. **Approval required** for policy,
   Single coupling and explicit zero clearing.

5. **Direction/kind changes.** Recommend independent explicit controls, preserve
   incompatible selections/input with errors until user resolves them. Alternative:
   confirmed combined Expense/Income presets; silent rewriting is rejected.
   Rationale: direction, kind and Category have distinct meanings. Compatible with
   accepted matrix and full allocation requirement. Risk: a direction change may
   require two deliberate corrections. **Approval required** for that interaction.

6. **Categories/inactive history.** Recommend active compatible new options,
   exact original inactive pair retention, current labels with unavailable states,
   honest legacy display and explicit full-set repair. Alternatives: forbid every
   inactive edit or silently migrate classifications. Rationale: preserve history
   without blocking unrelated valid edits. Compatible with PEI-020/023/024;
   backend revalidates omitted sets. **Required CONTROL recovery:** Category-load
   failure preserves the entire draft and blocks positive create/edit until lookup
   and classification validation recover; never synthesize a Category ID/fallback
   or replay a save on Retry. Risk: lookup outage delays positive metadata-only
   saves too; deficient legacy records can reject edits, and >100 rows require
   deliberate reduction for replacement. Zero/empty and dedicated void remain
   governed by their separate accepted contracts.
   **Approval required** for retention, fallback failure and repair presentation.

7. **PaymentMethod/Cash.** Recommend selecting existing active methods or null,
   with original inactive retention and Cash only when present. Alternatives:
   inline explicit creation or future manager link. Rationale: no management UI
   exists and entry can save without a method. Compatible with optional singleton
   Cash and immutable card identity. Risk: user cannot add a missing Cash/card
   through this ticket. **Approval required** for selection-only scope and labels.

8. **Basic history/Detail and deferred filters.** **Required CONTROL scope:** PEI-025
   delivers shared responsive summary cards/table, Detail, edit, void, refresh and
   basic 50-row cursor navigation, fixed `status=all`. All history filter controls
   and richer history-specific functionality are deferred to PEI-026, which must
   extend this implementation rather than replace it. Alternatives considered:
   move all history later (rejected by CONTROL's complete-workflow ruling), or
   N+1 detail enrichment (unnecessary). Rationale: complete save/recovery using
   accepted APIs without importing advanced history work. Compatible with approved
   same-origin API query privacy; no new scope ADR/clarification is outstanding.
   Risks: pages can repeat/omit records; labels are current; no totals/search.
   **Approval required** for the revised basic presentation/pagination details.

9. **PATCH dirty-state serialization.** Recommend raw baseline plus normalized
   comparisons, smallest changed scalars, omit unchanged allocations, full set on
   amount/direction/currency or allocation change, explicit null/[] only as intended.
   Alternative: always submit every field/set. Rationale: retain legacy text and
   hidden provenance, reduce accidental overwrite. Compatible with locked backend
   comparison, not a version check. Risk: stale edits still overwrite or reject.
   **Approval required** for serializer and latest-version recovery behavior.

10. **Session/draft lifecycle.** Recommend one tab-memory workspace, sole-membership
    default/multi-membership explicit selection, locked temporary retention and
    synchronous state-observer purge on loss/change. **Required CONTROL ordering:**
    invalidate old private state and request owners before any cross-account render,
    never in a later passive effect. Alternatives: discard on every
    temporary hide (simpler but poor mobile behavior), or persistent drafts (privacy
    decision required). Rationale: preserve input across recoverable outages without
    exposing another account. Compatible with one coordinator/SDK storage exception;
    no credentials exposed. Risks: additive AuthProvider subscription needs race
    tests; reload/sign-out loses drafts. **Approval required** for this narrow bridge
    and ledger selection/retention policy; no auth-policy rewrite is proposed.

11. **Uncertain POST UX.** Recommend distinct uncertainty and explicit “Save as
    another transaction” confirmation. **Required CONTROL behavior:** preserve the
    exact uncertain create draft/flag through same-scope history paging/refresh,
    candidate Detail and return; no automatic POST replay or matching-field proof.
    Alternatives:
    block resubmission entirely pending support, or new backend idempotency (deferred).
    Rationale: client cannot prove whether a timed-out POST committed. Compatible
    with non-idempotent create/no replay; field matches never establish success.
    Risk: deliberate resubmission can duplicate, conservative warnings can appear
    even when no request reached the server. **Approval required** for state/copy,
    deliberate resend and cancellation treatment.

12. **Mobile/accessibility.** Recommend native semantic controls, 44px targets,
    stacked mobile splits, responsive history, blur/action-based balance announcements,
    focus-managed native confirmation, reduced motion and explicit reflow checks.
    Alternatives: custom select/dialog kit or desktop-only table. Rationale: existing
    stack covers the need with less focus complexity. Compatible with repository
    accessibility requirements. Risk: screen-reader/native keyboard behavior needs
    real review; emulation does not certify devices. **Approval required** for
    layouts and measurable viewport/keyboard acceptance.

13. **Component/API architecture.** Recommend the narrow file map in §13, installed
    React Hook Form/Zod, existing request facade, resource safe codes/no-store and
    explicit new CSP route coverage. Alternatives: global query/state framework,
    generic form engine or SSR-auth architecture. Rationale: reuse working boundaries
    without new infrastructure. Compatible with existing proxy/client contracts.
    Shared basic history/Detail/client are the extension base for PEI-026; no filter
    controls, hidden filter drafts or speculative filter abstractions are added now.
    Risk: auth-view/provider integration and DTO read/write separation must preserve
    predecessor behavior. **Approval required** for concrete boundaries; no code or
    config change is authorized by this document alone.

14. **Security/privacy.** Recommend memory-only financial drafts, neutral SSR,
    escaped text, fixed errors and preserved screenshot/artifact restrictions.
    **Required CONTROL clarification:** exact PEI-024 allowlisted query parameters
    are approved on authenticated same-origin API requests only. No financial
    filter values/cursors in browser navigation URLs, browser history/history state,
    analytics, logs or diagnostics. Cursors are private navigation data, never
    authentication or authorization tokens; no-store and backend ledger authorization
    remain mandatory. Alternatives: durable drafts, retained visual
    artifacts or cookie/BFF auth need separate decisions. Rationale: protect sensitive
    data with the actual bearer architecture. Compatible with SECURITY/ADR-0004;
    §1 records the approved query-policy clarification, not an open question or
    expansion of PEI-025 filter UI scope. Risks: XSS can still reach SDK persistence;
    text is not universal DLP. **Approval required** for revised detailed controls;
    the settled query rule and required security constraints are preserved.

15. **Test/browser acceptance.** Recommend all four levels in §15, mandatory real
    JWT/PostgreSQL-backed desktop/mobile create→edit→void and commit-loss recovery,
    plus basic responsive history/Detail/pagination, predecessor/privacy regressions
    and manual accessibility inspection. Category recovery, verified timezone
    fallback, synchronous cross-account clearing and uncertain draft preservation
    are explicit acceptance cases. Advanced filter-control acceptance belongs to
    PEI-026; existing backend filter/cursor regressions still run unchanged.
    Alternative: mocked-only browser testing (insufficient) or full hosted-provider/
    cross-browser/device gate (larger separate environment scope). Rationale: UI
    mocks cannot prove authorization, proxy or commit uncertainty. Compatible with
    repository gates and existing installed tools. Risks: environment prerequisites
    block acceptance; live-provider remains separately outstanding. **Approval
    required** for the revised acceptance detail; CONTROL has settled scope/query
    policy. No test results are claimed here.

16. **Future-feature exclusions and ticket boundary.** Recommend excluding all
    capture/evidence/AI/items/claims/refund links/paired transfers/recurrence/banks/
    reports/merchant normalization/audit/account and PaymentMethod management/new
    APIs, persistent drafts, optimistic concurrency and idempotency infrastructure.
    **Required CONTROL boundary:** advanced history filters and richer history
    remain PEI-026, extending the shared PEI-025 history rather than replacing it.
    Alternative: separately authorize a follow-on ticket for a concrete need.
    Rationale: complete manual journal interaction without importing later domains.
    Compatible with accepted staged schemas/APIs. Risk: no UI workaround can supply
    missing future capabilities. The prior PEI-026 overlap is resolved by CONTROL;
    basic history/Detail/edit/void/pagination are PEI-025 requirements. **Approval
    required** for the revised design as bounded here; no PEI-026 work is started.

Stop here. Await PEI CONTROL review; do not begin planning, implementation or PEI-026+.
