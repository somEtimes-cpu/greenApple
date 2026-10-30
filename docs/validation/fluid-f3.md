# Fluid F3 / task-49: History and detail

STATUS: partial (unit-verified thumbnail cancellation fix; the remaining supervisor browser failure is not yet explained).

SUMMARY:

- History rows morph into desktop detail/edit and existing transaction routes, with temporary CSSOM names and focus return.
- Filters, pagination and confirmed void reflow the rendered list without changing controller requests or filter semantics.
- Confirmed create, edit and proposal-accept ids drive a one-use leaf wash; reduced motion skips transitions and settles colour immediately.
- Snapshot readiness, disappearing-row wash consumption and uncertain inline-save recovery are covered. Independent review passed; the latest thumbnail follow-up and remaining browser uncertainty are recorded below.

FILES CHANGED / FILES:

- `frontend/app/layout.tsx` — import History CSS once and mount scope cleanup.
- `frontend/app/transactions/layout.tsx` — morph-aware History breadcrumb.
- `frontend/app/fluid-history.css` — fluid morph cropping, removal, gentle colour wash and reduced-motion rules.
- `frontend/lib/navigation-transition.tsx` — optional capture lifecycle and destination-readiness coordination for native transitions.
- `frontend/features/transactions/history-motion.ts` — temporary unique names, cancellation and originating-row/heading focus.
- `frontend/features/transactions/history-groups.tsx` — native list reflow, confirmed-void removal and committed-row wash.
- `frontend/features/transactions/history.tsx` — desktop detail/edit morphs, route coordination and uncertain-editor dismissal.
- `frontend/features/transactions/detail.tsx` — loaded destination surface, saved wash and morph-aware actions.
- `frontend/features/transactions/transaction-form.tsx` — in-place callbacks, form surface, controller-result wash and save morph.
- `frontend/features/transactions/transaction-link.tsx` — route morphs with ordinary modified-link behavior preserved.
- `frontend/features/transactions/saved-wash.ts` — ledger/id-scoped pending wash and event-driven cleanup.
- `frontend/features/transactions/motion-scope.tsx` — session/ledger teardown cleanup.
- `frontend/features/proposals/proposal-review.tsx` — supervisor-approved import and single `markSavedTransaction` call only.
- `frontend/features/evidence/evidence-view.tsx` — retain the observer/download when an equivalent file object replaces the previous one.
- `frontend/features/evidence/controller.ts` — type `loadImage` to its existing id/state inputs; runtime behavior unchanged.
- `frontend/tests/unit/history-motion.test.tsx` — naming, cleanup, focus, reflow, wash and reduced-motion coverage.
- `frontend/tests/unit/f3-motion-policy.test.ts` — guard every F3 runtime file and verify CSS/CSP constraints.
- `frontend/tests/unit/navigation-transition.test.tsx` — destination readiness and row-focus ordering.
- `frontend/tests/unit/transaction-history.test.tsx` — native transition assertions, disappearing-row focus and uncertain inline recovery.
- `frontend/tests/unit/transaction-detail.test.tsx` — pending thumbnail survives an equal file-object replacement in the actual detail subtree.
- `frontend/tests/unit/evidence-controller.test.ts` — release/reload rejects obsolete success and failure completions.
- `frontend/tests/unit/proposal-review.test.tsx` — ledger fixture and accepted-result wash assertion.
- `frontend/tests/unit/motion-csp.test.tsx` — mock the new scope component; existing assertions unchanged.
- `frontend/tests/e2e/fluid-history.spec.ts` — native browser instrumentation and desktop/mobile motion flows.
- `docs/validation/fluid-f3.md` — this handoff and assertion ledger.

LISTED CHANGES:

Existing assertion changes are confined to `frontend/tests/unit/transaction-history.test.tsx`. Line numbers below refer to F1 HEAD (`da774ea`), before F3 edits:

| Original line | Change |
| --- | --- |
| 527 | Closing a voided detail returns focus to the refreshed originating Market row instead of the heading. A new test retains heading fallback when the row disappeared. |
| 643 | First load makes zero native transitions instead of zero WAAPI calls. |
| 645 | Appending rows makes one native transition instead of one WAAPI call. |
| 648 | Emptying the list makes a second native removal transition instead of retaining one WAAPI call. |
| 650 | Replacement makes a third native insertion transition instead of a second WAAPI call. |
| 653 | Reduced motion leaves the native call count at three instead of the WAAPI count at two. |
| 678 | One native transition replaces one WAAPI call. |
| 681 | Reduced-motion preference change calls native `skipTransition()` instead of WAAPI `finish()` once. |

Other existing History, detail, edit, void, request-count and recovery assertions remain unchanged. No existing e2e file was edited. Proposal assertions are additive; the CSP test change is only a fixture mock.

NEW TESTS:

