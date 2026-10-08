# Manual entry UI (PEI-025)

This guide covers the Transactions history, Detail, New transaction and Edit
transaction routes. Acceptance status and actual results are recorded separately
in [PEI-025 validation](../validation/pei-025.md).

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

## Live accessibility review

Use disposable synthetic records in an owned browser without saving authenticated
captures. Complete the journey with keyboard input: create, validation recovery,
category/split editing, save, edit, save, void, and retained History. Check named
Cancel-first dialogs, Tab containment, Escape and trigger/heading focus; row
addition/removal; linked error-summary focus; route/save heading focus; and
background lookup updates that preserve the current control.

With VoiceOver or an equivalent actual screen reader, verify spoken landmarks
and labels, precision errors and summary, selected categories, split add/remove,
blur/action balance announcements, Detail/History and void dialog/status/focus.
An accessibility tree, hover-only naming or generic role announcement does not
replace correct keyboard announcements. Record unobserved or incorrect speech
as an open gate. Apple's [cursor navigation commands](https://support.apple.com/guide/voiceover/navigation-commands-cpvokys04/mac)
can help distinguish keyboard focus from the VoiceOver cursor; changing system
settings is not a substitute for recording the actual result.

Inspect 320/360px phone, 768px tablet and 1440px desktop layouts, 200% browser
zoom/reflow, long names/notes, exact amounts and reduced motion. Confirm only one
History presentation is exposed at a time and controls remain usable without
horizontal clipping. Record the browser/device and any limits; these checks do
not certify deployment, all browsers or physical mobile hardware.
