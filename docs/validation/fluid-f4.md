# Fluid F4: receipt journey

STATUS: done (implementation, local validation and independent review complete; supervisor browser run pending).

SUMMARY:

- Receipts share F2's authoritative three-step track and gentle scale animation.
- Accepted uploads grow from the initiating control; cards reflow, open review and receive the closing review.
- Today and New transaction composers morph into the existing review; acceptance uses F3's transaction name and saved wash.
- Confirmed rejection collapses the card while retaining receipt-file recovery. Existing request, authorization and proposal recovery paths remain in place.
- Reduced motion commits immediately with zero native transitions. Independent review passed.

FILES CHANGED / FILES:

| Path                                               | Reason                                                                                                                           |
| -------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `frontend/app/layout.tsx`                          | Import receipt CSS once and update the shared track scope import.                                                                |
| `frontend/app/fluid-receipts.css`                  | Receipt morph classes, track labels/fills and reduced-motion rules.                                                              |
| `frontend/features/evidence/receipt-track.tsx`     | Move F2's track and stage mapping into shared evidence ownership; add the Receipts labels.                                       |
| `frontend/features/today/receipt-track.tsx`        | Removed at its former location by the move.                                                                                      |
| `frontend/features/today/receipt-card.tsx`         | Import the shared track/mapping; preserve the existing mapping export and rendered behavior.                                     |
| `frontend/features/evidence/receipt-motion.ts`     | Temporary unique CSSOM names, origin selection, destination readiness and cancellation.                                          |
| `frontend/features/evidence/receipt-list.tsx`      | Hold displayed cards through upload reads and capture list insertions/removals with the existing native-transition helper.       |
| `frontend/features/evidence/evidence-view.tsx`     | Upload origin, shared stages, card/review presentation, rejection collapse and file recovery.                                    |
| `frontend/features/evidence/controller.ts`         | Return the accepted upload id, retain mounted thumbnail ownership and merge loaded bundle status into its existing list summary. |
| `frontend/features/proposals/describe-it.tsx`      | Present the returned draft after capturing the composer.                                                                         |
| `frontend/features/proposals/proposal-review.tsx`  | Review round trip, retained outgoing form, rejection capture and accepted-result transaction morph.                              |
| `frontend/features/transactions/history-motion.ts` | Allow the existing F3 capture to originate from the review surface.                                                              |
| `frontend/tests/unit/receipt-motion.test.tsx`      | Capture lifecycle, naming, origin, reflow and reduced-motion tests.                                                              |
| `frontend/tests/unit/receipt-journey.test.tsx`     | Real-controller capture, polling, recovery, review and deferred acceptance regressions.                                          |
| `frontend/tests/unit/f4-motion-policy.test.ts`     | Guard all 11 F4 runtime files with no exemptions; verify CSS import and reduced motion.                                          |
| `frontend/tests/unit/receipt-track.test.tsx`       | Update moved import only.                                                                                                        |
| `frontend/tests/unit/f2-motion-policy.test.tsx`    | Update moved guarded path only.                                                                                                  |
| `frontend/tests/unit/motion-csp.test.tsx`          | Update moved scope mock only.                                                                                                    |
| `frontend/tests/e2e/fluid-receipts.spec.ts`        | 20 desktop/mobile native-browser cases.                                                                                          |
| `frontend/tests/e2e/evidence.spec.ts`              | Open the newly displayed card before the existing file assertions.                                                               |
| `frontend/tests/e2e/proposal-review.spec.ts`       | Open retained files after rejection; expect focus on the retained originating Review button.                                     |
| `docs/validation/fluid-f4.md`                      | This handoff and assertion ledger.                                                                                               |

LISTED CHANGES:

Line numbers below refer to the supplied base commit, `f2b0583`.

| Existing file and line                           | Change                                                                                                                                                                    |
| ------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `frontend/tests/e2e/evidence.spec.ts:242`        | Add an `Open receipt bundle` click before this unchanged Receipt files assertion. Upload now displays the requested new card instead of immediately displaying its files. |
| `frontend/tests/e2e/proposal-review.spec.ts:82`  | Add a `View receipt files` click before this unchanged Receipt files assertion. Rejection now collapses the card and exposes this recovery action.                        |
| `frontend/tests/e2e/proposal-review.spec.ts:239` | Change the focus target from the Receipts heading to the retained originating `Needs review: Synthetic receipt` button.                                                   |

