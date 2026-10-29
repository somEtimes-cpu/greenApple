# Fluid F1 handoff

STATUS: done (implementation and local validation; supervisor browser verification pending)

SUMMARY: F1 spring tokens, exact-character rolling figures, desktop glass navigation, phone tabs, directional page transitions and selection lens implemented. Today still routes to `/`; phone Targets is in Account. No backend, environment, auth-provider or git writes. Sign-in morph uses the explicitly permitted exception below.

FILES:

- `frontend/app/auth-view.tsx` — Ledger metadata commas; reuse the existing identical retry cooldown hook so the motion guard needs no timer exemption.
- `frontend/app/globals.css` — Fluid shell, lens, view transitions, rounded figures, sentence-case readouts, palette change and spring-derived durations.
- `frontend/app/layout.tsx` — Remove Geist Mono; server-render nonce-authorized motion CSS; mount scope purge subscription.
- `frontend/components/app-shell.tsx` — Replace sidebar with top navigation; key directional page transition by route.
- `frontend/components/icon.tsx` — Today icon.
- `frontend/components/ui/instrument-panel.tsx` — Use RollingMoney with stable metric keys.
- `frontend/components/ui/navigation.tsx` — Approved tab order, active lens, direction mapping and retained accessible names.
- `frontend/components/ui/top-bar.tsx` — Ledger pill, desktop capsule, New, capture and phone Targets account link.
- `frontend/features/evidence/evidence-view.tsx` — Meta-string comma cleanup.
- `frontend/features/evidence/transaction-evidence.tsx` — Meta-string comma cleanup.
- `frontend/features/reports/monthly-report.tsx` — Stable report metric key across month remounts.
- `frontend/features/targets/monthly-targets.tsx` — Meta-string comma cleanup.
- `frontend/features/transactions/allocation-editor.tsx` — Meta-string comma cleanup.
- `frontend/features/transactions/history.tsx` — Stable History metric key across remounts.
- `frontend/features/transactions/transaction-form.tsx` — Meta-string comma cleanup.
- `frontend/lib/motion.ts` — F1 springs, precomputed CSS and roll timing; remove unused countUpMoney.
- `frontend/tests/e2e/shell.spec.ts` — F1 assertion updates or new coverage listed below.
- `frontend/tests/e2e/targets.spec.ts` — F1 assertion updates or new coverage listed below.
- `frontend/tests/e2e/transaction-support.ts` — New transaction now lives in the shared top bar.
- `frontend/tests/e2e/transactions.spec.ts` — F1 assertion updates or new coverage listed below.
- `frontend/tests/unit/auth-view.test.tsx` — F1 assertion updates or new coverage listed below.
- `frontend/tests/unit/d3-motion-policy.test.ts` — F1 assertion updates or new coverage listed below.
- `frontend/tests/unit/d4-motion-policy.test.ts` — F1 assertion updates or new coverage listed below.
- `frontend/tests/unit/design-tokens.test.ts` — F1 assertion updates or new coverage listed below.
- `frontend/tests/unit/evidence-view.test.tsx` — F1 assertion updates or new coverage listed below.
- `frontend/tests/unit/instrument-panel.test.tsx` — F1 assertion updates or new coverage listed below.
- `frontend/tests/unit/monthly-report-view.test.tsx` — F1 assertion updates or new coverage listed below.
- `frontend/tests/unit/monthly-target-security.test.tsx` — F1 assertion updates or new coverage listed below.
- `frontend/tests/unit/motion.test.ts` — F1 assertion updates or new coverage listed below.
- `frontend/tests/unit/transaction-allocation-editor.test.tsx` — F1 assertion updates or new coverage listed below.
- `frontend/tests/unit/ui-foundation.test.tsx` — F1 assertion updates or new coverage listed below.
- `frontend/components/ui/rolling-money.tsx` — Exact-character strips, accessible final value, reduced motion, remembered values and cancellation.
- `frontend/components/ui/rolling-money-scope.tsx` — Purge on workspace scope changes before React notification and on teardown.
- `frontend/tests/unit/rolling-money.test.tsx` — F1 assertion updates or new coverage listed below.
- `frontend/tests/unit/fluid-shell.test.tsx` — F1 assertion updates or new coverage listed below.
- `frontend/tests/unit/f1-motion-policy.test.ts` — F1 assertion updates or new coverage listed below.
- `frontend/tests/unit/motion-csp.test.tsx` — F1 assertion updates or new coverage listed below.
- `frontend/tests/motion-policy.ts` — Unchanged D3/D4 guard extracted for shared F1 coverage.
- `frontend/tests/e2e/fluid-foundation.spec.ts` — F1 assertion updates or new coverage listed below.
- `frontend/tests/FLUID_F1_HANDOFF.md` — review ledger and supervisor commands.