- Unique row/panel names, stable per-id names, duplicate DOM ids, completion/abort/start-failure cleanup, replacement and scope cancellation.
- Loaded destination gating and row focus after route heading focus, including reduced-motion navigation.
- First load, append, filter removal/clear, fast void refresh ordering and nonanimated failed-refresh stale-row removal.
- Ledger/id matching, one-time saved wash, colour completion, scope purge and avoiding outgoing-row consumption.
- Uncertain inline save retains its draft when View history closes the editor; modified clicks preserve native navigation.
- Originating-row focus and heading fallback when the row disappears.
- F3 motion-policy guard, nonce-safe naming, fluid crop, gentle colour-only wash below 1.4 seconds and reduced-motion rules.

UNIT RESULTS:

- `pnpm install --frozen-lockfile` — passed before implementation.
- `pnpm --filter frontend format:check` — passed.
- `pnpm --filter frontend lint` — passed.
- `pnpm --filter frontend typecheck` — passed.
- `pnpm --filter frontend test` — **70 files, 1,129 tests passed**, including the F3 motion-policy guard and browser follow-up regressions below.
- `git diff --check` — passed.

The four required frontend validation commands used:

```sh
NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only
PEI_BACKEND_ORIGIN=http://127.0.0.1:8103
```

The unit runner emitted Node local-storage-path and jsdom document-navigation warnings; no test failed. Independent reviewer `/root/f3_review` passed the final code review and did not run browsers or tests separately.

E2E TESTS WRITTEN:

`frontend/tests/e2e/fluid-history.spec.ts` defines four tests, eight cases across the configured desktop/mobile projects:

- Ordinary and reduced-motion History flows: open/close, originating-row focus, filters, pagination, detail-to-edit/save, create/edit wash and void confirmation/audit behavior.
- Ordinary and reduced-motion proposal acceptance: wash uses the returned transaction id and clears.
- Instrumentation wraps the real `document.startViewTransition`, checks unique before/after names and native morph animations, and drains chained transition completion promises. Reduced-motion cases require zero calls and zero wash animations.
- Void-collapse animation is asserted on desktop, where History remains mounted behind the detail panel. Mobile retains its existing standalone route and verifies the resulting Voided audit row on return.

Supervisor command after the supervisor's synthetic build:

```sh
pnpm --filter frontend exec playwright test tests/e2e/fluid-history.spec.ts tests/e2e/transactions.spec.ts tests/e2e/proposal-review.spec.ts tests/e2e/fluid-foundation.spec.ts
```

DEVIATIONS / QUESTIONS:

- The existing phone History link opens `/transactions/[id]`; that URL flow is preserved and now morphs through the navigation coordinator. No new phone Sheet was introduced. Consequently there is no mobile row-collapse assertion while the list is unmounted.
- Existing History queries use `status=all` and retain voided audit records. Confirmed void briefly collapses the affected desktop row, then the authoritative refresh restores it marked Voided; no permanent filtering or request change was introduced.
- The coordinator retains its single 1,500 ms stalled-snapshot watchdog. It releases a transition if destination readiness never arrives; it does not schedule movement. It is the sole motion-policy timer exemption.
- Supervisor browser verification most recently reported 250 passes, with the remaining attachment-thumbnail failure reproducing on desktop and mobile. The latest patch has unit verification only. No backend, environment, dependency or git-write changes were made.

REMOTE RESULTS: n/a.

OPEN QUESTIONS: thumbnail GET/abort and IntersectionObserver evidence from the failing browser flow, as detailed below.

COMMIT MESSAGE: `feat(frontend): add History detail morphs, list reflow and saved-row wash`

Skipped: browser execution and builds, as required by HANDOFF; backend checks because there is no backend diff.
Risk: the remaining thumbnail failure still needs supervisor desktop/mobile verification and, if it persists, observer/request diagnostics.

## Supervisor browser follow-up

STATUS: done (unit-verified fixes; supervisor browser rerun pending).

ROOT CAUSES:

1. The duplicate visible `Voided` elements were the `.history-row` tag and the `.transaction-detail` tag. Back to history starts a native transition, whose update callback unmounts the panel asynchronously; the refreshed audit row and panel both remained visible before that callback. The return capture now adds a temporary class to the stable History container. Only the selected destination row is hidden for the old snapshot, then restored with the new snapshot or cleanup. The container survives row replacement during a concurrent refresh. No row, audit record or detail status is removed from the controller.
2. Loading and fast filter-result props each called `present()`, which cancelled the prior native transition. If the empty/loading update had run but `ready` had not resolved, the removal was skipped and only the subsequent insertion could become ready. Ordinary results now coalesce before the pending update callback or wait until its transition finishes. A newly confirmed void still supersedes an ordinary reflow, and the instant fallback clears the presentation latch so reduced motion cannot leave refreshed rows queued.

FILES (this follow-up only):