All other existing evidence, proposal and transaction assertions remain unchanged. The three unit-file edits listed above change imports/paths only. No existing transaction e2e file or baseline capture file changed.

NEW TESTS:

- Card, composer and exact capture/upload-control origin selection; one CSSOM name per snapshot; prior-style restoration; duplicate DOM cards.
- Completion, failure, native-start exception, replacement, reduced-motion change, scope loss and unmount cleanup.
- Upload presentation waits for the existing refresh/read sequence, then captures the initiating control and sibling reflow.
- Both upload controls, queued → interpreting → review-required stages, gentle scale frames, processing-thumbnail replacement and files → Back retain the final stage. Exact metadata request counts remain asserted.
- Accepted upload remains accessible after its list refresh fails, including the files → Back round trip.
- Review close restores the existing trigger; reject removes presentation while preserving file access and existing reads.
- Composer scope loss cancels the pending snapshot. Deferred acceptance retains the edited outgoing form and prevents navigation after scope changes.
- Existing F2's 12 authoritative stage-mapping cases now exercise the shared mapping through its preserved export. Existing track tests continue to prove gentle timing, bounded scope cleanup and reduced motion.
- F4's motion-policy test covers every touched runtime file, the single CSS import, empty unknown stage and instant reduced motion.

UNIT RESULTS:

- `pnpm install --frozen-lockfile` — passed before implementation; no dependency/lockfile changes.
- `pnpm --filter frontend format:check` — passed.
- `pnpm --filter frontend lint` — passed.
- `pnpm --filter frontend typecheck` — passed.
- `pnpm --filter frontend test` — **77 files / 1,213 tests passed**, including all F4 motion-policy checks.
- Focused final receipt-journey/evidence-controller run — **2 files / 28 tests passed**.
- `git diff --check` — passed.

The four required frontend commands used this synthetic environment:

```sh
NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only
PEI_BACKEND_ORIGIN=http://127.0.0.1:8103
```

The unit runner emitted the existing Node local-storage-path and jsdom navigation warnings; no test failed. Independent reviewer `/root/f4_review` passed the final review after the thumbnail, upload-recovery lifetime, actual-card collapse and stale-list-stage findings were fixed.

E2E TESTS WRITTEN:

`frontend/tests/e2e/fluid-receipts.spec.ts` defines ten scenarios, discovered as **20 cases** across `desktop-chromium` and `mobile-chromium`:

- Camera capture and file upload each grow a card from their actual button, reflow an existing card, advance stages, open/close review, accept into the returned transaction and observe its saved wash and count refresh.
- Rejection checks the departing card's specific native collapse pseudo-element, sibling movement and retained receipt files.
- Today and New transaction each morph composer → draft → composer.
- Every scenario also runs with reduced motion and requires zero `document.startViewTransition` calls.

Instrumentation wraps the real browser API; ordinary-motion assertions require a ready native transition with the expected before/after element names, unique names, morph animations and cleanup. Stage assertions inspect the real WAAPI scale keyframes.

Discovery passed without starting a browser/server:

```sh
pnpm --filter frontend exec playwright test tests/e2e/fluid-receipts.spec.ts --list --reporter=list
```

Supervisor command after the supervisor prepares the synthetic build used by the existing Playwright configuration:

```sh
pnpm --filter frontend exec playwright test tests/e2e/fluid-receipts.spec.ts tests/e2e/evidence.spec.ts tests/e2e/proposal-review.spec.ts tests/e2e/transaction-evidence.spec.ts tests/e2e/transactions.spec.ts tests/e2e/fluid-history.spec.ts tests/e2e/fluid-foundation.spec.ts
```

DEVIATIONS / QUESTIONS:

- F1/F3's existing native `withViewTransition`, readiness coordination and morph/collapse CSS are reused. No new dependency, motion clock, infrastructure or ADR is needed.
- The upload's original POST → refresh → open-bundle/poll sequence remains. A presentation buffer keeps the list mounted until those reads finish. Loaded bundle results update only the matching already-loaded summary, so returning from files cannot revert its stage or thumbnail.
- Thumbnails remain owned and released by mounted image components; archival, offscreen, close and scope cleanup remain. The upload recovery fallback retains only the last accepted bundle within the current workspace view.
- Rejected cards are dismissed for the current visit; `View receipt files` preserves access and explicit Refresh restores the authoritative list. Evidence is not deleted or persistently filtered.
- Today's receipt-link navigation remains unchanged under the explicit Today edit restriction. Its shared DescribeIt composer receives the requested draft morph without a Today feature edit.
- Browser execution belongs to the supervisor under `codex-orchestrator/HANDOFF.md`: “write the spec, run unit/backend checks, then list the exact Playwright command for the supervisor to run.” No browser or build was run by this lead.
- No backend, Reports, Targets, environment, dependency or git-write changes. Today changes are confined to shared-track ownership/imports. No open product questions.