LISTED CHANGES (original line numbers at `1b95050`; all other existing assertions are unchanged):

1. `frontend/tests/unit/design-tokens.test.ts:22`: leaf ink `#2f5320` → `oklch(31% 0.072 137)`.
2. `frontend/tests/unit/auth-view.test.tsx:250`: role / currency / timezone middle dots → commas.
3. `frontend/tests/unit/transaction-allocation-editor.test.tsx:86`: allocation balance middle dot → comma.
4. `frontend/tests/unit/transaction-allocation-editor.test.tsx:101`: partial allocation middle dot → comma.
5. `frontend/tests/unit/transaction-allocation-editor.test.tsx:106`: over-allocation middle dot → comma.
6. `frontend/tests/unit/transaction-allocation-editor.test.tsx:115`: maximum exact balance middle dot → comma.
7. `frontend/tests/unit/transaction-allocation-editor.test.tsx:119`: invalid-currency fallback balance middle dot → comma.
8. `frontend/tests/unit/evidence-view.test.tsx:444`: phone History / Reports / Targets / Receipts → Today / History / Receipts / Reports.
9. `frontend/tests/unit/ui-foundation.test.tsx:46`: sidebar assertion scope → top bar (Reports current state and Receipts href remain the same).
10. `frontend/tests/unit/ui-foundation.test.tsx:47`: Ledger group caption → named Transactions capsule.
11. `frontend/tests/unit/ui-foundation.test.tsx:48`: Capture group caption → Today link to `/`.
12. `frontend/tests/unit/ui-foundation.test.tsx:49`: sidebar ledger link title → top-bar ledger link, same title.
13. `frontend/tests/unit/ui-foundation.test.tsx:61`: Capture before New transaction → New before Capture, preserving the New transaction accessible name.
14. `frontend/tests/unit/ui-foundation.test.tsx:223`: two New transaction links → one shared top-bar link.
15. `frontend/tests/unit/ui-foundation.test.tsx:256`: sidebar remains in entry mode → desktop capsule remains.
16. `frontend/tests/unit/ui-foundation.test.tsx:401`: old four-destination order on both surfaces → four phone tabs / five desktop tabs in approved order.
17. `frontend/tests/unit/monthly-target-security.test.tsx:423`: one Targets link during entry → desktop and account links, same href; draft/security assertions unchanged.
18. `frontend/tests/unit/monthly-report-view.test.tsx:445`: six initial count-up frames → zero; first figures show their final value. Late-response rejection and cancellation assertions remain.
19. `frontend/tests/unit/instrument-panel.test.tsx:78`: one initial count-up frame → no initial roll.
20. `frontend/tests/unit/instrument-panel.test.tsx:85`: old frame removed on replacement → old digit animation cancelled.
21. `frontend/tests/unit/instrument-panel.test.tsx:86`: one replacement frame → one roll per value change, two after two changes.
22. `frontend/tests/unit/instrument-panel.test.tsx:88`: no pending frames after unmount → both rolls cancelled.
23. `frontend/tests/unit/motion.test.ts:40`: count-up final string for four exact edge amounts → identical formatted-string and accessible-name checks in RollingMoney tests.
24. `frontend/tests/unit/motion.test.ts:49`: reduced-motion count-up final string → immediate final-string/name and no-roll checks in RollingMoney tests.
25. `frontend/tests/unit/motion.test.ts:63`: cancelled count-up leaves final string → RollingMoney final name and stable CSS final digit positions.
26. `frontend/tests/unit/motion.test.ts:64`: no count-up timers after cancellation → all digit animations cancelled on unmount/replacement.
27. `frontend/tests/unit/motion.test.ts:80`: reduced motion during a count-up ends on final string → reduced-motion change cancels active rolls immediately, final accessible value retained.
28. `frontend/tests/unit/motion.test.ts:81`: no timers after reduced-motion activation → every active strip animation cancelled.
29. `frontend/tests/e2e/targets.spec.ts:46`: selected September metadata middle dot → comma.
30. `frontend/tests/e2e/targets.spec.ts:119`: selected October metadata middle dot → comma.
31. `frontend/tests/e2e/transactions.spec.ts:1268`: live allocation balance middle dot → comma.
32. `frontend/tests/e2e/shell.spec.ts:119`: New transaction in phone top bar / desktop nav → shared top bar.
33. `frontend/tests/e2e/shell.spec.ts:124`: phone tabs / desktop sidebar visibility → phone tabs / desktop capsule visibility.
34. `frontend/tests/e2e/shell.spec.ts:157`: sidebar sticky position → top bar sticky position.
35. `frontend/tests/e2e/shell.spec.ts:158`: sidebar top 12px → top bar top 12px.
36. `frontend/tests/e2e/shell.spec.ts:163`: sidebar height equals viewport minus 24px → horizontal capsule height under 80px.
37. `frontend/tests/e2e/shell.spec.ts:190`: Receipts assertion's desktop locator sidebar → desktop capsule; accessible-name assertion unchanged.
38. `frontend/tests/e2e/shell.spec.ts:247`: phone-only 44px link height → both surfaces have a real 44px link height.
39. `frontend/tests/e2e/shell.spec.ts:250`: desktop 44px pseudo-element target → same real 44px link-height check.

