# Redesign D4 — Receipts and PEI-055 Proposal Review Implementation Plan

> **For agentic workers:** Implement this plan task-by-task; checkbox steps track completion. One implementer, one independent supervisor review, including money/auth/privacy review for PEI-055.
> The Codex lead edits this checkout only; Claude supervises and is the only git writer. Replace commit steps with “stop and report the files changed”.

**Goal:** Deliver capture-first Receipts and editable, explicitly accepted/rejected proposals using the existing PEI-056 endpoints, with Unclassified allowed and no required item cleanup.

**Architecture:** Keep evidence upload, image ownership and polling in their existing controller. Extract the existing transaction form's controlled rendering for both manual entry and proposal review; a proposal-specific controller owns reads, corrections and reviewed actions. Reuse D2's native Sheet for the desktop glass panel and extend it through a phone-only magnetic-sheet wrapper.

**Tech Stack:** Next.js 16, React 19, Tailwind 4, TypeScript strict, installed React Hook Form/Zod, native Dialog/Pointer Events, existing CSS spring helpers, Vitest and Playwright. No dependency additions; GSAP is not installed.

**Spec:** `docs/superpowers/specs/2026-10-20-frontend-redesign-design.md` §§2–7, 9 item 4, 10; `IMPLEMENTATION_PLAN.md` PEI-055/056; ADR-0020/0023 and the shipped PEI-054 reason-code extension. Predecessor: `docs/superpowers/plans/2026-10-21-redesign-d3-reports-targets.md`; baseline `d8ef74a`, branch `codex/redesign-d4-receipts-review`.

## Global Constraints