REMOTE RESULTS: n/a.

OPEN QUESTIONS: none.

COMMIT MESSAGE: `feat(frontend): add fluid receipt capture, review and settlement`

Skipped: browser execution and builds per HANDOFF/task; backend checks because there is no backend diff; all git writes remain with the supervisor.
Risk: native browser morphs, layout reflow and desktop/mobile recovery flows still require the supervisor's Playwright run.

## Supervisor browser follow-up: rejection feedback and upload control

STATUS: done (local regressions and independent review passed; supervisor browser rerun pending).

ROOT CAUSES:

1. F4 placed `Proposal rejected.` and the `View receipt files` button in the same text element. Playwright's exact-text lookup saw `Proposal rejected. View receipt files`. The notice now has its own span inside the existing status region, outside the collapsed list; it remains present while receipt files are opened. The frozen `evidence.spec.ts:340` fails at that text lookup, before its count assertion at line 342. The new real-controller/count-hook tests verify that settlement already sends exactly one count refresh and removes the card, including 503 replay; no speculative controller or transition change was made.
2. The native file pickers were visually clipped with `sr-only`, which still exposes them to accessibility queries. Chromium could therefore find the native picker and header button both named `Upload files`. Their wrapper now uses `hidden`; the single visible header button still opens the same labeled picker, preserving capture/multiple/accept attributes and upload origin.

FILES (this follow-up only):

- `frontend/features/evidence/evidence-view.tsx` — two markup changes: hidden native pickers and standalone rejection text.
- `frontend/tests/unit/receipt-journey.test.tsx` — five additive regression cases.
- `frontend/tests/e2e/fluid-receipts.spec.ts` — require exactly one globally accessible Upload files button, then click the originating capture-header control.
- `docs/validation/fluid-f4.md` — reproduction, assertion ledger and verification evidence.

LISTED CHANGES:

- No existing unit or frozen e2e assertion changed in this follow-up. The cumulative F4 exceptions remain the three base-line entries in the earlier ledger (`evidence.spec.ts:242`, `proposal-review.spec.ts:82` and `:239`).
- `frontend/tests/e2e/fluid-receipts.spec.ts:202` adds a global `Upload files` button count of one. The following click is scoped to `.receipt-capture-actions`. Existing native-transition, rejection-text, card-removal and count-refresh assertions remain unchanged.
- The five new unit cases are additive; no earlier receipt-journey assertion was relaxed or removed.

TESTS:

- Observed five failures before the two runtime edits: four direct/replayed rejection cases found the combined notice text, and the upload case found native pickers without a hidden ancestor. Count refresh and card removal assertions passed before the notice-text failure.
- Direct and 503-replayed rejection each run with a deferred native callback and with reduced motion. They assert the real count hook changes 1 → 0 through exactly one additional count request, the rejected card and dialog disappear, the standalone status text persists outside the list, file access remains, two bundle reads suffice, and reduced motion makes zero native calls.
- Upload regression checks one header button, hidden labeled pickers, and activation of each picker through its corresponding visible button.
- Focused receipt journey, review count, proposal review, receipt motion and F4 policy validation: **5 files / 64 tests passed**.
- Supervisor's preceding full browser run: **287 passed / 13 failed**, as reported. No browser was run by this lead; the browser command above remains the supervisor's rerun command.

UNIT RESULTS:

- Final `format:check`, `lint`, `typecheck` and full unit suite passed with the required synthetic environment above: **77 files / 1,218 tests passed**.
- `git diff --check` passed. Only the existing Node local-storage-path/jsdom navigation warnings were emitted.
- Independent follow-up review passed: the notice remains outside the collapsing list, visible header controls still activate the hidden pickers, and the global e2e assertion prevents the scoped click from concealing duplicates.

COMMIT MESSAGE: `feat(frontend): add fluid receipt capture, review and settlement`

Skipped browser execution, builds, backend checks and git writes under the existing scope.
Risk: the native browser rerun is still required; unit tests establish the rejection side effects and corrected markup, not native animation rendering.