Non-assertion test changes: D3/D4 use the same extracted guard without weakening it; Targets e2e navigation at original lines 40, 103 and 109 opens Account on phone; New transaction helper targets the shared top bar. Count-up fixtures now exercise digit animations and purge memory between tests.

META STRINGS CHANGED (original source lines):

1. `frontend/app/auth-view.tsx:257`: ledger role, currency and timezone.
2. `frontend/features/transactions/transaction-form.tsx:350`: retained category, currency and allocation amount.
3. `frontend/features/transactions/allocation-editor.tsx:27`: allocated total and remaining/over balance.
4. `frontend/features/targets/monthly-targets.tsx:135`: selected month and currency.
5. `frontend/features/evidence/transaction-evidence.tsx:17`: attached bundle file count and date.
6. `frontend/features/evidence/evidence-view.tsx:145`: upload formats and file limit.
7. `frontend/features/evidence/evidence-view.tsx:460`: receipt file count and date.

NEW TESTS:

- RollingMoney: four exact edge strings, accessible final value, decorative characters, same-shape changes, right-to-left stagger, shape changes, reduced motion, live preference changes, key isolation, remount memory, scope purge and unsubscription.
- Spring values/endpoints and generated CSS; proxy nonce integration with server-rendered root markup.
- All 25 tab-direction pairs, nested/same-tab routes, names/hrefs/order/current state, active lenses and phone Account Targets.
- Full F1 runtime allowlist plus the whole stylesheet; D3/D4 keep the same guard and self-tests. Directional wrapper/default and reduced-motion CSS covered.

UNIT RESULTS:

- `pnpm --filter frontend format:check` → passed.
- `pnpm --filter frontend lint` → passed.
- `NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only PEI_BACKEND_ORIGIN=http://127.0.0.1:8103 pnpm --filter frontend typecheck` → passed.
- `pnpm --filter frontend test` → 67 files, 1,062 tests passed.
- Test-first failures observed for new spring values, absent RollingMoney, absent shell capsule and direction mapping.

E2E TESTS WRITTEN:

`frontend/tests/e2e/fluid-foundation.spec.ts` has five tests (ten cases across the configured desktop/mobile projects): root CSS with scripts blocked before hydration; shell/lens/anchoring/direction/reduced motion at 1440/1024/390/320; exact rolling updates and live reduced-motion cancellation. Existing shell, Targets and transaction tests updated only as listed.