- Inherit D2/D3 visual, typography, exact-money, accessibility, privacy, reduced-preference and behaviour-freeze constraints by reference. D4's expressly scoped additions are proposal reads/actions, shared form extraction, capture controls, status presentation and the phone gesture; manual entry and other screens retain their behaviour.
- **Feel principles:** Follow [diip3sh/feel](https://github.com/diip3sh/feel) (MIT) with our own code, no vendored runtime. Use existing `snappy {response: 0.32, dampingFraction: 0.86}` for panel entry/detent settling; retain `gentle {response: 0.5, dampingFraction: 1}` unchanged. Derive CSS timing from `springSettle`/`springLinear`, comment “derived from spring”; no fixed-duration movement, cubic-bezier or movement timers.
- **Scroll techniques used in D4:**
  - **sticky — used:** phone review header/close and Accept/Reject footer stay visible inside the sheet, with safe-area padding; only the middle form/receipt content scrolls. Focused fields remain above the footer/keyboard at 320px.
  - **scroll-linked — used:** extend D2/D3's phone large-title collapse to Receipts over the same first 72px of root scroll; same support/reduced-motion gates, no JS scroll listener. Unsupported/reduced motion retains the large title and hides the compact copy.
  - **scroll snap + horizontal scroll — not used:** no carousel in review; images use Previous/Next controls. Keep existing instruments untouched.
  - **scroll-triggered — not used:** no animated reveals. Existing IntersectionObserver image loading remains IO, not motion.
  - **parallax — not used:** receipt reading and correction require stationary content.
  - **magnetic stops — used:** phone peek/half/full sheet, spring settling and velocity-aware release as Task 4; no dragging the form or swipe-to-dismiss. Reduced motion disables dragging/animation; the size selector changes detents immediately.
- Money stays non-negative exact decimal strings, with direction separate. Reuse `parseDraftMoney`, `serializeCreate`/`validateDraft`, AllocationEditor and server validation; no new totals, float conversion, currency conversion or item reconciliation. ADR-0023's model never supplies money; the UI reads the normalized proposal, never calls a model or infers dates from receipt text.
- **Read-contract gap:** `backend/app/evidence/reads.py:32–46` list summaries omit both `status` and `pending_proposal_id`; detail at `:49–58` has both. Full list status chips cannot be implemented truthfully with one list request. No per-row hydration, all-page scan, invented statuses or backend work is authorized here. Question 1 gates this portion of Task 1 and final D4 acceptance; do not silently substitute partial coverage.
- **Review indicator decision:** use the spec's unnumbered leaf-soft dot on the Receipts nav item. Neither a total nor complete status data is available cheaply; even a status-bearing page would not establish a ledger-wide count. Treat the dot as a decorative review-entry cue (`aria-hidden`), not an assertion that pending work exists; accessible link name remains `Receipts`. No shell fetch/store, count or History readout is added.
- No backend/schema/migration/provider/config changes. New requests are only an explicitly opened proposal, explicit accept/reject, and bounded recovery reads; reuse existing reference reads and authenticated image download. No proposal PATCH/autosave or manual transaction POST for acceptance.
- Preserve cancellation, scope epochs, stale-result rejection, no-store, sanitized errors, upload uncertainty, cooldowns and blob revocation. Drafts/submitted bodies stay in memory only; purge on session/ledger loss. User corrections never get replaced by polling, reference refresh or another model result.
- Existing names/roles/assertions are frozen except **Listed changes**; tests are otherwise additive. Never edit `frontend/tests/e2e/zz-baseline-capture.spec.ts`. Only this plan is written during planning; implementation uses the allowlist below. Leads never run `next build`, `make check-frontend` or `make test-e2e`.

## Reuse map

| Shipped piece | D4 use / boundary |
|---|---|
| `components/ui/navigation.tsx:5–10`, `evidence-view.tsx:240` | `Receipts`, `/evidence`, and History → Reports → Targets → Receipts are **already shipped**. Retain tab order, desktop Ledger/Capture grouping and Capture links; add the dot only. |
| Evidence `api.ts`, `controller.ts`, `provider.tsx` | Reuse upload, explicit detail, image download, pagination, 2s single-bundle polling/120s deadline, retry processing and scope fencing. No second poll loop. |
| `EvidenceImage`, `ImageViewer` in `evidence-view.tsx` | Authenticated thumbnail/archival blobs, lazy loading/release, ordered multi-image controls and PDF fallback. Review mounts one archival image at a time; never duplicate that image in a second open viewer. |
| `transaction-form.tsx:119–504`, `allocation-editor.tsx` | Extract the real controlled form, field order, amount blur/single-allocation behaviour, error focus and More disclosure; both callers use it. Manual recovery/confirmations remain in the manual coordinator. |
| `draft.ts`, `money.ts`, `references.ts`, workspace reference actions | Reuse exact validation/serialization and protected `fallbackCategory`; reuse current authorized Categories/Payment methods, including retry/cooldown. Proposal null-category means that ledger's real Unclassified UUID. |
| D2 `history.tsx:392–402`, `components/ui/dialog.tsx`, `lib/motion.ts` | Reuse Sheet's modal semantics, focus trap, Close/Escape/restoration and spring-derived panel entry. The new wrapper owns only phone sizing/gesture; existing Dialog/Sheet behaviour stays intact. |
| UI Button/Field/MoneyInput/SegmentedControl/Chip/Card/InlineNotice | Existing capture/primary/quiet variants, solid grouped content, described hints and focus styles; no parallel design system. |
| `backend/app/proposals/http.py`, `service.py:72–81` | GET returns ProposalView; accept takes TransactionCreate and returns TransactionDetail (201 new, 200 replay); reject takes an empty body and returns ProposalView. GET has no accepted transaction ID. |

## Listed changes

Line numbers refer to `d8ef74a`; paths below are relative to `frontend/`. **20 entries** authorize only these existing expectation/locator changes. All other assertions, including manual form recovery, request counts, polling, reorder and tenant isolation, stay intact.

| # | Test file and line(s) | Existing → replacement |
|---|---|---|
| 1 | `tests/unit/evidence-view.test.tsx:157,265,407,431` | Input/query `Add evidence` → `Upload files`; retain disabled, absence, multipart/file-reset and privacy assertions. |
| 2 | `tests/unit/evidence-view.test.tsx:267` | Combined upload input `capture=environment` → Upload files input has no capture; add a separate Receipt photo input assertion for `capture=environment`. Multiple/PDF assertions at 266/268 remain unchanged. |
| 3 | `tests/unit/evidence-view.test.tsx:271,370` | List `Evidence files` → `Receipt files`. |
| 4 | `tests/unit/evidence-view.test.tsx:283,567,570,574` | Dialog `Evidence image` → `Receipt image`; keyboard, paging and focus assertions unchanged. |
| 5 | `tests/unit/evidence-view.test.tsx:398` | Button `Refresh evidence` → `Refresh receipts`. |
| 6 | `tests/unit/evidence-view.test.tsx:412` | Progressbar `Uploading evidence` → `Uploading files`. |
| 7 | `tests/unit/evidence-view.test.tsx:527` | Button `Load more evidence` → `Load more receipts`. |
| 8 | `tests/unit/evidence-view.test.tsx:640` | Button `Back to evidence` → `Back to receipts`; cancellation proof unchanged. |
| 9 | `tests/e2e/evidence.spec.ts:212` | `No evidence yet` → `No receipts yet`. |
| 10 | `tests/e2e/evidence.spec.ts:213` | Input `Add evidence` → `Upload files`. |
| 11 | `tests/e2e/evidence.spec.ts:214` | Upload input capture assertion → no capture there; add camera-input capture assertion. Multi-file upload still uses Upload files. |
| 12 | `tests/e2e/evidence.spec.ts:222` | `Evidence uploaded.` → `Files uploaded.` |
| 13 | `tests/e2e/evidence.spec.ts:223` | List `Evidence files` → `Receipt files`. |
| 14 | `tests/e2e/evidence.spec.ts:240` | Fallback button `Open evidence bundle` → `Open receipt bundle`; titled bundle names remain `Open <title>`. |
| 15 | `tests/e2e/evidence.spec.ts:256` | Dialog `Evidence image` → `Receipt image`. |
| 16 | `tests/e2e/transaction-evidence.spec.ts:126` | Receipts-screen input `Add evidence` → `Upload files`. |
| 17 | `tests/e2e/transaction-evidence.spec.ts:128` | `Evidence uploaded.` → `Files uploaded.` |
| 18 | `tests/e2e/transaction-evidence.spec.ts:152` | Shared viewer `Evidence image` → `Receipt image`; attach/detach labels unchanged. |
| 19 | `tests/unit/transaction-evidence-view.test.tsx:86` | Shared viewer `Evidence image` → `Receipt image`. |
| 20 | `tests/unit/transaction-evidence-view.test.tsx:87` | Shared archival image alt `Evidence file 1` → `Receipt file 1`. |

**Complete accessible-name rename inventory:** `evidence-view.tsx:67` Evidence file N → Receipt file N; `:93` Add evidence → Upload files; `:109` Uploading evidence → Uploading files; `:181` Evidence image → Receipt image; `:253` Refresh evidence → Refresh receipts; `:262,273,376` Evidence bundle → Receipt bundle; `:264` Back to evidence → Back to receipts; `:306` Evidence files → Receipt files; `:340` Evidence library → Receipts library; `:359` Evidence bundles → Receipt bundles; `:365` Open evidence bundle → Open receipt bundle; `:394` Load more evidence → Load more receipts. Ordinary copy at `:110,118,234,341,356` becomes Uploading files…, Files uploaded., Select an available ledger to view receipts., Loading receipts…, No receipts yet. Nav/page title already say Receipts; no further rename or route change.

Preserve `Manual transaction`, all transaction field names, `Transaction evidence`, attach/detach names, `Retry processing`, `Add transaction manually`, image navigation, reorder controls and existing controller error messages. New names: `Capture receipt` (button), `Receipt photo` (camera input), `Upload files` (button/input distinguished by role), `Needs review: <title or Receipt bundle>`, `Review receipt` (dialog), `Proposal review` (form), `Accept`, `Reject`, `Reject proposal?`, `Reprocess receipt?`, `Review size`, `Peek`, `Half`, `Full`. Retain `Close dialog` on the visible Close control.

**Additive coverage:** new suites below; append navigation/title tests to `ui-foundation.test.tsx`, capture/status tests to evidence-view, and shared-form unknown-value tests to transaction-draft/form. The missing list read is a question, not permission to change existing wire fixtures/contract assertions; amend this allowlist with exact changes after that separate decision.

## File Structure

Paths are relative to `frontend/`; this is the implementation allowlist, not files to create during planning.

- Create: `features/proposals/contracts.ts`, `api.ts`, `draft.ts`, `controller.ts`, `proposal-review.tsx` — bounded wire validation, transport, proposal-to-draft/hints, scoped lifecycle, review composition respectively.
- Create: `features/transactions/transaction-draft-form.tsx` — shared controlled form extracted from ManualForm; `components/ui/magnetic-sheet.tsx` — Sheet wrapper with phone detents.
- Modify: `features/transactions/transaction-form.tsx`, `draft.ts` (unknown draft direction/kind only), `allocation-editor.tsx` and `reference-selectors.tsx` (optional described hints only); `components/ui/segmented-control.tsx` (allow unselected value only).
- Modify: `features/evidence/evidence-view.tsx` (capture/status/review composition and listed copy); `components/ui/navigation.tsx` (dot only); `components/app-shell.tsx` (Receipts compact title); `app/globals.css` (one delimited D4 block).
- Create: `tests/unit/proposal-contracts.test.ts`, `proposal-api.test.ts`, `proposal-draft.test.ts`, `proposal-controller.test.ts`, `proposal-review.test.tsx`, `transaction-draft-form.test.tsx`, `magnetic-sheet.test.tsx`, `d4-motion-policy.test.ts`; `tests/e2e/proposal-review.spec.ts`, `proposal-support.ts` (synthetic fixtures only).
- Modify: `tests/unit/evidence-view.test.tsx`, `transaction-evidence-view.test.tsx`, `ui-foundation.test.tsx`, `transaction-draft.test.ts`, `transaction-form.test.tsx`, `transaction-allocation-editor.test.tsx`, `transaction-selectors.test.tsx` (last two additive hint tests only); `tests/e2e/evidence.spec.ts`, `transaction-evidence.spec.ts`, `shell.spec.ts` (shell additions only).
- Reuse without edits: evidence API/contracts/controller/provider, reference loaders, transaction APIs/contracts/workspace, ConfirmDialog, Dialog/Sheet, motion helpers, route pages/layouts, auth, existing support fixtures, D2/D3 regression suites and backend. Question 1 is outside this allowlist.

---

### Task 1: Capture-first Receipts, status presentation and navigation

**Files:** Modify evidence-view, navigation, app-shell, globals, listed evidence/viewer tests and ui-foundation/shell tests. **Dependencies:** none for capture/navigation/detail; Question 1 for complete list chips.

**Interface/behaviour:**
- Keep `/evidence`, its existing provider and the already-correct tab order. Add a capture-first header with leaf camera `Capture receipt` and secondary `Upload files`; invoke separate labelled file inputs via button activation. Camera: JPEG/PNG/WEBP, `capture="environment"`, one file. Upload: existing JPEG/PNG/WEBP/PDF, multiple, no capture attribute. Both call existing `upload(files)` and retain its limits/reset/error handling; no getUserMedia/camera dependency or automatic picker on navigation.
- Keep row identity, `Open <title>` names, count/date, lazy thumbnail, pagination and file ordering. Restyle to solid grouped list rows, not glass cards. Add a sibling Needs review button when a **known** pending proposal exists; ordinary row opening still permits file viewing/reordering. Missing list metadata is unknown, never inferred from thumbnail state.
- Status mapping for authoritative bundle data: queued/preprocessing/extracting/interpreting → `Processing`; review_required + pending ID → `Needs review`; failed → `Failed`; uploaded → `Uploaded`; ready → `Ready`; saved → `Saved`; review_required without pending ID → `Review unavailable`. Chips use text and muted/leaf/warn tokens, never colour alone. Completed rejection shows a local `Proposal rejected.` notice; do not invent a backend rejected bundle state.
- Existing detail polling discovers `pending_proposal_id`; display the Needs review opener without stealing focus or auto-opening a dialog. Explicit activation loads that proposal. List-wide chips/direct openers remain a gated acceptance requirement until Question 1 is resolved; do not fan out detail reads to imitate a list API.
- Apply only the rename inventory; retain shared transaction-evidence terminology except the listed image viewer/alt changes. Empty state retains capture actions; viewer role has no upload/process/reorder controls. Add the static nav dot without changing link names or fetching.

- [ ] **Step 1: Write failing tests** for two correctly labelled upload paths, capture/secondary variants, file reset and disabled pending controls, read-only absence, already-correct nav order/dot/no extra requests, exact renamed names, title-collapse fallback, and each known detail status including review_required without an ID.
- [ ] **Step 2: Run new cases (expect FAIL), implement the scoped presentation and then run** `pnpm --filter frontend exec vitest run tests/unit/evidence-view.test.tsx tests/unit/evidence-controller.test.ts tests/unit/evidence-contracts.test.ts tests/unit/transaction-evidence-view.test.tsx tests/unit/ui-foundation.test.tsx`. Expected: PASS; existing polling/request counts unchanged.
- [ ] **Step 3: Record the list-read gate:** before implementation signoff, resolve Question 1 and obtain a separately reviewed contract/fixture plan; no backend edits or hypothetical response fields in this task. Full list-chip tests must then prove one bounded page read, no N+1, and correct pending/rejected/saved rows.
- [ ] **Step 4: Stop and report files changed.**

### Task 2: Proposal contracts, exact prefill and field hints

**Files:** Create proposals contracts/api/draft and their three unit suites; modify transaction draft types and add draft tests. **Dependencies:** none.

**Interfaces/behaviour:**
- Export `ProposalViewSchema`/`ProposalView` matching backend `ProposalView` and complete `SemanticProposal`, including optional items/sources and reimbursement IDs even though they are not edited. Reuse UUID/Direction/Kind/BusinessDate schemas; strict objects, current enum codes, nullable unknowns, 100 allocations/500 items/20 sources/100 reimbursement IDs/20 reasons and backend text limits. Money accepts only non-negative plain decimal strings within NUMERIC(19,4), not numbers; canonicalize through existing exact parser. Confidence is a bounded decimal string, not a financial value; validate its backend shape without printing payloads.
- `getProposal(request, ledgerId, proposalId, signal): Promise<ProposalView>`; `acceptProposal(request, ledgerId, proposalId, json, signal): Promise<TransactionDetail>`; `rejectProposal(request, ledgerId, proposalId, signal): Promise<ProposalView>`. Validate IDs, no-store, abort signals and GET/reject response ID; review also checks evidence_bundle_id against the opened bundle. Accept uses TransactionDetailSchema and handles both 201/200 as success; reject sends **no JSON/body**, not `{}`.
- `proposalDraft(proposal: ProposalView, categories: Category[]): Draft` copies normalized fields/amounts/allocations exactly once. Extend DraftFields direction/kind to allow `""`; leave missing amount/date/currency/direction/kind blank. Do not call `newDraft` or substitute today, ledger currency, purchase/outflow, receipt creation date or model guesses. Keep `baseline=null`, no fabricated transaction, and exact time blank; payment_method_hint is advisory text beside Payment method, never a guessed UUID.
- Use `fallbackCategory` for null category IDs; if unavailable retain an unresolved row and the existing blocking category error, without dropping its amount. Retain unavailable non-null IDs for correction; do not match names. Use single mode only for one nonzero allocation equal to the total using the existing exact parser; otherwise split. Zero may have no rows. Items are optional data, no item editor and no new item arithmetic.
- `isProposalDirty(draft: Draft, initial: Draft): boolean` compares copied fields/rows against the initial proposal snapshot; do not use create-draft `isDirty` (prefilled rows would always be dirty). Reference refresh cannot reseed the draft. `proposalHints(proposal): Partial<Record<keyof DraftErrors, string[]>>` uses the exhaustive mapping below, deduplicated; hints are advisory and never gate acceptance independently of validation.

| Review code (ADR-0020 plus shipped extensions) | Field/general placement — one-sentence hint |
|---|---|
| `missing_total` | Amount — Enter the receipt total. |
| `missing_date` | Date — Enter the transaction date. |
| `missing_currency` | Currency — Choose the transaction currency. |
| `missing_direction` | Direction — Choose money in or money out. |
| `missing_transaction_kind` | Kind — Choose the transaction kind. |
| `unclassified` | Allocations — Unclassified is allowed; you can accept this allocation. |
| `unknown_category` | Allocations — A suggested category was unavailable; review the allocation. |
| `category_direction_mismatch` | Allocations — Check that the category matches the direction. |
| `allocation_mismatch` | Allocations — Review the allocations against the total. |
| `unallocated_remainder` | Allocations — Unmatched money was kept as Unclassified. |
| `amount_differs_from_receipt` | Amount — Check the amount against the receipt. |
| `currency_differs_from_receipt` | Currency — Check the currency against the receipt. |
| `item_sum_mismatch` | General (`body`) — Item totals differ; item cleanup is not required. |
| `future_date` | Date — Check this future transaction date. |
| `direction_kind_conflict` | Kind, described by Direction too — Check that kind and direction agree. |
| `unsupported_reimbursement` | General (`body`) — Reimbursement matching is not supported here; review the kind. |
| `unknown_payment_method` | Payment method — Choose an available method or leave it blank. |

- [ ] **Step 1: Add failing contract/API tests:** backend-shaped nullable and populated candidates, all 17 codes, bounds/unknown keys/raw-output rejection, numeric-money rejection, malformed IDs and mismatched proposal/bundle, decimal precision, no-store/signals, accept 201/200 and empty reject body. Fixtures remain synthetic; no live Argon call.
- [ ] **Step 2: Add failing draft tests:** exact full prefill; every null stays unknown; no guessed date/payment; null category maps to protected Unclassified; unavailable references preserve money; `0`, `0.0001`, `999999999999999.9999`; invalid sums block through existing validator; zero/partial refund and reimbursement keep kind/direction; items absent or mismatched never require cleanup; every reason has its prescribed hint.
- [ ] **Step 3: Implement and run** `pnpm --filter frontend exec vitest run tests/unit/proposal-contracts.test.ts tests/unit/proposal-api.test.ts tests/unit/proposal-draft.test.ts tests/unit/transaction-draft.test.ts tests/unit/transaction-money.test.ts`. Expected: PASS; manual defaults and wire transaction schemas unchanged.
- [ ] **Step 4: Stop and report files changed.**

### Task 3: Reuse the transaction form and own proposal lifecycle

**Files:** Create transaction-draft-form, proposals controller/proposal-review and their unit suites; modify transaction-form, AllocationEditor/PaymentMethodSelector, SegmentedControl and the allowlisted form/selector/editor tests. **Dependencies:** Task 2.

**Interfaces/behaviour:**
- Extract `TransactionDraftForm` from ManualForm, preserving direct-child markup/CSS, React Hook Form, grouped field order, blur normalization, single-allocation update, error summary/focus, More and AllocationEditor. Controlled props: `draft: Draft`, `refs: ReferenceState`, `errors: DraftErrors`, `disabled/busy: boolean`, `label: string`, optional `hints`, `getDraft(): Draft | null`, `onChange(Draft)`, `onSubmit(Draft)`, `onRetryCategories()/onRetryMethods()`, `children/footer: ReactNode`. Use the current snapshot at submit so amount blur cannot submit stale rows; no IO/router/store inside the shared form.
- ManualForm remains the manual coordinator: same create/edit endpoints, validation, `Manual transaction` name, Save/Discard, uncertain-save confirmations and routing; pass existing notices/recovery/footer as slots. ProposalReview uses the **same form**, label `Proposal review`, espresso Accept and quiet Reject footer. No second field layout or allocation implementation.
- SegmentedControl accepts empty selection without checking a radio; Kind adds an empty prompt only for an unknown value. Add optional `hint?: ReactNode` to AllocationEditor and PaymentMethodSelector, merging it with existing help/error descriptions without changing validation or choices; use Field hint/aria-describedby for the other fields. Open More initially when it contains a hinted or missing field. Hints wrap at phone widths rather than truncating. Errors keep focus precedence; no confidence dashboard.
- `createProposalReviewController(auth, scope)` follows existing ExternalStore/OperationTracker ownership. Expose `connect`, `getSnapshot`, `subscribe`, `open(bundleId, proposalId)`, `initializeDraft(categories)`, `updateDraft(draft)`, `accept(refs)`, `reject()`, `retryAction()`, `close()`. State contains one proposal/draft/initial snapshot, loading/error/action state and optional immutable submitted body; no global history/cache or duplicate reference loader.
- `ProposalReview({bundle, onClose, onSettled})` mounts only after explicit opening; consumes existing workspace refs/actions and evidence context. Initialize once after categories are available; loading/failure offers reference retry without creating defaults. Accept revalidates the current draft and refs with serializeCreate; controller rechecks viewer role/scope before writes. Manual draft stays separate and unmodified.
- Corrections win: poll/reference updates cannot overwrite them. Changed proposal ID requires closing/discarding the old review with confirmation before loading another. Close/Escape from a dirty draft asks for deliberate discard; cancel restores focus and values. New actions disable while submitting; a close attempt during submission keeps the dialog open with a polite pending announcement. Native Dialog handles Reject confirmation (`Reject proposal?`, Cancel/Reject); cancellation sends nothing. Reuse ConfirmDialog for draft discard. Reject never deletes evidence or voids a transaction.
- Accept success navigates to `/transactions/<returned id>` and clears proposal draft; display the server's returned record, including a concurrent winner on 200 replay. Reject success closes review, rereads the current bundle, removes the actionable pending proposal and retains receipt files. `onSettled` calls existing evidence detail refresh; no whole-history read.
- 409 `proposal_state_conflict`: retain edits, show a fixed conflict notice, disable stale Accept/Reject and explicitly reload proposal/bundle status; never resubmit corrections automatically. Accepted/rejected/superseded proposals are read-only. GET cannot identify an accepted transaction: without a submitted body offer View history, not a guessed transaction link.
- Offline/503/timeout or malformed mutation response means uncertain, not rejected: retain the immutable submitted action/body, block new edits/writes, offer deliberate `Check acceptance`/`Retry rejection` replay using the **same proposal ID and body**. No manual create fallback, automatic mutation retry or “save as another”. Repeated reject is idempotent; accepted replay is 200. Honour Retry-After for retryable reads/actions; no automatic retry when cooldown ends.
- Proposal/bundle 404 shows the same neutral unavailable state for missing/cross-ledger objects and clears private review content/images; an image 404 uses the existing generic Preview unavailable without disclosing bytes or existence. 401/403 rejects current scope. Cancel and fence every await on unmount, route/ledger/session/role changes, including late writes; abort is never proof a mutation did not commit. Scope loss purges draft/body; never retain private data for a different owner.

- [ ] **Step 1: Add failing shared-form tests** for controlled prefill, blank direction/kind, all hint associations (including preserved selector/editor recovery descriptions), More opening, exact serialization/error focus, amount blur race, keyboard labels and AllocationEditor reuse. Run existing manual form/recovery/dialog suites unchanged through extraction; no expected behaviour replacements.
- [ ] **Step 2: Add failing controller/review tests** for owner/editor allowed, viewer read-only/no POST, foreign proposal/bundle/download 404, reference failure, draft preservation during poll/refresh, duplicate-click single write, corrected exact accept body, Unclassified/zero accept, reject confirmation/cancel/replay, concurrent 200/409, accepted GET without transaction ID, network/503 uncertain recovery and cooldown, late response after scope change, dirty/busy close and privacy sentinels.
- [ ] **Step 3: Implement and run** `pnpm --filter frontend exec vitest run tests/unit/transaction-draft-form.test.tsx tests/unit/proposal-controller.test.ts tests/unit/proposal-review.test.tsx tests/unit/transaction-form.test.tsx tests/unit/transaction-recovery.test.tsx tests/unit/transaction-dialog.test.tsx tests/unit/transaction-allocation-editor.test.tsx tests/unit/transaction-selectors.test.tsx tests/unit/role-authority.test.tsx`. Expected: PASS; no manual flow change.
- [ ] **Step 4: Stop and report files changed.**

### Task 4: Desktop receipt comparison and phone magnetic sheet

**Files:** Create magnetic-sheet and its unit suite; modify proposal-review, evidence-view, globals and proposal-review tests. **Dependencies:** Tasks 1–3, except the list-read gate.

**Interface/behaviour:**
- `MagneticSheet(props: Omit<Parameters<typeof Sheet>[0], "presentation">)` wraps existing Sheet, forwarding title/close/fallback focus; only adds phone detents. ProposalReview uses title `Review receipt`, glass/glass-strong controls and solid form/image content. Desktop ≥1024px uses D2 panel positioning/entry with width `min(860px, calc(100vw - 324px))`, two columns for receipt and form; sidebar stays visible. Existing transaction detail width/behaviour remains untouched.
- Reuse `EvidenceImage` with archival/eager for the selected ordered file, authenticated through existing download, plus Previous image/Next image/Load more files. No public URL, image proxy, base64 storage or new PDF renderer; PDFs show existing `PDF document`, missing previews show `Preview unavailable` while form remains usable. One active archival mount avoids the current controller's non-reference-counted blob ownership; closing/changing files revokes URLs.
- Phone <1024px: bottom-anchored rounded sheet with a 12px top gap at full, initial Half. Let H be available visual-viewport height minus the gap and safe-area allowance; detents are sorted unique heights `min(192px,H)`, `max(min(192px,H),0.55*H)`, H. Header, Close and size control remain reachable at Peek; scroll body retains position. Collapse to fewer stops if the viewport is too short.
- A ≥44px drag grip alone captures one primary pointer (`touch-action:none`); content uses native vertical scroll. Track position and latest velocity using event timestamps, clamp height to available stops, and on release project `height + velocity * springs.snappy.response` (velocity in px/s), then choose the nearest stop. Cancelled/lost capture returns to the starting stop; no gesture dismisses/discards a draft.
- During drag, directly follow pointer height without easing; release/size selection uses CSS height transition derived from snappy's springSettle/springLinear. No wall-clock constant or movement timer. Starting a new drag cancels settling from the rendered height. Native select labelled `Review size` with Peek/Half/Full supplies equivalent keyboard/screen-reader operation; grip is decorative to assistive technology. Desktop hides sizing/drag.
- Retain native modal semantics, background inertness/focus trap, Escape, visible `Close dialog` and focus return to the originating Needs review opener (fallback Receipts heading if removed). Nested Reject/discard confirmations close only themselves first. Editing focus expands to Full and reveals the focused control without smooth scrolling; listen only to viewport resize for keyboard/orientation, clamp sizes and keep footer reachable. Never remount the form at detent/breakpoint changes.
- Reduced motion: no drag or transition; select changes size immediately and desktop entry is static. Preference changes mid-settle cancel movement; reduced transparency uses the inherited solid fallback. Use eager review image loading to avoid D2's transformed-dialog IntersectionObserver problem.

- [ ] **Step 1: Add failing unit tests** for all detents and short viewport clamping, slow/fast release to different stops, pointer cancellation/multi-touch rejection, interrupted settling, selector equivalence, reduced-motion/no drag, keyboard resize/focus-to-full, breakpoint changes without lost draft, modal focus/Close/Escape and nested confirmation restoration.
- [ ] **Step 2: Add review tests** for side-by-side desktop content, ordered single-image ownership/revocation, PDF/error fallback, subsequent file pages, private download 404/late response, and focus restoration when the pending opener disappears.
- [ ] **Step 3: Implement and run** `pnpm --filter frontend exec vitest run tests/unit/magnetic-sheet.test.tsx tests/unit/proposal-review.test.tsx tests/unit/nested-dialog.test.tsx tests/unit/transaction-detail.test.tsx tests/unit/evidence-view.test.tsx`. Expected: PASS; no Dialog or motion-helper edits.
- [ ] **Step 4: Stop and report files changed.**

### Task 5: Recovery states and end-to-end acceptance

**Files:** Add proposal-review e2e/support; extend evidence-view/proposal controller/review tests and evidence/shell e2e. **Dependencies:** Tasks 1–4; full list acceptance still requires Question 1 resolution.

- [ ] **Step 1: Pin processing/recovery:** queued/preprocessing/extracting/interpreting remain Processing until authoritative terminal detail; polling stays 2s, non-overlapping, bounded to loaded file pages and stops at 120s. Extraction failure and interpretation failure both arrive as `failed` without a public stage/code; show `Failed` with generic processing-failed copy for both, never diagnose from thumbnail state or expose provider errors. Test both stage-to-failed transitions, stalled retry, process 409 and offline/503 with retained evidence and sanitized notices.
- [ ] **Step 2: Pin reprocessing:** reuse `Retry processing` and existing process POST. When pending_proposal_id exists, first confirm `Reprocess receipt?` explaining that a new proposal can replace this one; cancel sends nothing. Disable reprocessing while review/action is open, requiring its dirty-close confirmation first. Existing failed/stalled/no-proposal recovery remains direct and unchanged; no automatic reprocess on review failure. Retry uses existing polling restart; null pending ID never produces a broken review link.
- [ ] **Step 3: Write Playwright flows** with synthetic backend-shaped fixtures: camera capture → processing → Needs review → prefilled form → corrections → Accept → returned transaction detail; assert exact outgoing decimals, one accept and no manual transaction POST. Separate flows cover Reject cancel/confirm/replay, valid Unclassified acceptance without item UI, missing fields and invalid allocation sums, viewer inspection/no writes, unrelated-ledger proposal and evidence-download 404, 409 concurrent action, 200 accept replay and offline/503 recovery with unchanged submitted payload.
- [ ] **Step 4: Add phone/desktop coverage:** native file chooser intent (capture attribute; browser test does not prove physical camera), desktop receipt/form comparison, phone peek/half/full pointer and selector paths, keyboard focus/trap/Escape/Close, nested confirmations, virtual-keyboard viewport resize, reduced motion and transparency, list scroll/title collapse, empty/failed/long-text states and no page overflow at 320px. Confirm nav labels/order and dot without a count/read request. Retain all existing upload/reorder/transaction-evidence scenarios with only listed replacements.
- [ ] **Step 5: Run focused non-browser suites** from Tasks 1–4 after additions; expected PASS. Stop and report files changed; browser commands belong to Task 6's supervisor gate.

### Task 6: Verification and visual review

- [ ] **Step 0: Add/run `tests/unit/d4-motion-policy.test.ts`** using the existing D3 source-guard pattern. Scan the complete magnetic-sheet, proposal-review, navigation, app-shell and evidence-view files plus only the uniquely delimited D4 CSS block. Reject cubic-bezier, numeric movement duration/delay and movement timers; require support/reduced-motion gates and spring-derived values. Existing provider polling/cooldowns and D2/D3 CSS are excluded; reuse title keyframes through new D4 selectors without rewriting the frozen D3 selector assertions. Test forbidden/allowed snippets; run `pnpm --filter frontend exec vitest run tests/unit/d4-motion-policy.test.ts`. Expected: PASS.
- [ ] **Step 1 (lead): Run non-build frontend gates:** `pnpm --filter frontend format:check`, `pnpm --filter frontend lint`, `pnpm --filter frontend typecheck`, `pnpm --filter frontend test`. Format only touched files. Expected: PASS. Leads do not run next build or build-containing Make targets.
- [ ] **Step 2 (supervisor): Build once with the established synthetic environment**, then run `pnpm --filter frontend test:e2e tests/e2e/proposal-review.spec.ts tests/e2e/evidence.spec.ts tests/e2e/transaction-evidence.spec.ts tests/e2e/transactions.spec.ts tests/e2e/shell.spec.ts --project=desktop-chromium --project=mobile-chromium`. Expected: PASS; browser launch is unavailable to the lead per HANDOFF. Mocks prove frontend handling, not new server authorization; existing PEI-052/056 server isolation/idempotency remains the backend evidence.
- [ ] **Step 3 (supervisor): Review screenshots** at 1440×900, 390×844 and 320×640: capture header, status list, desktop receipt comparison, phone detents/keyboard, hints/Unclassified, processing/failed/empty/read-only/404/409/offline states, long labels and exact large amounts. Check solid content/glass controls, visible focus, ≥44px targets, footer/first-field visibility and no page overflow; rebuild demo using the real environment afterwards.
- [ ] **Step 4: Verify preferences and cancellation:** reduced motion jumps without drag animation; reduced transparency is solid; unsupported scroll timeline retains title. Changing ledger/session during GET/image/POST cannot publish old content, including after apparent cancellation; blob URLs and in-memory drafts are purged. Manual create/edit, History detail and attached evidence retain their tested behaviour.
- [ ] **Step 5: Independent supervisor review:** verify shared-form ownership/readability, every caller/test, exact strings, tenant fences, uncertain-write replay, no unsolicited reference/list reads, bounded arrays/file paging, all reason mappings and no mandatory item work. Confirm the 20 listed replacement entries are exhaustive, no backend diff, and Question 1 has a resolved separately reviewed read contract before claiming full D4 acceptance. Record real tradeoffs; no whole-repository audit claim.
- [ ] **Step 6: Handoff** pass/fail/unavailable results, changed files, Listed changes and remaining risks. Proposed supervisor commit: `feat(frontend): redesign Receipts and proposal review (D4)`. Lead performs no git writes.

## Questions for the user

1. **May a separate, minimal read-contract followup expose bundle `status` and `pending_proposal_id` in the existing paginated list? Recommendation: yes.** Unopened receipts otherwise cannot have truthful Processing/Needs review/Failed chips or distinguish a rejected proposal from a pending one without N+1 detail requests. Keep the nav dot and current page size; no count endpoint, failure diagnostics or new service. This plan authorizes no backend implementation: resolve the decision and revise the precise frontend contract/fixture allowlist before completing list chips. All other capture/detail/review work uses existing APIs.
