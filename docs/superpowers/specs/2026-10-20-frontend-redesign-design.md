# Frontend redesign — WeekSync look on a Billow-style layout

Date: 2026-10-20 · Status: draft for user review · Supersedes `codex-orchestrator/DESIGN_BRIEF.md` ("calm paper ledger") once approved.
Mockup (approved direction, private): https://claude.ai/artifact/5ebeCd89sPfbP8Z8KNBUfJ — login, history + detail panel, reports, phone history.

## 1. Goal and decisions

Give the app a distinctive, warm look while keeping it fast, quiet and accessible. Presentation only: no backend, API, validation or financial-rule change.

Agreed with the user:
- Visual identity from weeksync.app: warm beige canvas, rounded off-white cards, monospace labels and navigation, dotted outlines, `{ bracket }` actions, one lime accent.
- Layout from Billow's product UI: sidebar with ledger switcher and grouped navigation with counts, tabs with counts, stat tiles, a right-hand slide-over panel.
- Light theme only for now. Dark mode is a later ticket.
- Motion: an animated dot field on the login screen only. Inside the app, small GSAP touches only. Lenis, Vanta and scroll-driven presentation are out of scope (future "personalized presentation" plan).
- uiverse.io is inspiration only; anything we like is rebuilt in `components/ui`.

## 2. Visual system (tokens in `globals.css`, exposed to Tailwind 4 via `@theme`)

Colours (text pairs meet WCAG AA 4.5:1; non-text UI boundaries ≥ 3:1):

| Token | Value | Use |
|---|---|---|
| `--canvas` | #CEC9C1 | page background behind cards |
| `--card` | #F7F5F1 | main content cards, sidebar items |
| `--surface` | #FFFFFF | lists, tiles, inputs, slide-over |
| `--sunken` | #EFEBE4 | count pills, tracks, selected row (#EFEBE3) |
| `--line` | #E4DFD6 | hairline card borders |
| `--control-line` | #9A9488 | input borders (≥ 3:1 on white) |
| `--ink` | #141413 | text, primary buttons, dotted outlines, bars |
| `--ink-muted` | #57534C | secondary text on card/surface |
| `--ink-muted-canvas` | #4D4943 | secondary text directly on canvas |
| `--accent` | #DFE296 | lime fills only (Net tile, chips, phone + button); never text colour |
| `--in` | #2E6B3F | money in |
| `--danger` | #A33A28 | void / destructive text |