Supervisor command, after the supervisor's synthetic build:

```sh
pnpm --filter frontend exec playwright test tests/e2e/fluid-foundation.spec.ts tests/e2e/shell.spec.ts tests/e2e/login-motion.spec.ts tests/e2e/targets.spec.ts tests/e2e/reports.spec.ts tests/e2e/transactions.spec.ts
```

Then run the full Playwright suite and screenshots as specified by the ticket. No Playwright or builds were run by this lead.

CSP NOTE:

`lib/motion.ts` computes one immutable `:root{...}` CSS string from `springLinear` / `springSettle` at module initialization. `app/layout.tsx` places it in `<style id="motion-tokens" nonce={requestNonce}>` in the server-rendered head, using the nonce supplied by `proxy.ts`. There is no root style attribute or hydration-time variable assignment. RollingMoney final positions come from CSS data-digit selectors; moving strips use the native animation API. The unit test verifies the actual proxy policy authorizes the emitted nonce; pre-hydration computed-style/browser enforcement coverage is written for the supervisor.

DEVIATIONS / QUESTIONS:

- Allowed sign-in morph exception: `AuthProvider` uses `useSyncExternalStore` (line 111) and synchronous observer/private-state cleanup. A button-level `startTransition` cannot make external-store commits transitional. Deferring those commits or retaining an old authenticated tree would change auth-provider semantics and synchronous logout privacy. No auth flow/state semantics changed.
- Existing ambient login dot-field durations are now gentle-spring-derived multiples in `lib/motion.ts`, so the whole-stylesheet guard has no timing exemption; ambient drift remains linear.
- Browser visual/transition behavior and human acceptance remain unverified until supervisor execution. No backend tests were run because there is no backend diff. No other ADR-worthy deviation identified.

REMOTE RESULTS: n/a.

OPEN QUESTIONS: none.

COMMIT MESSAGE: `feat(frontend): add fluid F1 motion foundation and navigation shell`

## Supervisor follow-up: native navigation and long figures

STATUS: done (browser verification remains with the supervisor).

SUMMARY:

- Shell links now invoke the native View Transition API through a persistent root coordinator. Navigation waits for the destination pathname commit and one animation frame, with a 1500 ms release watchdog and cleanup for replacement, unmount and failure.
- Page direction uses `data-nav`; the existing direction mapping, named lens, anchored bars, reduced-motion policy and nonce-delivered spring tokens remain. The unused React page boundary and Link `transitionTypes` props are removed.
- `withViewTransition(update)` provides native same-route snapshots with synchronous React updates and immediate unsupported/reduced-motion fallbacks.
- Rolling figures use inline containers with normal white-space and character-level wrapping; exact accessible names, selection text and digit animation logic remain unchanged.

FILES (this follow-up only):

- `frontend/lib/navigation-transition.tsx` — new root coordinator and same-route helper.
- `frontend/app/layout.tsx` — mount the coordinator once above the route tree.
- `frontend/components/ui/navigation.tsx` — shared Next Link click interception using the existing direction mapping.
- `frontend/components/ui/top-bar.tsx` — use the shared link, preserving account-menu handlers.
- `frontend/components/app-shell.tsx` — remove the React page boundary.
- `frontend/app/globals.css` — name page snapshots, select direction through `data-nav`, restore long-figure wrapping.
- `frontend/tests/unit/navigation-transition.test.tsx` — new native navigation and state-update regression coverage.
- `frontend/tests/unit/rolling-money.test.tsx` — wrapping regression.
- `frontend/tests/unit/fluid-shell.test.tsx` — verify each shell link dispatches the mapped direction.
- `frontend/tests/unit/f1-motion-policy.test.ts` — cover the coordinator, native selectors and narrowly allow only the route-release watchdog.
- `frontend/tests/unit/motion-csp.test.tsx` — neutral coordinator mock; existing CSP assertions unchanged.
- `frontend/tests/e2e/fluid-foundation.spec.ts` — record native calls from page startup, actual directional slides/lens animations at each viewport and zero reduced-motion calls.
- `docs/validation/fluid-f1.md` — append this follow-up without rewriting the original assertion ledger.

