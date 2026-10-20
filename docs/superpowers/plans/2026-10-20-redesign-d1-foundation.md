# Redesign D1 — Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> In this repo a Codex lead implements and Claude (supervisor) reviews and is the only git writer: replace every "commit" step with "stop and report the files changed".

**Goal:** Give the whole app the new visual base. That means tokens, fonts, light-only theme, restyled primitives, the new shell (sidebar, top bar, floating tab bar), and a restyled login and ledger select with the animated dot field.

**Architecture:**
- Presentation only. Tokens live as CSS variables in `app/globals.css` and are exposed to Tailwind 4 via `@theme`.
- Primitives stay in `components/ui/`; the shell stays in `components/app-shell.tsx` plus `components/ui/{navigation,top-bar}.tsx`.
- No store, API, route or behaviour change.

**Tech Stack:** Next.js 16 App Router, React 19, Tailwind 4, TypeScript strict, Vitest + Testing Library, Playwright.

**Spec:** `docs/superpowers/specs/2026-10-20-frontend-redesign-design.md` (mockup: https://claude.ai/artifact/5ebeCd89sPfbP8Z8KNBUfJ)

## Global Constraints

- Colours (exact):
  - backgrounds: `--canvas #CEC9C1`, `--card #F7F5F1`, `--surface #FFFFFF`, `--sunken #EFEBE4`;
  - lines: `--line #E4DFD6`, `--control-line #9A9488`;
  - text: `--ink #141413`, `--ink-muted #57534C`, `--ink-muted-canvas #4D4943`;
  - accents: `--accent #DFE296`, `--in #2E6B3F`, `--danger #A33A28`.
- Carried over unchanged from the old light theme (InlineNotice/Tag need them): `--danger-soft #F6E3DF`, `--warn #9A6B12`, `--warn-soft #F5ECD9`. Money out uses `--ink`.
- Lime (`--accent`) is a fill, never a text colour on light surfaces. The only lime glyphs allowed are decorative, `aria-hidden` marks on `--ink` (the ledger badge and the login mark). Money out is never red.
- Light only: `color-scheme: light`; no `prefers-color-scheme: dark` block and no `[data-theme="dark"]` rules remain.
- Fonts: Geist (body, headings, every amount) and Geist Mono (labels, nav, section headings, bracket actions, chips), both via `next/font/google`. Amounts always `tabular-nums` and never mono.
- Radii: cards 24–28px, inner lists/tiles 18–20px, inputs 14px, buttons/chips 999px. Spacing on a 4px base.
- Primary action = black pill, Geist Mono 600, label in braces. The braces are `aria-hidden`, so accessible names stay the bare verb ("Sign in").
- Focus: `2px solid var(--ink)` outline, offset 3px, on every interactive element.
- Touch targets ≥ 44px. Text contrast ≥ 4.5:1.
- Keep existing class names that tests use: `.app-shell`, `.side-nav`, `.tab-bar`, `.tab-add`, `.tab-bar-readonly`, `.top-bar`, `.account-menu`, `.ledger-list`, `.login-form`.
- Keep the nav landmark name "Transactions" and every existing accessible name. Exceptions are listed per task.
- Nav label "Evidence" and the tab order stay as they are; the rename to "Receipts" and the reorder happen in D4.
- Not in D1: `gsap` and `lib/motion.ts` (added in D2 with their first consumer); SlideOver, CountTabs (D2); StatTile, BarList, MonthSwitcher (D3); receipt indicators (D4). Components are built in the ticket that first uses them, which fulfils spec §6 without dead code.
- Account menu stays a single instance in the top bar at every width; on desktop the top bar is a slim actions row. This is a deliberate refinement of spec §4: one menu, no duplicate controls.
- Never edit `frontend/tests/e2e/zz-baseline-capture.spec.ts`. No backend diff.

## Review Focus

1. Reduced motion: with `prefers-reduced-motion: reduce` the login dot field must be completely still. Pinned by Task 4's Playwright test.
2. Hidden tab: the dot field must pause while the tab is hidden and resume when visible. Pinned by Task 4's unit test.
3. Focus on black pills: a keyboard-focused primary button must show a visible ring outside the black fill. Pinned by Task 4's Playwright focus test.
4. Braced labels: `{ Sign in }` must still be announced and matched as "Sign in". Pinned by Task 2's unit test.
5. Long ledger names (80 characters) and 320px-wide phones: the sidebar switcher truncates with an ellipsis; the tab bar's five items fit without horizontal scroll. Pinned by Task 3's unit test (title attribute) and Task 5's screenshot review at 320px.

---

### Task 1: Tokens, fonts and light-only theme

**Files:**
- Modify: `frontend/app/globals.css:3-69` (replace `:root`; delete the dark `@media` block and the `[data-theme="dark"]` block; update `@theme inline`) and every rule that uses a removed token
- Modify: `frontend/app/layout.tsx` (add Geist Mono)
- Test: `frontend/tests/unit/design-tokens.test.ts` (create)

**Interfaces:**
- Produces:
  - CSS variables: `--canvas --card --surface --sunken --line --control-line --ink --ink-muted --ink-muted-canvas --accent --in --danger --danger-soft --warn --warn-soft --radius-control: 14px --radius-card: 24px --radius-panel: 28px --radius-pill: 999px --font-geist --font-geist-mono`;
  - Tailwind `@theme` colours with the same names.
- Old tokens are removed rather than aliased. Map their usages:

| Old token | Becomes |
|---|---|
| `--bg` | `--canvas` |
| `--surface-sunken`, `--accent-soft` | `--sunken` |
| `--line-strong` | `--control-line` |
| `--ink-faint` | `--ink-muted` |
| `--out` | `--ink` |
| `--accent` used for buttons, links or focus | `--ink` |
| `--accent-ink` | `--card` |

- [ ] **Step 1: Write the failing test** `design-tokens.test.ts`. It reads `app/globals.css` with `fs` and asserts:

```ts
const css = readFileSync(resolve(__dirname, "../../app/globals.css"), "utf8");
const root = css.slice(css.indexOf(":root {"), css.indexOf("}", css.indexOf(":root {")));
test.each([
  ["--canvas", "#cec9c1"], ["--card", "#f7f5f1"], ["--surface", "#ffffff"], ["--sunken", "#efebe4"],
  ["--line", "#e4dfd6"], ["--control-line", "#9a9488"], ["--ink", "#141413"], ["--ink-muted", "#57534c"],
  ["--ink-muted-canvas", "#4d4943"], ["--accent", "#dfe296"], ["--in", "#2e6b3f"], ["--danger", "#a33a28"],
])("token %s is %s", (name, value) => expect(root.toLowerCase()).toContain(`${name}: ${value};`));
test("theme is light only", () => {
  expect(root).toContain("color-scheme: light;");
  expect(css).not.toMatch(/prefers-color-scheme:\s*dark/);
  expect(css).not.toContain('[data-theme="dark"]');
  expect(css).not.toMatch(/var\(--(bg|surface-sunken|accent-soft|accent-ink|line-strong|ink-faint|out)\)/);
});
```

- [ ] **Step 2: Run it and confirm it fails.**
  - Run: `pnpm --filter frontend exec vitest run tests/unit/design-tokens.test.ts`
  - Expected: FAIL (old values, dark block present).
- [ ] **Step 3: Replace the tokens and remap every usage** per the table above.
  - Set `body { background: var(--canvas); color: var(--ink); font-family: var(--font-geist) }` and `.tabular, [data-money] { font-variant-numeric: tabular-nums }`. Keep the existing tabular rules.
  - In `layout.tsx`, add `Geist_Mono({ subsets: ["latin"], variable: "--font-geist-mono" })` and put both variables on `<html className>`.
- [ ] **Step 4: Run the test, then the full unit suite.**
  - Run: `pnpm --filter frontend exec vitest run tests/unit/design-tokens.test.ts && pnpm --filter frontend test`
  - Expected: PASS (all existing unit tests still pass).
- [ ] **Step 5: Stop and report the files changed.**

### Task 2: Primitives — Bracket, Button, Chip and restyled controls

**Files:**
- Create: `frontend/components/ui/bracket.tsx`, `frontend/components/ui/chip.tsx`
- Modify: `frontend/components/ui/button.tsx`
- Modify: `frontend/app/globals.css`: `.ui-button*`, `.ui-tag`, `.ui-card`, field/input/select/textarea, `.ui-dialog`/sheet, `.inline-notice`, `.segmented-control`, `.list-row`, `.empty-state`
- Test: `frontend/tests/unit/ui-foundation.test.tsx` (add tests)

**Interfaces:**
- Produces:
  - `Bracket({ children }: { children: ReactNode })`. Renders `<span aria-hidden="true">{"{ "}</span>{children}<span aria-hidden="true">{" }"}</span>`.
  - `Chip(props: ComponentPropsWithoutRef<"span"> & { tone?: "accent" | "neutral" })`. Class `ui-chip ui-chip-${tone}`; default tone `"accent"`.
  - `Button` gains `size?: "md" | "lg" | "icon"`. `icon` is a 44px circle and requires `aria-label` from the caller.
- Visual rules:

| Element | Style |
|---|---|
| Primary button | `--ink` fill, `--card` text, Geist Mono 600, pill |
| Secondary button | transparent, 1.5px `--ink` border, pill |
| Quiet button | text only, mono |
| Danger button | quiet, `--danger` text |
| Inputs | `--surface` fill, 1.5px `--control-line` border, 14px radius, 48px tall, 16px text |
| Labels | Geist Mono 12px/500 |
| Cards | `--card`, radius-panel |
| Tags | `--sunken` fill, mono 11px |
| Accent chip | `--accent` fill, `--ink` text, `display:inline-flex; align-items:center; height:22px; line-height:1` (fixes the off-centre chip from the mockup review) |

- [ ] **Step 1: Write the failing tests**:

```tsx
test("bracketed primary label keeps the bare accessible name", () => {
  render(<Button variant="primary"><Bracket>Sign in</Bracket></Button>);
  const button = screen.getByRole("button", { name: "Sign in" });
  expect(button.textContent).toBe("{ Sign in }");
});
test("chip defaults to the accent tone", () => {
  render(<Chip>3 to review</Chip>);
  expect(screen.getByText("3 to review").className).toContain("ui-chip-accent");
});
test("icon button is a named circle", () => {
  render(<Button size="icon" aria-label="Refresh" />);
  expect(screen.getByRole("button", { name: "Refresh" }).className).toContain("ui-button-icon");
});
```

- [ ] **Step 2: Run and confirm they fail.**
  - Run: `pnpm --filter frontend exec vitest run tests/unit/ui-foundation.test.tsx`
  - Expected: FAIL (`Bracket`/`Chip` not exported).
- [ ] **Step 3: Implement** `bracket.tsx`, `chip.tsx`, the `icon` size, and the CSS above.
  - Wrap labels in `Bracket` for: the login submit, ledger-select open buttons, "New transaction" in SideNav, and the transaction form's Save.
  - Leave every other label plain.
- [ ] **Step 4: Run the unit suite.**
  - Run: `pnpm --filter frontend test`
  - Expected: PASS.
- [ ] **Step 5: Stop and report the files changed.**

### Task 3: Shell — dotted sidebar, slim top bar, floating tab bar

**Files:**
- Modify: `frontend/components/ui/navigation.tsx`, `frontend/components/ui/top-bar.tsx`, `frontend/components/app-shell.tsx`
- Modify: `frontend/app/globals.css`: `.app-shell`, `.side-nav*`, `.top-bar*`, `.tab-bar*`, `.account-menu*`, `.app-content`
- Test: `frontend/tests/unit/ui-foundation.test.tsx` (add tests; existing shell tests must pass unchanged)

**Interfaces:**
- Consumes: `Bracket` and `Chip` from Task 2.
- Produces: unchanged `AppShell`, `SideNav`, `TabBar` and `TopBar` props.

**Layout:**
- **Desktop (≥ 1024px):**
  - The page is `--canvas` with 16px padding. Sidebar is 248px.
  - Content sits in `.app-content`: `--card`, radius-panel, padding 28px.
  - The `.top-bar` becomes a slim row above the content: action + Account on the right. The ledger title is visually hidden at this width but stays in the DOM.
- **Sidebar (`.side-nav`):**
  - `2px dotted var(--ink)` border, radius 24px, column with 24px gap.
  - Order: switcher, `{ + New transaction }`, "Ledger" group (History, Reports, Targets), "Capture" group (Evidence).
  - The product wordmark is removed from the sidebar.
  - Switcher: a `--card` row with a 30px `--ink` square badge showing the ledger's first letter in `--accent` (`aria-hidden`), then the name. It is ellipsis-truncated, has `title` = full name, and keeps `aria-label="Choose ledger"`.
  - Group headings: mono 11px, `--ink-muted-canvas`; render as `<p>`, not headings, so heading counts don't change.
  - Each link gets a 10px dot marker (`aria-hidden`): filled `--ink` when `aria-current="page"`, otherwise a 1.5px ring. The current link also gets a `--card` background.
- **Mobile (< 1024px):**
  - Sidebar hidden. Top bar shows the ledger pill, the action and Account (44px circles).
  - `.tab-bar` is fixed at the bottom with 16px insets, 64px tall, `--ink` pill.
  - Links are mono 11px with a dot marker; current is `--card` text with an `--accent` dot, others `#B7B2A8`.
  - `.tab-add` is a 52px `--accent` circle with an `--ink` plus.
  - Content gets bottom padding so the bar never covers the last row.
- **Read-only:** no "New transaction" anywhere, as today. The "Read-only" tag appears once, in the top bar only.

- [ ] **Step 1: Write the failing tests**:

```tsx
test("sidebar groups destinations and marks the current one", () => {
  render(<AppShell ledgerName="Synthetic ledger" activePath="/reports" accountAction={<Button>Sign out</Button>}><h1>R</h1></AppShell>);
  const side = document.querySelector(".side-nav") as HTMLElement;
  expect(within(side).getByText("Ledger")).toBeTruthy();
  expect(within(side).getByText("Capture")).toBeTruthy();
  expect(within(side).getByRole("link", { name: "Choose ledger" }).getAttribute("title")).toBe("Synthetic ledger");
  expect(side.querySelectorAll('[aria-current="page"] .nav-dot-current')).toHaveLength(1);
  expect(within(side).getByRole("link", { name: "New transaction" }).textContent).toContain("{");
});
```

- [ ] **Step 2: Run and confirm it fails.**
  - Run: `pnpm --filter frontend exec vitest run tests/unit/ui-foundation.test.tsx`
  - Expected: FAIL.
- [ ] **Step 3: Implement the markup and CSS above.**
  - Dot marker classes: `nav-dot nav-dot-current` on the current link, `nav-dot` otherwise.
- [ ] **Step 4: Run the unit suite.**
  - Run: `pnpm --filter frontend test`
  - Expected: PASS, including the existing shell, read-only and entry-focus tests, unchanged.
- [ ] **Step 5: Stop and report the files changed.**

### Task 4: Login and ledger select with DotField

**Files:**
- Create: `frontend/components/ui/dot-field.tsx`
- Modify: `frontend/app/auth-view.tsx` (markup/classes only; no logic change)
- Modify: `frontend/app/globals.css`: `.auth-*`, `.login-form`, `.ledger-select`, `.ledger-list`, `.dot-field*`
- Test: `frontend/tests/unit/dot-field.test.tsx` (create)
- Test: `frontend/tests/e2e/login-motion.spec.ts` (create)
- Test: `frontend/tests/e2e/shell.spec.ts:21-26` (listed expectation change)

**Interfaces:**
- Consumes: `Bracket` and `Button` from Task 2.
- Produces: `DotField()`, a client component with no props.
  - Root: `<div className="dot-field" aria-hidden="true" data-paused={hidden ? "" : undefined}>`.
  - Children:
    - `.dot-field-glow`: `--accent` radial glow, `float` 26s;
    - `.dot-field-grid`: 22px radial-dot grid with a centre mask, `drift` 60s linear;
    - an inline `<svg>` with two `.dot-field-trail` paths: `stroke-dasharray="0 12"`, `stroke-linecap="round"`, `march` 9s and 14s.
  - Keyframes and masks are copied from the mockup's `Main.dc.html`.

**Behaviour:**
- `[data-paused] *` sets `animation-play-state: paused`.
- A `visibilitychange` listener sets `hidden = document.visibilityState === "hidden"` and is removed on unmount.
- `@media (prefers-reduced-motion: reduce)` sets `animation: none` on all `.dot-field *`.
- Below 640px the second trail is `display: none`.

**Pages:**
- **Login:** DotField behind a centred `--card` card (max 440px, radius 28px). The card contains:
  - a 40px `--ink` mark with "pe" in `--accent` mono (`aria-hidden`);
  - a mono paragraph "Personal Expense Intelligence";
  - `<h1>Sign in</h1>` at 34px/600;
  - a mono hint "Your private expense ledger.";
  - the existing form, restyled, with submit `<Bracket>Sign in</Bracket>`.
  
  **Listed test change:** `shell.spec.ts:21-26` now expects heading "Sign in" at level 1 instead of "Personal Expense Intelligence".
- **Ledger select:** same card. Each ledger is a white row inside `.ledger-list`. "Open ledger: X" names are unchanged.

- [ ] **Step 1: Write the failing unit test** `dot-field.test.tsx`:

```tsx
test("dot field is decorative and pauses while the tab is hidden", () => {
  const { container } = render(<DotField />);
  const root = container.firstElementChild as HTMLElement;
  expect(root.getAttribute("aria-hidden")).toBe("true");
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
  act(() => { document.dispatchEvent(new Event("visibilitychange")); });
  expect(root.hasAttribute("data-paused")).toBe(true);
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
  act(() => { document.dispatchEvent(new Event("visibilitychange")); });
  expect(root.hasAttribute("data-paused")).toBe(false);
});
```

- [ ] **Step 2: Write the Playwright test** `login-motion.spec.ts`. Use `./auth-support` exports as in `shell.spec.ts`.

```ts
test("login dot field animates and stops for reduced motion", async ({ page }) => {
  await page.goto("/login");
  const grid = page.locator(".dot-field-grid");
  expect(await grid.evaluate((el) => getComputedStyle(el).animationName)).not.toBe("none");
  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(await grid.evaluate((el) => getComputedStyle(el).animationName)).toBe("none");
});
test("keyboard focus on the black Sign in pill is visible outside the fill", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").focus();
  await page.keyboard.press("Tab"); await page.keyboard.press("Tab");
  const button = page.getByRole("button", { name: "Sign in", exact: true });
  await expect(button).toBeFocused();
  const style = await button.evaluate((el) => getComputedStyle(el));
  expect(style.outlineStyle).toBe("solid");
  expect(parseFloat(style.outlineWidth)).toBeGreaterThanOrEqual(2);
  expect(parseFloat(style.outlineOffset)).toBeGreaterThanOrEqual(2);
});
```

  (If the tab order from Email to the button differs, focus Password and press Tab once; the assertion on focus stays.)

- [ ] **Step 3: Run the unit test and confirm it fails.**
  - Run: `pnpm --filter frontend exec vitest run tests/unit/dot-field.test.tsx`
  - Expected: FAIL (module missing). The Playwright file is run by the supervisor; Chromium cannot launch in the Codex sandbox.
- [ ] **Step 4: Implement** `dot-field.tsx`, the restyled login and ledger select, and the CSS.
- [ ] **Step 5: Run the unit suite.**
  - Run: `pnpm --filter frontend test`
  - Expected: PASS. If any `auth-view` unit test pinned the old heading, update only that expectation and list it.
- [ ] **Step 6: Stop and report the files changed.**

### Task 5: Verification and visual review

**Files:** none new.

- [ ] **Step 1: Run the frontend gates from the repo root.**
  - Run: `pnpm --filter frontend format && pnpm --filter frontend format:check && pnpm --filter frontend lint && pnpm --filter frontend typecheck && pnpm --filter frontend test && make check-frontend`
  - Expected: all pass.
- [ ] **Step 2 (supervisor): Run Playwright.**
  - Run: `pnpm --filter frontend test:e2e`
  - Expected: all pass. The only expectation changes are those listed in Tasks 1–4.
- [ ] **Step 3 (supervisor): Screenshot review against the mockup**, at 1440×900 and 390×844, plus 320×640 for the tab bar.
  - Screens: login, ledger select, History shell, Reports shell, read-only shell.
  - Also check a ledger named with 80 characters: the switcher shows an ellipsis and nothing overflows.
- [ ] **Step 4: Report**, in the HANDOFF format: files changed, listed test changes, any contrast value that had to deviate (with its measured ratio), and the commit message `feat(frontend): redesign foundation — tokens, shell and login (D1)`.
