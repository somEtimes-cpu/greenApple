# Manual entry UI (PEI-025)

This guide covers the Transactions history, Detail, New transaction and Edit
transaction routes. Acceptance status and actual results are recorded separately
in [PEI-025 validation](../validation/pei-025.md).

**Current review policy — 2026-10-16:** follow
[development coordination](../../CODEX_START_HERE.md#development-coordination)
and [ADR-0010](../adr/0010-pei-025-coordination-and-review-policy.md).
Standalone mandatory human keyboard-only/VoiceOver sign-offs are retired; the
optional observation guide below is not an acceptance gate. Labels, keyboard
operation, focus, announcements and automated accessibility regressions remain
required. **Human functional acceptance: NOT RUN.** No accessibility certification
or ticket acceptance is asserted. This guide does not authorize fixtures,
runtime or cleanup; Mac R2.1 remains **CLOSED BLOCKED**.

## Running locally

Use the installed locked Python, pnpm and Playwright dependencies. Follow
[frontend session setup](frontend-auth.md) for the provider and backend
configuration. Next reads `frontend/.env.local`; public provider settings are
embedded at build time. A changed backend/provider environment requires a new
build. Never place credentials, signing keys or database URLs in public settings.

The ordinary browser tests use these synthetic settings:

```sh
export NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co
export NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only
export PEI_BACKEND_ORIGIN=http://127.0.0.1:8103
export NEXT_TELEMETRY_DISABLED=1
make check-frontend
pnpm --filter frontend test:e2e
```

These tests mock provider and financial HTTP responses. They verify UI behavior,
not server authorization or persistence. Desktop Chromium and Pixel 7 emulation
are separate projects; emulation is not a real-device check.

## Real backend acceptance and privacy controls

Supply `PEI_TEST_DATABASE_URL` privately for a dedicated, empty, guarded local
PostgreSQL test database. Do not print its value. Use a **fresh database for each
pytest invocation**: downgrade to base leaves an empty Alembic version table,
which the strict empty-schema guard correctly rejects on reuse. Do not remove that
table to bypass the guard. These suites migrate and downgrade only their owned
test schema; never point them at application data.

```sh
uv lock --check
make lint-backend
make typecheck-backend
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests -q
# Supply another fresh guarded database before each of these explicit runners.
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_session_e2e.py -q
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/frontend_transaction_e2e.py -q
```

The explicit runners are outside normal `test_` discovery and remain mandatory.
They build Next against an ephemeral actual FastAPI listener. The financial
runner uses actual signed JWT verification, fresh database membership checks and
PostgreSQL writes, with a mocked SDK provider/JWKS transport. It does not contact
a live hosted Supabase project. Its independent database observer reconciles
only exact acknowledged parent/ledger/actor audit witnesses. Response IDs,
matching history entries and a cancelled HTTP response do not prove ownership.

For a focused financial privacy check, use another fresh guarded database:

```sh
uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_frontend_transaction_privacy.py -q
```

Run the parent controls, not the deliberate-failure child entry points directly.
Parents verify native failure/interrupt/exit/skip status, private stdout/stderr,
long/full traceback and show-locals/JUnit behavior, and restored baselines after
deliberate disclosure/artifact/suppressed-failure defects. Browser children must
actually fail; a passing deliberate-failure suite is a privacy-control failure.

Browser screenshots, traces, videos, HARs, storage dumps and raw error reports
must not be retained, including with synthetic authenticated fixtures. The safe
reporter emits counts and sanitized source locations. `preserveOutput: never`
removes per-test output after teardown, including late failures; the parent
scanner independently checks the remaining output tree. Keep private fixture
files in owned temporary directories with restrictive permissions.

The accepted process owner releases gates, stops its own workers/listeners,
waits for actual application work to finish, reconciles acknowledged writes and
then removes owned fixtures. Do not clean financial fixtures beneath a running
worker or kill unrelated processes. On uncertain cleanup, inspect exact ownership
before proceeding. Disposable container removal requires verified exclusive
ownership; no broad database/container cleanup is part of these instructions.

After real runners, rebuild with the ordinary synthetic settings above before
the ordinary browser suite. Their ephemeral upstreams are no longer usable.

## Entry and correction rules

- Money is a non-negative decimal magnitude with at most fifteen whole digits
  and four fractional digits. Exact strings and integer ten-thousandths avoid
  binary floating-point arithmetic. Direction carries inflow/outflow meaning.
- New entry defaults to money out/purchase, ledger currency and today's business
  date in the verified ledger timezone. An unusable browser timezone requires
  an explicit date. Optional exact time is separate, requires an offset and
  normalizes to UTC while retaining up to six fractional digits.
- Purchase requires outflow; income, refund and reimbursement require inflow.
  Transfer and adjustment permit either direction. Changing direction/kind keeps
  text for explicit correction; the UI does not invent a paired transfer or
  reimbursement relationship.
- Positive amounts require complete valid classification before saving. One
  category receives the full amount; Split keeps explicit amounts. Allocation
  sums must equal the total exactly. Unclassified is an explicit valid choice;
  assigning its remainder does not silently rescale other rows. Zero uses an
  empty allocation set after deliberate clearing where needed.
- Category loading failure blocks positive edits as well as creates. Payment
  method is optional; an absent method list is valid. Inactive saved category
  pairs and saved methods can be retained unchanged but cannot be newly chosen
  or altered into a different inactive pair.
- Detail displays saved allocations honestly even for legacy deficient or large
  sets. Current reference names are labels, not historical snapshots. Metadata
  edits omit unchanged allocation sets, preserving provenance and legacy sets;
  an explicit replacement must satisfy current rules. Unknown/unavailable
  references remain visible rather than being silently substituted.
  Deficient positive history must have valid classification before an edit can
  be saved, even when its metadata PATCH would otherwise omit allocations.
- PATCH sends only changed normalized fields; optional clears are explicit
  `null`. Void is bodyless and retains history. A confirmed void cannot be
  restored or edited through this UI.

## Uncertain saves and draft lifetime

An interrupted, malformed or server-failed create may already have committed.
The in-memory draft and submitted values remain available, ordinary Save stays
blocked, and History/Detail/paging/refresh/resume never replay the POST. A similar
history record is not proof that this attempt created it. Only the explicit,
cancel-first **Save as another transaction** confirmation can send a new create;
it may create a duplicate.

For uncertain PATCH, read the latest saved version before deliberately saving
reviewed changes; reading does not adopt it into the draft. For uncertain void,
read the latest state before a new confirmation. Concurrent changes use the
existing last-writer behavior: there is no optimistic version token or merge UI.
A save after a concurrent void fails and offers read-only review.

One tab owns one selected ledger and one memory-only draft. Drafts, financial
results and cursors are absent from browser persistence and navigation URLs.
Temporary verification failure hides protected results; terminal session loss,
account replacement, ledger revocation and sign-out purge scope. Same-ledger
role downgrade keeps the draft for read-only review/discard. Switching a dirty
ledger draft requires deliberate discard. Logout cannot roll back already
authorized server work. The existing SDK credential-storage exception remains
governed by ADR 0004; it does not authorize financial draft storage.

## Optional manual accessibility observations

For a separately authorized observation, use disposable synthetic records in an
owned browser without saving authenticated captures. Observe the journey with
keyboard input: create, validation recovery,
category/split editing, save, edit, save, void, and retained History. Check named
Cancel-first dialogs, Tab containment, Escape and trigger/heading focus; row
addition/removal; linked error-summary focus; route/save heading focus; and
background lookup updates that preserve the current control.

With VoiceOver or an equivalent actual screen reader, verify spoken landmarks
and labels, precision errors and summary, selected categories, split add/remove,
blur/action balance announcements, Detail/History and void dialog/status/focus.
An accessibility tree, hover-only naming or generic role announcement does not
replace correct keyboard announcements. Record unobserved speech as Not run or
Unable, and incorrect speech as an observed issue; no mandatory sign-off is
created. Apple's [cursor navigation commands](https://support.apple.com/guide/voiceover/navigation-commands-cpvokys04/mac)
can help distinguish keyboard focus from the VoiceOver cursor; changing system
settings is not a substitute for recording the actual result.

### Human keyboard and VoiceOver checklist

Allow **5–10 minutes after fixture setup**. This is a generated checklist, not a
completed review. Record keyboard and spoken-feedback results separately for
each row: **Pass**, **Fail** or **Unable**. Every row is currently **Not run**.
Pass requires the expected behavior to be observed; Unable means the screen,
focus, speech or input could not be reliably observed. Word order and role
phrasing may vary, but a control's meaningful name must be present.

If separately authorized, have the maintainer prepare one disposable headed
Chromium session using the
existing `provider`, `mockMe` and `financialResources` fixtures in
`frontend/tests/e2e/auth-support.ts` and `transaction-support.ts`, with the
ordinary synthetic settings above. Setup may authenticate and select the
synthetic ledger, then must hold at **Transactions** with **No transactions
recorded**. Categories are **Ordinary** and **Unclassified**, currency **USD**;
there must be no personal records or live provider/backend. Use the actual
running frontend, with trace/video/screenshots off and the existing safe
reporter/artifact policy. If this fixture is unavailable, record Unable rather
than substituting a personal ledger. The previous temporary session is closed.

Use keyboard app/window switching to bring that exact PEI window forward. It
must show **Personal Expense Intelligence**, the **Transactions** heading and
the empty History screen; **New Tab**, VoiceOver Utility and Codex are not the
test screen. Keep the mouse still throughout. Use Tab/Shift-Tab to reach the
named control, Return for links/submission, Space for buttons/radios, and
Space/arrows/Return for native selects. Do not click a control to recover a lost
keyboard journey. If keyboard access cannot reach it, record the limitation.

Here **VO** means the reviewer's configured VoiceOver modifier (normally
Control-Option or Caps Lock). Use VO-Right/Left to read content and VO-U for the
landmark rotor. If cursor attribution is unclear, record the ordinary Tab
announcement first, then use **VO-Shift-Fn-F4** to move the VoiceOver cursor to
keyboard focus and record that result separately. Fn requirements depend on the
Mac's function-key configuration. These commands follow Apple's
[navigation documentation](https://support.apple.com/guide/voiceover/navigation-commands-cpvokys04/mac).
Do not infer speech from a browser tree or mouse hover.

| Step / synthetic screen | Keyboard action | Expected focus, name and spoken content |
|---|---|---|
| 1. Empty History | Confirm the exact foreground PEI window; navigate its content with VO. | Transactions heading; main landmark; Transactions navigation containing Home/Transactions, with New transaction in the main toolbar. Confirm speech comes from this window before grading controls. |
| 2. History → New | Tab to New transaction; Return. Explore the form with VO, then resume Tab navigation. | New transaction heading receives focus; Manual transaction form is named. Visible keyboard focus follows each control. |
| 3. New fields | Reach Money out; use arrows to Money in and back to Money out. Choose Purchase in Transaction kind. Enter `0.3000`, `USD` and business date `2026-10-08`. | Named direction radios with checked state, Transaction kind with Purchase selected, Amount/Currency/Business date with required labels. Date can be entered using the native date segments. |
| 4. Category and split | Choose Ordinary in Category. Tab to Split across categories; listen before pressing Space. | Selected Ordinary and the selector label are spoken. Split across categories is announced with its name on keyboard focus; activation reveals Category 1 and Allocation amount 1. |
| 5. Split add/remove | Set Allocation amount 1 to `0.1000`; blur. Activate Add split. From Category 2, Tab to Remove allocation 2 and activate it. | Addition focuses Category 2; its name and new row are understandable. Removal focuses Category 1 and only row 1 remains. Named Add split/Remove allocation 2 controls; remaining balance is USD 0.2000. |
| 6. Incomplete Save | With only Ordinary `0.1000`, Tab to Save transaction; Return. Tab to the Allocations error link; Return. | Review transaction alert/summary receives focus and explains the exact allocation mismatch. The link moves focus to Category 1; draft remains and no Detail appears. |
| 7. Precision error | Return to Amount, replace with `0.30001`, then keyboard Save. Activate the Amount error link. Replace with `0.3`; Tab away. | Summary receives focus and names Amount plus the four-decimal limit; link focuses Amount with its error. Corrected amount becomes `0.3000` on blur. |
| 8. Exact balance | Activate Assign remainder to Unclassified. Listen to the update; inspect rows with VO. | Ordinary `0.1000` plus Unclassified `0.2000`; Total/Allocated USD 0.3000. Polite balance announcement conveys Balanced and USD 0.3000 without requiring hover. |
| 9. Save → Detail | Tab to Save transaction; Return. Read Detail using VO. | Transaction heading receives focus. Confirmed status, amount, direction/kind and both recorded allocations are readable with their labels. |
| 10. Edit and keyboard Save | Activate Edit transaction. Tab to Merchant (optional); Cmd-A, type `Keyboard closeout`, then Tab. Open More details; enter `Synthetic source` in Source (optional), then Tab. Continue by keyboard to Save transaction; Return. | Edit transaction heading receives focus. After each text edit, Tab reaches the next visible named control rather than staying in selected text or moving to browser chrome. Save remains named/reachable; Detail heading receives focus and both edited synthetic values are readable. |
| 11. Void cancellation | Tab to Void transaction; Space. Tab and Shift-Tab within the dialog, then Escape. | Dialog is named Void this transaction?; Cancel receives initial focus. Tab stays between named Cancel/Void transaction buttons. Escape closes it, restores focus to Void transaction and leaves Confirmed status. |
| 12. Void confirmation → History | Reopen Void transaction; Tab from Cancel to Void transaction; Space. Read status with VO, then keyboard-activate Back to history. | Dialog closes; Transaction heading receives focus because the removed trigger cannot. Voided status and retained-history explanation are readable; editing/void controls are absent. History heading receives focus and the synthetic row remains Voided. |

For any failure, report the step, exact keys, expected **static** control name,
actual safe phrase (for example “button”), and which focus was verified: visible
keyboard ring, VoiceOver cursor, or maintainer-observed DOM/browser AX focus.
Tool-selected text alone verifies none of those. A generic role is a confirmed
speech failure only after the exact window and corresponding focused control
are established; otherwise mark Unable. Record hover behavior separately and
never use it as a keyboard pass.

Return a text-only result such as `Step 4: keyboard Pass; speech Fail; Tab;
verified PEI window and Split across categories focus; heard "button".` Include browser,
macOS/VoiceOver versions if known. Do not include screenshots, recordings, raw
trees, transaction/ledger IDs, URLs with IDs, credentials or personal financial
values. The maintainer must stop the owned fixture, scan/remove its temporary
artifacts and verify local listeners close. Human reports must be added as a
separate dated result; generating this checklist establishes neither an observed
result nor human functional acceptance.

Inspect 320/360px phone, 768px tablet and 1000/1440/1536px desktop layouts, 200% browser
zoom/reflow, long names/notes, exact amounts and reduced motion. Confirm only one
History presentation is exposed at a time and controls remain usable without
horizontal clipping. Record the browser/device and any limits; these checks do
not certify deployment, all browsers or physical mobile hardware.

The neutral/pastel refresh uses cards below 1000px and a seven-column table at
1000px and above. Notes remain visible while More details is closed; alternate
counterparty and exact time are inside the disclosure. Discard draft retains its
explicit name and existing confirmation. These presentation changes do not
establish human functional acceptance or accessibility certification.