LISTED CHANGES (additions only; line numbers refer to the files before this follow-up):

40. `frontend/tests/unit/fluid-shell.test.tsx:62`: forwarded `transitionTypes` equals the mapping → each shell link intercepts a plain click and calls native navigation with the mapped direction.
41. `frontend/tests/unit/f1-motion-policy.test.ts:30`: no timer call anywhere → same guard, with exactly one `setTimeout(release, 1500)` allowed only in the navigation coordinator. A new test rejects other timers, durations, files and duplicate watchdog calls.
42. `frontend/tests/unit/f1-motion-policy.test.ts:39`: React boundary keyed by route → no React boundary, with `.app-content` named `page` in CSS.
43. `frontend/tests/unit/f1-motion-policy.test.ts:40`: React boundary `default="none"` → root-mounted native coordinator and directional page selectors gated by `data-nav`.
44. `frontend/tests/unit/f1-motion-policy.test.ts:41`: two React `nav-forward` mappings → forward old/new page CSS selectors.
45. `frontend/tests/unit/f1-motion-policy.test.ts:42`: two React `nav-back` mappings → back old/new page CSS selectors.
46. `frontend/tests/e2e/fluid-foundation.spec.ts:167`: recorded React `nav-forward` type → native calls recording `data-nav="forward"`, plus actual page/lens animations at every tested viewport.
47. `frontend/tests/e2e/fluid-foundation.spec.ts:168`: recorded React `nav-back` type → native calls recording `data-nav="back"`, plus actual page/lens animations at every tested viewport.
48. `frontend/tests/e2e/fluid-foundation.spec.ts:173`: reduced-motion transitions have no slide and zero duration → zero native calls and zero ready-transition records.

No existing long-amount assertion was changed: `reports.spec.ts:563` and `transactions.spec.ts:1404` remain frozen. Other existing assertions remain unchanged. The CSP test only gains a provider mock; the money e2e probe uses a pre-change roll-count baseline after moving instrumentation to `addInitScript`.

NEW/CHANGED TESTS:

- 17 native coordinator/helper cases: snapshots precede push; destination commit plus frame; forward/back direction; 1500 ms watchdog; replacement/unmount; rejected and synchronously failed starts; unsupported/reduced/same-path fallbacks; all modifier keys and middle click; keyboard-generated click; synchronous state updates in supported/unsupported/reduced modes.
- Wrapping regression checks inline containers, normal white-space, `overflow-wrap: anywhere` and inline-block character cells. Existing exact-value, selection-text, accessibility, animation, purge and reduced-motion tests pass unchanged.
- F1 guard covers the new module, native CSS/root wiring and the watchdog's exact exemption. Shell tests check actual click dispatch for every existing destination.
- Browser probe is installed before page navigation. Shell coverage requires actual native calls and successful forward/back page/lens animations at 1440, 1024, 390 and 320 px; bars remain anchored and reduced motion makes zero native calls.

UNIT RESULTS:

- Test-first: the new navigation suite failed on the absent module; the wrapping regression failed on `inline-flex` before implementation.
- `pnpm --filter frontend format:check` → fails only on the supervisor's protected `tests/e2e/zz-vt-probe.spec.ts`; it was not edited.
- `pnpm --filter frontend exec prettier --check . '!tests/e2e/zz-vt-probe.spec.ts'` → passed.
- `pnpm --filter frontend lint` → passed.
- `NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only PEI_BACKEND_ORIGIN=http://127.0.0.1:8103 pnpm --filter frontend typecheck` → passed.
- `pnpm --filter frontend test` → 68 files, 1,082 tests passed.
- `git diff --check` → passed.

REMOTE RESULTS: n/a. OPEN QUESTIONS: none.

COMMIT MESSAGE (all F1): `feat(frontend): add fluid shell, rolling money and native transitions`

No browser tests, builds, demo restarts or git writes were performed. Browser behavior remains pending supervisor verification; both supervisor scratch specs and all environment files remain untouched. The previously documented sign-in morph exception remains unchanged.