- `frontend/features/transactions/history-motion.ts` — temporary return-capture visibility and cleanup.
- `frontend/app/fluid-history.css` — hide only the selected destination row during the old return snapshot.
- `frontend/features/transactions/history-groups.tsx` — preserve active filter snapshots, prioritize confirmed void and clear the queue latch on instant fallback.
- `frontend/tests/unit/transaction-history.test.tsx` — real void/Back flow with deferred native callback, replacement row, single visible status and final row focus.
- `frontend/tests/unit/history-motion.test.tsx` — fast-response timings, aborted close, reduced-motion filtering and overlapping void/reflow regression cases.
- `frontend/tests/e2e/fluid-history.spec.ts` — filter proof uses ready native before/after transaction names.
- `docs/validation/fluid-f3.md` — root causes and validation evidence.

TESTS:

- Added seven unit cases. The duplicate status, both premature filter-cancellation timings, lost overlapping void removal and stuck reduced-motion refresh were observed failing before their fixes.
- Filter e2e now requires a ready native capture containing Market before but not after, plus a ready capture containing retained Income after. Mere API invocation or an unrelated transition cannot satisfy it. Existing reduced-motion zero-call and void-collapse assertions remain.
- `frontend/tests/e2e/transactions.spec.ts` is unchanged; no additional frozen assertions were edited.
- Focused History/motion/navigation/policy checks: **77 passed**. Final full required checks: format, lint and typecheck passed with the synthetic environment; **70 files / 1,124 unit tests passed**. `git diff --check` passed.
- Independent follow-up review passed after verifying the void-overlap and instant-fallback cleanup fixes.

Supervisor reported 249 Playwright passes and five failures before these fixes, with `transaction-evidence.spec.ts:7` passing on rerun. This lead did not run a browser or build; the full supervisor Playwright rerun remains required.

## Attachment thumbnail follow-up

STATUS: partial. The supervisor's next full run reported 250 passes and confirmed both preceding fixes. The frozen `transaction-evidence.spec.ts` attach-thumbnail assertion still failed on desktop and mobile. This follow-up fixes the requested equal-object cancellation regression but does not yet establish the cause of that browser failure.

ROOT CAUSE / EVIDENCE:

- `EvidenceImage` depended on the complete `file` object. An equivalent replacement disconnected its observer and released the in-flight image. The real detail/provider/controller regression reproduced a missing image when the original request completed without another intersection notification. Depending on file id and processing state preserves that observer and download; variant, eager-mode and resource changes still clean up normally. Thumbnail loading remains lazy.
- `TransactionDetailView`, its top-level `DetailContent` and the keyed evidence section retain component identity across the loaded marker and wash changes. No remount fix or additional wrapper was needed.
- Controller release already deletes the image entry, aborts its request and fences stale completions by operation identity. Both release/immediate-reload tests passed before the production edit; no controller runtime change was justified.
- The actual attach path retains the same `bundle.first_file` object. A replacement native observer normally also receives an initial callback. Thus the churn test proves unnecessary cancellation, not that the frozen browser failure is fixed. The supplied button rectangle alone does not establish intersection of the observed inner image with every clipping ancestor.

FILES (this follow-up only):

- `frontend/features/evidence/evidence-view.tsx` — stable scalar observer dependencies.
- `frontend/features/evidence/controller.ts` — narrow the existing image-load input type.
- `frontend/tests/unit/transaction-detail.test.tsx` — equal parsed file replacement during a pending thumbnail request; assert retained section/image DOM, one un-aborted request, ready image and lazy loading.
- `frontend/tests/unit/evidence-controller.test.ts` — old request success/failure cannot corrupt an immediate replacement load.
- `frontend/tests/unit/f3-motion-policy.test.ts` — include both touched evidence runtime files without exemptions.
- `docs/validation/fluid-f3.md` — findings and validation limits.

TESTS / UNIT RESULTS:

- Focused detail/evidence/policy validation: **5 files / 108 tests passed**.
- Required format, lint and typecheck passed with the synthetic environment above; full unit validation: **70 files / 1,129 tests passed**. `git diff --check` passed.
- Independent review passed the patch and agreed that the browser cause remains unproven. No existing assertions or frozen e2e files changed.
- No browser, build, backend checks or git writes were run. Supervisor rerun: `pnpm --filter frontend exec playwright test tests/e2e/transaction-evidence.spec.ts` (both configured desktop/mobile projects).

If the failure persists, capture whether `/evidence/files/<id>/download?variant=thumbnail` starts, aborts or completes, plus the observed `.evidence-image` intersection entry and clipping ancestor rectangles. This distinguishes missing intersection from request cancellation; no eager-load fallback, polling or speculative controller rewrite was added.
- transaction-evidence.spec.ts:143 thumbnail.scrollIntoViewIfNeeded() before the load poll (supervisor; the detail now scrolls inside its panel, lazy previews load on view)
