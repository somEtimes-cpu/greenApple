# Frontend redesign — "quiet-luxury cockpit" (Apple-aligned)

Date: 2026-10-20 (revised: option D accepted) · Status: draft for user review · Supersedes `codex-orchestrator/DESIGN_BRIEF.md` ("calm paper ledger") and the first draft of this spec (WeekSync look).
Mockup (private): https://claude.ai/artifact/5ebeCd89sPfbP8Z8KNBUfJ. The accepted direction is row D (`D-History`, `D-Phone`). Login motion is from `Main`.
Mood board (user's): a supermarket aisle (where capture happens); a cream/walnut/chrome car interior with green outside (control, quiet luxury, liveliness); a warm classroom with a green chalkboard (calm, freedom); clear metallic glasses (modern, transparency, efficient elegance).

## 1. Goal and decisions

Give the app a calm, premium, Apple-aligned look that makes the user feel in control of their money. Capture must be effortless in a busy store. Presentation only: no backend, API, validation or financial-rule change.

Agreed with the user:
- Align with Apple's design language because a native iPhone app (SwiftUI) is the likely mobile future. The web app should feel like its sibling: same colours, spacing, wording and screen structure. It does not need to copy every system effect.
- Liquid Glass only on the **controls layer**: tab bar, top bar and toolbars, sidebar, slide-over panels, sheets, menus, floating buttons. Content (lists, cards, money) stays solid.
- Layout patterns kept from Billow: sidebar with ledger switcher and grouped navigation, tabs with counts, slide-over detail panel.
- WeekSync beige, monospace UI, `{ }` labels and dotted outlines are dropped.
- Light theme only. Dark mode is a later ticket.
- Motion: an animated dot field on login only. Small GSAP touches in-app. No Lenis, Vanta or scroll-driven sections.
- Custom dashboards (user-arranged summary cards) are a later product ticket after Reports, not part of this redesign.

## 2. Visual system (tokens in `globals.css`, exposed to Tailwind 4 via `@theme`)

Colours (text pairs ≥ 4.5:1, measured):

| Token | Value | Use |
|---|---|---|
| `--canvas` | #EFEAE0 | page background (ivory leather) |
| `--card` | #FBF8F2 | grouped lists, cards |
| `--surface` | #FFFFFF | inner lists in panels, inputs |
| `--sunken` | #E6DFD2 | monogram circles, tracks, segmented background (or `rgba(30,27,22,.07)`) |
| `--line` | #E2DACB | hairlines and separators |
| `--ink` | #1E1B16 | text, espresso primary buttons |
| `--ink-muted` | #6A6257 | secondary text (5.7:1 on card, 5.0:1 on canvas) |
| `--walnut` | #7A5A3F | section titles, monogram letters, small captions (5.2:1 on canvas) |
| `--in` | #3F6B2A | money in, green text (5.9:1 on card) |
| `--leaf` | #7FB24A | capture button and primary capture action fill (ink on it 6.7:1); never text |
| `--leaf-soft` / `--leaf-ink` | #DCE8C8 / #2F5320 | selected nav lens, success chips ("Balanced", "3 to review") |
| `--instrument` | #16181A | dark summary panels |
| `--instrument-ink` | #F2EDE3 | figures on instrument panels |
| `--instrument-label` | #A8B0A0 | readout labels |
| `--instrument-glow` | #9CCB6B | positive figure on instrument (e.g. Net) |
| `--silver` | rgba(140,146,156,.55) | glass rims, secondary button outline (#B8BCC2 solid) |
| `--danger` | #A33A28 | void / destructive text |
| `--danger-soft`, `--warn`, `--warn-soft` | #F6E3DF, #9A6B12, #F5ECD9 | carried over for notices |

Money out is ink, never red. "Unclassified" uses `--ink-muted`. Remove the dark-theme token overrides and set `color-scheme: light`.

Type:
- The system font stack (`-apple-system, BlinkMacSystemFont, system-ui, "Segoe UI", sans-serif`) renders SF Pro on Apple devices. SF Pro and SF Symbols are never shipped: their licence restricts them to Apple platforms.
- Geist Mono (`next/font/google`) is used only for small uppercase **readout labels** on instrument panels.
- Scale: large title 34/700, title 28/700, headline 17/600, body 17 phone / 16 desktop, subhead 15, footnote 13, caption 11–12. Every amount is `tabular-nums`, never mono.
- Section titles: 15/600 in `--walnut`, sentence case ("Today", "Ledger", "Allocations").

Shape:
- Grouped lists radius 22; panels and sheets 28; inner lists 18; buttons, chips and segmented controls 999; monograms are circles.
- 4px spacing base. Row minimum height 60px (desktop) / 62px (phone).

Liquid Glass recipe (one `.glass` utility; no SVG refraction because Safari can't render it):
- `background: linear-gradient(180deg, rgba(255,255,255,.62), rgba(251,248,242,.34))`
- `backdrop-filter: blur(16px) saturate(150%)` (with the `-webkit-` prefix)
- `border: 1px solid rgba(255,255,255,.9)`
- `box-shadow: 0 0 0 .5px var(--silver), 0 12px 32px rgba(30,27,22,.14), inset 0 1px 0 rgba(255,255,255,.95)`
- `.glass-strong` (text-heavy panels) uses `rgba(255,255,255,.86)` → `rgba(251,248,242,.74)`.
- `@media (prefers-reduced-transparency: reduce)` makes glass solid `--card` with no blur.
- Text on glass is always `--ink` or `--ink-muted`. Glass is never full-screen; at most the sidebar, a panel and a few controls at once.

Actions:
- **Capture** (primary capture action): `--leaf` fill, ink label and camera icon.
- **Primary**: espresso pill (`--ink` fill, `--instrument-ink` text), e.g. Edit, Save, Sign in.
- **Secondary**: 1px `#B8BCC2` outline pill.
- **Quiet**: text only.
- **Danger**: quiet with `--danger` text.
- **Icon buttons**: 44px glass circles with `aria-label`.

Money display rules from the old brief §4 carry over unchanged.

## 3. Motion

- `gsap` (exact pinned version) for:
  - the slide-over panel entering and leaving;
  - list rows settling (Flip);
  - instrument figures counting up once on first load;
  - selection highlights.
  
  All ≤ 220ms, ease-out. CSS wherever CSS suffices.
- Login `DotField`: drifting dot grid in espresso at low opacity, two silver dotted trails, a slow `--leaf` glow. CSS keyframes plus inline SVG; pauses while the tab is hidden; fewer elements below 640px.
- `prefers-reduced-motion: reduce` turns all motion off. Motion never delays input.

## 4. Shell and navigation

- **Desktop (≥ 1024px)**: floating glass sidebar (260px, radius 26, 12px from the edges). Top to bottom:
  - ledger switcher: espresso rounded-square badge with the initial in `--instrument-glow`, ledger name, "currency · role";
  - "Ledger" group: History, Reports, Targets;
  - "Capture" group: Receipts with a `--leaf-soft` "N to review" chip (if the count isn't cheaply available from the existing bundles API, an unnumbered dot; no backend change);
  - at the bottom: **Capture receipt** (leaf) and **New transaction** (secondary).
  
  Nav items: system font 15px with an icon. The current one gets the `--leaf-soft` lens, `--leaf-ink` text and `aria-current="page"`. Content sits directly on the canvas. A glass toolbar group (Filters/Refresh where relevant, Account) sits top-right of the content.
- **Phone (< 1024px)**:
  - top: glass ledger pill (switcher) at left; glass circles for New transaction (＋), screen actions and Account at right;
  - large title below;
  - bottom: floating glass tab bar with History · Reports · Targets · Receipts (icon + 10px label, selected = `--leaf-soft` lens), plus a separate **72px glass ring holding a 58px leaf Capture button** (camera icon, `aria-label="Capture receipt"`) within thumb reach;
  - lists scroll under the glass bars.
- Capture opens the existing receipt upload (`/evidence`), using the camera on phones. Nav label "Evidence" becomes **"Receipts"**.
- Sign out lives in the Account menu only.

## 5. Screens

- **Login**: DotField on the canvas; a solid `--card` card (radius 28) with:
  - the mark (espresso square with a leaf letter);
  - "Personal Expense Intelligence" in subhead `--ink-muted`;
  - an h1 "Sign in";
  - email and password fields;
  - an espresso **Sign in** pill.
  
  Ledger select uses the same card with ledgers as grouped-list rows.
- **History**:
  - large title plus a walnut caption;
  - an **instrument panel** with this month's money out, money in, net (glow) and receipts to review (4 readouts on desktop, 2 on phone: Spent and Net), using the existing monthly report API for the current month;
  - segmented All / Out / In (with counts when already available);
  - day-grouped lists with walnut section titles, monogram, merchant, meta and amount;
  - Load more.
- **Transaction detail**: a glass-strong slide-over on desktop, floating right, not covering the list's amounts. It contains:
  - monogram, hero amount 40/700, merchant, date;
  - a facts grouped list;
  - Allocations with a "Balanced" chip;
  - a receipt row;
  - an espresso **Edit** pill and a danger "Void transaction".
  
  The standalone route keeps working. On phone, a row opens the full page.
- **Create/Edit**: the field order and allocation line from the old brief §7 are kept. Restyled with grouped-list form rows, a segmented Direction control, the hero amount, and a sticky espresso Save on phone; on desktop it's a slide-over.
- **Reports**: month switcher (glass capsule); the instrument panel for the month; category breakdown as single-hue ink bars on `--sunken` tracks with direct labels, per currency; the money-in list.
- **Targets**: grouped lists; inline edit; quiet "Set target". No spending comparison (PEI-028 scope).
- **Receipts + PEI-055 review**:
  - capture-first header: leaf **Capture receipt** and an "Upload files" secondary;
  - bundle list with status chips (Processing · Needs review · Failed);
  - "Needs review" opens the proposal in the slide-over as an editable grouped form prefilled from the proposal, with review reasons as one-line hints;
  - espresso **Accept** (existing accept endpoint) and quiet "Reject" (existing reject endpoint);
  - Unclassified allowed; item cleanup not required.

## 6. Components (`frontend/components/ui`; each built in the ticket that first uses it)

- Restyle: Button (capture / primary / secondary / quiet / danger / icon), Field, Input, MoneyInput, Money, SegmentedControl, ListRow, Card, Tag, Dialog / Sheet, EmptyState, InlineNotice, TopBar, Navigation.
- Add:
  - `glass` utilities;
  - Chip;
  - SideNav;
  - TabBar with CaptureButton;
  - SlideOver (focus-trapped, Esc closes, returns focus);
  - InstrumentPanel (`readouts: { label, value, tone? }[]`);
  - CountTabs;
  - BarList;
  - MonthSwitcher;
  - DotField;
  - `lib/motion.ts` (reduced-motion-aware GSAP helpers).

## 7. Copy and accessibility

- Copy rules from the old brief §8 carry over.
- Button labels are plain verbs ("Sign in", "Capture receipt", "New transaction", "Edit").
- Accessibility: keep the existing labels and roles that tests use; contrast as in §2; targets ≥ 44px; focus is a 2px `--ink` outline with 3px offset (visible on glass and on the leaf/espresso fills); panels and sheets are labelled dialogs/regions; `aria-current` on nav; `role=tab` and `aria-selected` on tabs; instrument panels are labelled sections whose figures are real text.
- Glass respects reduced transparency; motion respects reduced motion.

## 8. Non-goals

Backend, API or schema changes · dark mode · custom dashboards (later ticket) · Lenis, Vanta, WebGL, scroll-driven sections · SVG refraction · shipping Apple fonts or icons · store logic changes · editing `frontend/tests/e2e/zz-baseline-capture.spec.ts`.

## 9. Delivery (one Codex ticket each; Claude reviews; behaviour-preserving)

1. **D1 Foundation**: tokens, system font plus Geist Mono readouts, light only, glass utilities, restyled primitives, shell (glass sidebar, top bar, tab bar with Capture, "Receipts" label), Login and ledger select with DotField.
2. **D2 History, detail and create/edit**: InstrumentPanel on History, SlideOver, CountTabs, Flip and count-up (`gsap` arrives here).
3. **D3 Reports and Targets**: MonthSwitcher, BarList, instrument for the month.
4. **D4 Receipts and PEI-055**: capture-first receipts screen, bundle list, review form with accept/reject, review indicator.

Each ticket must pass:
- format:check, lint, typecheck, unit tests and build;
- Playwright on desktop and mobile;
- a screenshot review against mockup row D at 1440px, 390px and 320px.

Test expectations change only where text or structure deliberately changed; each change is listed in the hand-off. D4 adds accept/reject and unauthorized-access Playwright coverage.

## 10. Risks

- Glass legibility over busy content: text-heavy panels use `.glass-strong`, and reduced transparency gives a solid fallback.
- Blur cost on old phones: glass is limited to a few small elements.
- The History instrument panel needs a second request (monthly report). It loads independently; failure shows the list normally with a quiet "Summary unavailable".
- The review count may be unavailable without a backend change; the unnumbered dot is the accepted fallback.
