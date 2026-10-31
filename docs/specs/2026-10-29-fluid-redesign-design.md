# Fluid redesign: "nothing appears from nowhere"

Date: 2026-10-29 · Status: approved by the user ("I like the direction. Please implement") · Supersedes the composition (not the palette) of `2026-10-20-frontend-redesign-design.md` (option D, D1–D4).
Reference prototype: `docs/design/prototypes/2026-10-29-fluid-redesign.html` (published at https://claude.ai/artifact/XwNk9vRqLmBWdNYgLQsP6w). It uses example data; copy its behaviour, never its data.

## 1. Idea

The user said the app feels rigid, with no transitions. The idea is that every view grows out of the element you touched, and money never blinks:

- a row stretches into its detail and shrinks back into it;
- a captured receipt becomes a card that travels through Reading, Understanding and Ready, opens into its review, and on Accept folds into its transaction;
- every figure rolls digit by digit from the value it last showed;
- pages slide in the direction you travel, and the selection lens slides between tabs.

## 2. Kept

- **Palette:** every option-D colour token in `frontend/app/globals.css :root`. One change: `--leaf-ink` deepens from `#2f5320` to `oklch(31% 0.072 137)` (≈ `#22401a`), so it passes 4.5:1 on `--leaf` as well as on `--leaf-soft`.
- **Type:** the system font. **Glass** stays on controls only (bars, tab bar, menus, switchers); content surfaces stay solid. Light only.
- **Behaviour:** routes, stores, controllers, API contracts, the exact-money rules, focus management, cooldowns, privacy and the session purge. Every test assertion is frozen except the ones each ticket lists by file and line. Never edit `frontend/tests/e2e/zz-baseline-capture.spec.ts`. No backend diff.

## 3. Changed system

- **Figures:** big money uses `ui-rounded, "SF Pro Rounded", -apple-system, system-ui, sans-serif` with `tabular-nums`. **Geist Mono is removed** (layout.tsx and globals.css), since mono labels were a generated-look tell.
- **Labels:** captions, table heads and readout labels use the body face, a step smaller, in sentence case, untracked. No tracked capitals, no small caps, no eyebrows.
- **Meta text:** never joined with middle dots (for example "2 files · Oct 18"). Use separate elements or a comma.
- **No card inside a card.** A list inside a panel is a tinted well or plain rows.
- **Weights:** 400, 600 and 700 only.

## 4. Motion system (`frontend/lib/motion.ts` owns every number)

- **Springs:** the user asked for "a tiny bit faster":
  - `snappy {0.26, 0.86}`: lens, selection, presses, panel settle;
  - `gentle {0.4, 1}`: digit roll, bars, progress tracks;
  - `fluid {0.34, 0.88}`: view-transition morphs and page slides.

  CSS gets `--ease-*` as `linear()` and `--dur-*` from `springSettle`, set once at the root. No hand-picked durations, no `cubic-bezier`, no timers that move things. Extend the D3/D4 motion-policy guard to cover every file these tickets add or change.
- **View transitions:** React's stable `ViewTransition` (react 19.3) and Next 16.3's built-in support (see `node_modules/next/dist/docs/01-app/02-guides/view-transitions.md`):
  - Route changes carry `transitionTypes` `nav-forward` or `nav-back` by tab order (Today, History, Receipts, Reports, Targets). Page content slides 24px and fades.
  - Header and tab bar are anchored (named, with no animation). The tab-bar lens is one named element that morphs between tabs.
  - Shared-element morphs use `share="morph" default="none"` on named pairs: row to detail, receipt card to review sheet, review sheet to saved transaction, composer to draft.
  - Set `::view-transition { pointer-events: none }`.
  - Same-route state changes (filters, list inserts and removals) use `startTransition`, so rows reflow instead of jumping.
- **Rolling figures:** a `RollingMoney` component replaces the count-up.
  - Each digit is a vertical strip that translates by its digit, staggered right to left, on `gentle`. It always rolls from the last value shown for that key, kept in an in-memory module map that is purged on session or ledger change, never in storage.
  - The accessible name is the final formatted value; the strips are `aria-hidden`. Formatting stays the exact-decimal `formatMoney`, and digits are characters of that string: no float maths. When the string changes shape, it swaps without rolling.
- **Bars and progress** animate `transform: scaleX()` only, from the previous value. Disclosure uses `grid-template-rows: 0fr` to `1fr`.
- **Reduced motion:** every view transition and roll resolves at once (durations 0), functional state still changes, and nothing slides.

## 5. Shell

- **Desktop (≥1024px):** a glass top bar.
  - Left: ledger switcher pill, which keeps today's switching behaviour.
  - Centre: a glass capsule with Today, History, Receipts (with the review-count chip), Reports and Targets, and a sliding lens.
  - Right: New and the leaf "Capture receipt", then the account menu.

  The sidebar goes. Every destination, accessible name and `aria-current` stays.
- **Phone:** a floating glass tab bar with Today, History, Receipts and Reports, plus the capture ring. Targets is reached from Today and from the desktop bar. The scroll-linked large title stays.

## 6. Screens

- **Today (`/`, new):** an overview of the selected ledger, using existing endpoints only.
  - The instrument: spent this month, large and rolling, with Money in and Net.
  - The "Describe a payment" composer (PEI-057).
  - "Waiting for you": receipt cards with their stage track.
  - "Latest": the first rows from the history API.
  - The month's target (reference only, no comparison).

  With no ledger selected, `/` keeps today's ledger picker, restyled. Each region has loading, empty, error and full states.
- **History:** rows morph into the detail panel and back. Filter changes and inserts or removals reflow. A just-saved row lands with a short `--leaf-soft` wash that fades.
- **Receipts:** the capture zone, and cards with a three-step track mapped from the authoritative bundle status:
  - Reading: queued, preprocessing, extracting;
  - Understanding: interpreting;
  - Ready: review_required with a pending id.

  Failed shows as a status. A new upload's card grows from the capture control. Review opens from the card (morph). Accept morphs into the returned transaction; Reject shrinks the card out.
- **Reports:** the month label slides in the direction of travel, figures roll and bars stretch. Content does not page-slide.
- **Targets:** the inline editor opens with the row-height reveal, and the saved figure rolls.
- **Sign-in:** the card morphs into the ledger pill on success; sign-out reverses it.

## 7. Tickets (one Codex lead each, in order; a supervisor review and full verification between them)

1. **F1 Foundation and shell:**
   - springs, CSS tokens and the motion-policy extension;
   - `RollingMoney` replacing the count-up everywhere;
   - global view-transition CSS, anchored bars, directional `transitionTypes` on all nav links and the sliding lens;
   - the new desktop top bar and phone tab bar;
   - Geist Mono removed, the label, meta and leaf-ink cleanups, and the sign-in morph.
2. **F2 Today:** the new `/` overview and the restyled ledger picker.
3. **F3 History and detail:** the row-to-detail morph, list reflow, edit and void in place, and the saved-row wash.
4. **F4 Receipts journey:** stage tracks, the card growing from capture, the card-to-review morph, Accept morphing into the transaction, Reject, and the composer-to-draft morph.
5. **F5 Reports and Targets:** month slide, rolling figures, bars, and the target reveal.

**Every ticket:**
- lists its changed assertions;
- adds unit tests and e2e coverage for its motion, with reduced motion included;
- passes format, lint, typecheck and unit tests.

The supervisor builds once with the synthetic env, runs the full Playwright suite on desktop and mobile, takes screenshots at 1440, 390 and 320, rebuilds the demo, and commits.
