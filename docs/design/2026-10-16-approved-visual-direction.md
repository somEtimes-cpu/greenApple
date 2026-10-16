# Approved frontend visual direction

Date: 2026-10-16  
Status: Visual direction approved by the user

**Current disposition — 2026-10-16:** the sole lead and Dell worker are named in
[development coordination](../../CODEX_START_HERE.md#development-coordination).
[ADR-0010](../adr/0010-pei-025-coordination-and-review-policy.md) retires CONTROL
approval/assignment and mandatory human keyboard-only/VoiceOver sign-offs while
preserving labels, keyboard operation, focus, announcements and automated
accessibility regressions. **Human functional acceptance: NOT RUN.** Appearance
approval and recorded automated checks do not certify accessibility or accept
PEI-025. Mac R2.1 remains **CLOSED BLOCKED**.

The frontend should feel modern, clean, and calm, with mostly neutral surfaces
and soft pastel accents. The user approved the desktop transaction history and
mobile transaction entry concepts below. These establish the appearance for the
frontend refresh; product behavior remains governed by `DESIGN.md` and the
applicable implementation specifications.

## Approved references

The user supplied [Dance](https://www.usedance.com/?ref=saaspo.com) as visual
inspiration and explicitly preferred soft colors, mostly neutral with pastel
accents. The two generated concepts use fictional data.

### Desktop transaction history

![Approved desktop transaction history concept](assets/2026-10-16-desktop-transactions.png)

### Mobile transaction entry

![Approved mobile transaction entry concept](assets/2026-10-16-mobile-entry.png)

## Visual principles

- Pale neutral page backgrounds and white content surfaces.
- Soft lavender for primary actions, selected controls, and active navigation;
  restrained sage and pale blue accents elsewhere.
- Dark, readable text with clear hierarchy; muted text still needs adequate
  contrast.
- Generous spacing, gentle corner radii, thin borders, and subtle shadows.
- Quiet table rows with aligned amounts on desktop; comfortable single-column
  forms and touch targets on mobile.
- Labels and control states communicate meaning alongside color. Preserve
  keyboard interaction, visible focus, semantic controls, and accessible names.

Exact color tokens, spacing, breakpoints, and typography should be derived from
these references in the existing frontend. Validate the rendered result at
mobile and desktop widths; the generated image dimensions are not CSS values.

## Apply to existing workflows

Start with the PEI-025 manual-entry and transaction-history surfaces represented
in the concepts, then use the same visual treatment for their detail, edit,
empty, loading, validation, and failure states. Keep the responsive history
presentation consistent with PEI-026 as its functionality is implemented.

The desktop reference shows a compact top navigation and a table with date,
merchant/source, amount, direction, kind, payment, and status. The mobile
reference shows direction, transaction kind, amount/currency, date, merchant,
category/allocation controls, optional payment and notes, and a More details
disclosure. Mobile history continues to use a readable list/card layout.

Keep allocation splitting and Unclassified available. A single-category entry
is a convenient allocation editor state, not a new canonical category field on
transactions. Money retains the existing decimal precision and separate
direction semantics; the concepts display four decimal places. Preserve the
existing save, edit, void, pagination, authentication, ledger isolation, and
error-handling behavior when applying the styling.

The concepts do not bring later reporting, filters, evidence capture, or
dashboard functionality forward in the implementation order. Later navigation
and capture work still follows the authoritative product and engineering docs.

## Relationship to earlier frontend design

The reviewed PEI-025 design and implementation plan were read at commit
`4b5de7923255045aaa2dbb2531bbf931feded79e`:

- `docs/superpowers/specs/2026-10-08-pei-025-manual-entry-ui-design.md`
- `docs/superpowers/plans/2026-10-08-pei-025-manual-entry-ui.md`

Their earlier exclusion of new visual branding described the scope of that
implementation. This user-approved refresh establishes a subsequent visual
direction while retaining those functional contracts. It does not require a
new component library or a change to the application architecture.

## Implementation verification

Before marking the refresh complete, run the relevant existing frontend
lint/type checks and Playwright flows, inspect both mobile and desktop layouts,
and compare the rendered pages with these references. Check keyboard access,
focus, contrast, long merchant names, empty lists, validation errors, disabled
controls, and narrow screens. Financial and authorization behavior must retain
its existing coverage.

The images above remain concept references. The implementation record below
describes the subsequent code and its verification separately.

## Implementation record — 2026-10-16

Implemented against PEI-025 commit
`4b5de7923255045aaa2dbb2531bbf931feded79e` on the local
`codex/neutral-pastel-refresh` branch. This is a presentation follow-up to PEI-025,
not completion of PEI-026 or human functional acceptance of PEI-025.

The shared header, transaction history, new/edit form, detail and recovery states
now use the approved direction. History resolves payment labels from the existing
same-ledger reference list, including inactive and unavailable states. Notes are
visible before More details. Existing financial operations and authorization
remain in their existing services and workspace coordinator.

The primary tokens are canvas `#f5f7fa`, surface `#ffffff`, ink `#17192d`, muted
text `#626981`, lavender `#e8e0ff`, purple `#402073`, sage `#eaf3ee` and sage text
`#266b53`. Controls use `#828ca0` borders, a `#7452b8` focus ring, native semantics
and touch targets of at least 44px. Typography uses the local Arial/Helvetica
sans-serif stack. The content container is capped at 1600px; the entry form at
620px. History switches from cards to a table at 1000px.

### Comparison with the approved concepts

| Area | Rendered result and intentional adaptation |
|---|---|
| Desktop structure | Compact white header, 56px page gutters, large title/subtitle and right-aligned actions match the reference composition at 1536px. |
| History table | Seven columns, approximately 77px rows, pastel initials and readable state badges; exact amounts retain four decimal places. |
| Palette and type | Neutral canvas with lavender selection/actions and sage inflows; local font metrics vary slightly from the generated reference. |
| Mobile entry | Single-column layout, direction tiles and amount/currency row follow the concept. Native controls and 44px targets make the page taller than a scaled mockup image. |
| Navigation and recovery | Mobile keeps Home/Transactions/Sign out. Discard draft, category refresh, draft lifetime and pagination guidance remain available. |
| Honest reference labels | Payment uses the full current label, including nickname/institution/inactive descriptors; unrecorded and unavailable methods remain distinct. |
| Accessible controls | Borders and placeholder text are darker than the concept. Exact-time instructions and ledger timezone remain available in More details. |

Visual inspection used separate static renders of the actual components with
fictional design content, without authentication, a backend or financial test
fixtures. Inspected desktop history at 1536px, entry/history/empty/error at 390px,
and detail at 1280px, with no horizontal overflow. These previews demonstrate
presentation only; integrated behavior is checked separately by Playwright with
screenshots, video and traces disabled.

An independent high-reasoning review found two issues, both corrected: form
control contrast and a hidden focus destination for a create body-size error.
The latter has a regression that failed before the fix and passed afterward.
Follow-up review found no remaining concrete issues.

Recorded validation before this documentation reconciliation: 391 unit tests
passed across 25 files; frontend ESLint, strict TypeScript checking, production
build and `git diff --check` passed. All 94 Playwright checks passed across
desktop Chromium and Pixel 7 emulation, including
responsive history at 320, 360, 768, 1000, 1440 and 1536px with a 255-character
merchant name and the maximum exact amount. Initial responsive assertions were
updated for the new labels/date presentation and table breakpoint. One initial
cross-tab bootstrap failure passed unchanged on targeted rerun and in the final
full suite. No new dependencies, financial schema changes or ADR-worthy product
deviations were introduced.

Live provider/PostgreSQL acceptance and actual screen-reader speech were not
rerun for this visual follow-up. Existing acceptance records remain unchanged.