Money out stays ink (never red). "Unclassified" uses `--ink-muted` and a muted bar (#8F897E).
Remove the dark-theme token overrides and set `color-scheme: light`.

Type: Geist (body, headings, all amounts) and Geist Mono (labels, navigation, section headings, bracket actions, chips), both via `next/font/google`.
Scale 11/12/13/14/15/18/28–30/34/40. Every amount uses `tabular-nums`. Monospace is never used for amounts or body text.

Shape: cards radius 24–28px, inner lists and tiles 18–20px, inputs 14px, buttons and chips fully round (999px).
Dotted outline: `2px dotted var(--ink)` on the desktop sidebar and receipt drop zones only.
Spacing keeps the 4px base.

Actions: primary = black pill, Geist Mono 600, label in braces (`{ Sign in }`, `{ + New transaction }`, `{ Edit }`). Secondary = outlined pill (`{ Filters }`). Quiet = text-only mono. Danger = quiet with `--danger` text ("Void transaction"). Icon-only buttons are 40–44px circles with `aria-label`.

Money display rules from the old brief §4 carry over unchanged: Decimal strings, never float maths; `+` and `--in` for inflows; transfers neutral with a tag; right-aligned; never wraps.

## 3. Motion

- Library: `gsap` (exact pinned version; free standard licence) for the app's small touches. CSS where CSS suffices.
- Allowed in-app motion (≤ 220ms, ease-out):
  - slide-over enter/exit (translate + fade);
  - list rows settling when filters, Load more or deletion change the list (GSAP Flip);
  - report and target totals counting up once on first load;
  - tab and selection highlight transitions.
- Login dot field (new `DotField` component): drifting dot grid masked away from the card, two dotted lines marching along curves, a slowly floating lime glow. CSS keyframes plus inline SVG; no WebGL, no three.js.
- `prefers-reduced-motion: reduce` turns all of the above off: static dot field, no count-up, instant panels. The login animation pauses while the tab is hidden and uses fewer elements below 640px.
- Motion never delays input. Stale-response and session rules in the stores are untouched.

## 4. Shell and navigation

- Desktop (≥ 1024px): left sidebar, 248px, in a dotted-outline rounded panel on the canvas. Top to bottom:
  - ledger switcher (black badge with initial, ledger name, currency · role);
  - `{ + New transaction }`;
  - "Ledger" group: History, Reports, Targets;
  - "Capture" group: Receipts;
  - account row at the bottom (email; menu holds Choose ledger and Sign out).
- Navigation items are mono with a dot marker: filled = current page, ring = other. The current page also gets a `--card` background and `aria-current="page"`.
- Receipts shows a lime "N to review" chip when bundles await review. If the existing bundles API cannot give that count cheaply, show an unnumbered lime dot. No backend change.
- Content sits in one `--card` panel (radius 28px) beside the sidebar.
- Mobile (< 1024px):
  - top bar: ledger pill (switcher), Refresh, account button;
  - content card with top corners rounded;
  - floating black pill tab bar: History · Reports · lime ＋ (new transaction) · Targets · Receipts.
  - Sign out lives in the account menu, never at the bottom of pages.

## 5. Screens

- **Login**: DotField background, centred card: mark, product name in mono, "Sign in", email and password fields, `{ Sign in }`. Ledger selection uses the same card style with ledgers as rows.
- **History**:
  - header row: title, `{ Filters }` (existing PEI-026 filters in a popover on desktop, a bottom sheet on mobile), Refresh;
  - Direction tabs All / Out / In with counts when the API already provides them, otherwise without counts;
  - day-grouped white list cards with merchant, mono meta (categories · payment method) and the amount; Kind tag only when not the default;
  - `{ Load more }`.
- **Transaction detail**: on desktop, opening a row shows a slide-over panel to the right of the list:
  - hero amount, merchant, date (and time if exact);
  - 2-column facts (Kind, Payment method, Currency, Notes);
  - Allocations with a lime "Balanced" chip;
  - receipt card with a dotted border;
  - `{ Edit }` and "Void transaction".

  The standalone `/transactions/[id]` route still works and renders the same panel content full-width. On mobile, a row opens the standalone page.
- **Create/Edit**: field order and allocation line from the old brief §7 are kept. Restyled: Direction as a segmented control; hero amount input; mono labels; sticky mobile action bar with `{ Save }` and quiet Discard; on desktop it opens in the slide-over from `{ + New transaction }`.
- **Reports**:
  - black pill month switcher;
  - three stat tiles, Money in / Money out / Net, with Net on the lime fill;
  - "Spending by category" as single-hue ink bars with direct labels, one section per currency;
  - "Money in by category" list.
- **Targets**: same card language; monthly reference targets per month and currency; inline edit; quiet "Set target". No spending comparison (PEI-028 scope).
- **Receipts + PEI-055 review**:
  - dotted drop zone (`{ Add receipt }`; camera capture on mobile);
  - bundle list with status chips (Processing · Needs review · Failed).
  - "Needs review" opens the proposal in the slide-over as a compact editable card, prefilled from the proposal:
    - amount, date, merchant, direction/kind, payment method;
    - allocations, with Unclassified allowed;
    - review reasons as one-line hints.
  - Actions: `{ Accept }` submits the reviewed transaction through the existing accept endpoint; "Reject" uses the reject endpoint. Item-level cleanup is not required.

## 6. Components (`frontend/components/ui`, built once, used everywhere)

- Restyle the existing ones: Button (primary / secondary / quiet / danger / icon), Field, MoneyInput, Money, SegmentedControl, ListRow, Card, Tag, Dialog, EmptyState, InlineNotice, TopBar, Navigation.
- Add:
  - SideNav;
  - TabBar (floating);
  - SlideOver (focus-trapped, Esc closes, returns focus to the opener);
  - CountTabs;
  - StatTile;
  - BarList;
  - MonthSwitcher;
  - Chip;
  - DotField (login only);
  - `lib/motion.ts` (GSAP helpers that respect reduced motion).

## 7. Copy and accessibility

- Copy rules from the old brief §8 carry over: sentence case, verbs on buttons, rules surfaced only when relevant.
- Braces wrap only primary and secondary action labels. The accessible name is the bare verb: `aria-label="Sign in"` when the visible text is `{ Sign in }`. Existing test selectors keep working.
- Accessibility from the old brief §9 still holds:
  - keep the existing labels and roles that tests use;
  - contrast as in §2;
  - touch targets ≥ 44px;
  - visible focus (2px ink outline, 2–3px offset);
  - panels and sheets are real dialogs or regions with labels;
  - nav uses `aria-current`; tabs use `role=tab` and `aria-selected`.

## 8. Non-goals

Backend, API or schema changes · dark mode · Lenis, Vanta, WebGL, scroll-driven sections · illustrations · new features beyond PEI-055 · changes to store logic (R05b owns that) · editing `frontend/tests/e2e/zz-baseline-capture.spec.ts`.

## 9. Delivery (one Codex ticket each; Claude reviews; behaviour-preserving)

1. **D1 Foundation**:
   - tokens, fonts, light-only;
   - restyled and new components;
   - shell (SideNav, TopBar, TabBar);
   - `lib/motion.ts` + `gsap`;
   - Login and ledger select with DotField.
2. **D2 History, detail and create/edit**: slide-over on desktop, standalone routes kept, Flip on list changes.
3. **D3 Reports and Targets**: tiles with count-up, BarList, MonthSwitcher.
4. **D4 Receipts and PEI-055**: drop zone, bundle list, review card with accept/reject; Receipts nav review indicator.

Each ticket must pass:
- format:check, lint, typecheck, unit tests and build;
- Playwright on desktop and mobile;
- a screenshot review against the mockup at 1440px and 390px.

Test expectations change only where visible text or structure deliberately changed; each such change is listed in the hand-off. D4 adds Playwright coverage for accept and reject plus unauthorized access on the review path.
If R05b lands first, D2–D4 build on its stores; otherwise they use the current stores unchanged.

## 10. Risks

- Monospace density on small screens: limited to labels and navigation; amounts stay sans.
- Lime fills carry no text meaning on their own; status chips always include words.
- The sidebar review count may not be available without a backend change, so the unnumbered dot is the accepted fallback.
