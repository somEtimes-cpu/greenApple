# Redesign D1 — Foundation Implementation Plan ("quiet-luxury cockpit")

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> In this repo a Codex lead implements and Claude (supervisor) reviews and is the only git writer: replace every "commit" step with "stop and report the files changed".

**Goal:** Give the whole app the accepted option-D base. That means tokens, system font, light only, Liquid Glass utilities, restyled primitives, the capture-first shell (glass sidebar, top bar, tab bar with Capture), and the restyled login and ledger select with the dot field.

**Architecture:**
- Presentation only. Tokens live as CSS variables in `app/globals.css`, exposed to Tailwind 4 via `@theme`; glass is one utility class pair.
- Primitives stay in `components/ui/`; the shell stays in `components/app-shell.tsx` plus `components/ui/{navigation,top-bar}.tsx`.
- No store, API or behaviour change. The only route-level changes are a Capture link to the existing `/evidence` page and the "Evidence" → "Receipts" label.

**Tech Stack:** Next.js 16 App Router, React 19, Tailwind 4, TypeScript strict, Vitest + Testing Library, Playwright.

**Spec:** `docs/superpowers/specs/2026-10-20-frontend-redesign-design.md` (mockup row D: https://claude.ai/artifact/5ebeCd89sPfbP8Z8KNBUfJ, files `D-History.dc.html`, `D-Phone.dc.html`; login motion from `Main.dc.html`)

## Global Constraints

- Colours exactly as in spec §2:
  - backgrounds: `--canvas #EFEAE0`, `--card #FBF8F2`, `--surface #FFFFFF`, `--sunken #E6DFD2`;
  - lines: `--line #E2DACB`;
  - text: `--ink #1E1B16`, `--ink-muted #6A6257`, `--walnut #7A5A3F`, `--in #3F6B2A`;
  - green: `--leaf #7FB24A`, `--leaf-soft #DCE8C8`, `--leaf-ink #2F5320`;
  - instrument: `--instrument #16181A`, `--instrument-ink #F2EDE3`, `--instrument-label #A8B0A0`, `--instrument-glow #9CCB6B`;
  - glass rim: `--silver rgba(140,146,156,.55)`;
  - status: `--danger #A33A28`, `--danger-soft #F6E3DF`, `--warn #9A6B12`, `--warn-soft #F5ECD9`.
- `--leaf` is a fill only, never text. Money out is ink, never red. Light only: `color-scheme: light`; no dark rules.
- Font: system stack `-apple-system, BlinkMacSystemFont, system-ui, "Segoe UI", sans-serif` for everything. Geist Mono (`next/font/google`, variable `--font-geist-mono`) only for instrument readout labels.
  - Remove the Geist body font.
  - Never bundle SF Pro or SF Symbols.
  - Amounts use `tabular-nums` and are never mono.
- Glass: exactly the spec §2 recipe as `.glass` and `.glass-strong`, plus `@media (prefers-reduced-transparency: reduce)` making both solid `--card` with no backdrop filter.
  - Glass only on: sidebar, top-bar controls, tab bar, capture ring, toolbar groups, and (later) panels/sheets/menus.
- Buttons: plain verb labels (no braces). Variants:
  - `capture`: leaf fill, ink text;
  - `primary`: ink fill, `--instrument-ink` text;
  - `secondary`: 1px `#B8BCC2` outline;
  - `quiet`;
  - `danger`;
  - size `icon`: 44px glass circle, caller supplies `aria-label`.
- Focus: `2px solid var(--ink)` outline, offset 3px, everywhere. Touch targets ≥ 44px.
- Keep the class names tests use: `.app-shell`, `.side-nav`, `.tab-bar`, `.tab-bar-readonly`, `.top-bar`, `.account-menu`, `.ledger-list`, `.login-form`. `.tab-add` is replaced by `.tab-capture` (listed test change).
- Keep the nav landmark name "Transactions" and all accessible names except the listed ones.
- Not in D1:
  - `gsap`, `lib/motion.ts`, SlideOver, InstrumentPanel, CountTabs (D2);
  - BarList, MonthSwitcher (D3);
  - the review indicator and receipts screen restyle (D4).
  
  The "N to review" chip slot is not rendered in D1.
- Never edit `frontend/tests/e2e/zz-baseline-capture.spec.ts`. No backend diff.

## Review Focus

1. Reduced motion: the login dot field is completely still. Pinned by Task 4's Playwright test.
2. Hidden tab: the dot field pauses while hidden and resumes when visible. Pinned by Task 4's unit test.
3. Focus visibility on espresso, leaf and glass controls: the keyboard ring is visible outside the fill. Pinned by Task 4's Playwright focus test (Sign in) and Task 3's Playwright test (Capture).
4. Reduced transparency: glass must turn solid. Pinned by Task 1's CSS test (the media rule exists and sets `backdrop-filter: none`).
5. Read-only ledgers: Capture and New transaction must both be absent. Long ledger names (80 characters) and 320px phones: the switcher truncates; the tab bar plus capture ring fit without horizontal scroll. Pinned by Task 3's unit test and Task 5's screenshot review.

---

### Task 1: Tokens, system font, light only, glass utilities

**Files:**
- Modify: `frontend/app/globals.css`:
  - replace `:root`;
  - delete the dark `@media` block and the `[data-theme="dark"]` block;
  - update `@theme inline`;
  - remap every rule that used a removed token;
  - add `.glass`, `.glass-strong` and the reduced-transparency rule.
- Modify: `frontend/app/layout.tsx` (drop `Geist`; add `Geist_Mono` with variable `--font-geist-mono`)
- Test: `frontend/tests/unit/design-tokens.test.ts` (create)

**Interfaces:**
- Produces:
  - the CSS variables listed in Global Constraints, plus `--radius-list: 22px --radius-panel: 28px --radius-inner: 18px --radius-pill: 999px --font-sans: -apple-system, BlinkMacSystemFont, system-ui, "Segoe UI", sans-serif --font-geist-mono`;
  - Tailwind `@theme` colours with the same names;
  - classes `.glass` and `.glass-strong`.
- Old tokens are removed, not aliased:

| Old token | Becomes |
|---|---|
| `--bg` | `--canvas` |
| `--surface-sunken`, `--accent-soft` | `--sunken` |
| `--line-strong` | `--line` (borders) or `#B8BCC2` (secondary outline) |
| `--ink-faint` | `--ink-muted` |
| `--out` | `--ink` |
| `--accent` used for buttons, links or focus | `--ink` |
| `--accent-ink` | `--instrument-ink` |
| `--font-geist` | `--font-sans` |

- [ ] **Step 1: Write the failing test** `design-tokens.test.ts` (reads `app/globals.css` with `fs`):

```ts
const css = readFileSync(resolve(__dirname, "../../app/globals.css"), "utf8");
const root = css.slice(css.indexOf(":root {"), css.indexOf("}", css.indexOf(":root {"))).toLowerCase();
test.each([
  ["--canvas", "#efeae0"], ["--card", "#fbf8f2"], ["--surface", "#ffffff"], ["--sunken", "#e6dfd2"],
  ["--line", "#e2dacb"], ["--ink", "#1e1b16"], ["--ink-muted", "#6a6257"], ["--walnut", "#7a5a3f"],
  ["--in", "#3f6b2a"], ["--leaf", "#7fb24a"], ["--leaf-soft", "#dce8c8"], ["--leaf-ink", "#2f5320"],
  ["--instrument", "#16181a"], ["--instrument-ink", "#f2ede3"], ["--instrument-label", "#a8b0a0"],
  ["--instrument-glow", "#9ccb6b"], ["--danger", "#a33a28"],
])("token %s is %s", (name, value) => expect(root).toContain(`${name}: ${value};`));
test("light only, system font, no removed tokens", () => {
  expect(root).toContain("color-scheme: light;");
  expect(css).not.toMatch(/prefers-color-scheme:\s*dark/);
  expect(css).not.toContain('[data-theme="dark"]');
  expect(css).not.toMatch(/var\(--(bg|surface-sunken|accent|accent-soft|accent-ink|line-strong|ink-faint|out|font-geist)\)/);
  expect(root).toContain("-apple-system");
});
test("glass turns solid for reduced transparency", () => {
  const block = css.slice(css.indexOf("prefers-reduced-transparency"));
  expect(block).toMatch(/\.glass[\s\S]*backdrop-filter:\s*none/);
  expect(css).toMatch(/\.glass\s*\{[\s\S]*backdrop-filter:\s*blur\(16px\) saturate\(150%\)/);
});
```

- [ ] **Step 2: Run it and confirm it fails.**
  - Run: `pnpm --filter frontend exec vitest run tests/unit/design-tokens.test.ts`
  - Expected: FAIL.
- [ ] **Step 3: Implement** the tokens, the remap, the glass utilities and the font change. Set `body { background: var(--canvas); color: var(--ink); font-family: var(--font-sans) }`.
- [ ] **Step 4: Run the test, then the full unit suite.**
  - Run: `pnpm --filter frontend exec vitest run tests/unit/design-tokens.test.ts && pnpm --filter frontend test`
  - Expected: PASS.
- [ ] **Step 5: Stop and report the files changed.**

### Task 2: Primitives — Button variants, Chip, restyled controls

**Files:**
- Create: `frontend/components/ui/chip.tsx`
- Modify: `frontend/components/ui/button.tsx`
- Modify: `frontend/app/globals.css`: `.ui-button*`, `.ui-tag`, `.ui-card`, field/input/select/textarea, `.ui-dialog`/sheet, `.inline-notice`, `.segmented-control`, `.list-row`, `.empty-state`
- Test: `frontend/tests/unit/ui-foundation.test.tsx` (add tests)

**Interfaces:**
- Produces:
  - `Button` with `variant?: "capture" | "primary" | "secondary" | "quiet" | "danger"` (default `"secondary"`, unchanged) and `size?: "md" | "lg" | "icon"`.
    - Classes `ui-button ui-button-${variant} ui-button-${size}`.
    - `icon` adds `glass`.
  - `Chip(props: ComponentPropsWithoutRef<"span"> & { tone?: "leaf" | "neutral" })`. Class `ui-chip ui-chip-${tone}`; default `"leaf"`.
- Visual rules:

| Element | Style |
|---|---|
| Inputs | `--surface` fill, 1px `#B8BCC2` border, radius 14, 48px tall, 16px text |
| Labels | footnote 13/600 `--ink-muted` |
| Cards / list containers | `--card`, radius-list, `0 0 0 .5px var(--line)` |
| Segmented control | `rgba(30,27,22,.07)` track; selected `--card` pill with a silver hairline |
| Tags | `--sunken` |
| Leaf chip | `--leaf-soft` fill, `--leaf-ink` text, `display:inline-flex; align-items:center; height:22px; line-height:1` |

- [ ] **Step 1: Write the failing tests**:

```tsx
test("capture button uses the leaf variant and keeps its name", () => {
  render(<Button variant="capture">Capture receipt</Button>);
  expect(screen.getByRole("button", { name: "Capture receipt" }).className).toContain("ui-button-capture");
});
test("icon button is a named glass circle", () => {
  render(<Button size="icon" aria-label="Refresh" />);
  const button = screen.getByRole("button", { name: "Refresh" });
  expect(button.className).toContain("ui-button-icon");
  expect(button.className).toContain("glass");
});
test("chip defaults to the leaf tone", () => {
  render(<Chip>Balanced</Chip>);
  expect(screen.getByText("Balanced").className).toContain("ui-chip-leaf");
});
```

- [ ] **Step 2: Run and confirm they fail.**
  - Run: `pnpm --filter frontend exec vitest run tests/unit/ui-foundation.test.tsx`
  - Expected: FAIL.
- [ ] **Step 3: Implement** `chip.tsx`, the Button variants and sizes, and the CSS above. The login submit and the form Save use `variant="primary"`.
- [ ] **Step 4: Run the unit suite.**
  - Run: `pnpm --filter frontend test`
  - Expected: PASS.
- [ ] **Step 5: Stop and report the files changed.**

### Task 3: Capture-first shell — glass sidebar, top bar, tab bar

**Files:**
- Modify: `frontend/components/ui/navigation.tsx`, `frontend/components/ui/top-bar.tsx`, `frontend/components/app-shell.tsx`, `frontend/components/icon.tsx` (add `camera`, `list`, `chart`, `target`, `receipt` stroke icons)
- Modify: `frontend/features/evidence/evidence-view.tsx` (page `<h1>` text "Evidence" → "Receipts" only)
- Modify: `frontend/app/globals.css`: `.app-shell`, `.side-nav*`, `.top-bar*`, `.tab-bar*`, `.tab-capture`, `.account-menu*`, `.app-content`
- Test: `frontend/tests/unit/ui-foundation.test.tsx` (add tests; existing shell tests must pass)
- Test: `frontend/tests/e2e/shell.spec.ts` (add the capture focus test; listed change at `:97` `.tab-add svg` → `.tab-capture svg`)
- Listed test changes ("Evidence" → "Receipts"):
  - `tests/unit/evidence-view.test.tsx:262,441,444`;
  - `tests/e2e/evidence.spec.ts:62,211`;
  - `tests/e2e/transaction-evidence.spec.ts:124`.
  
  Only the nav link and page heading names change. The transaction-detail "Evidence" section heading stays until D2.

**Interfaces:**
- Consumes: `Button` and `Chip` from Task 2.
- Produces: unchanged `AppShell`, `SideNav`, `TabBar` and `TopBar` props. Destinations become `[{ href: "/transactions", label: "History" }, { href: "/reports", label: "Reports" }, { href: "/targets", label: "Targets" }, { href: "/evidence", label: "Receipts" }]`.

**Layout:**
- **Desktop (≥ 1024px):**
  - `.side-nav`: a `.glass` panel, 260px wide, radius 26, 12px from the viewport edges, full height minus 24px.
  - Sidebar order, top to bottom:
    - switcher: espresso 32px rounded square with the ledger initial in `--instrument-glow` (`aria-hidden`), the name ellipsis-truncated with `title` = full name, keeping `aria-label="Choose ledger"`;
    - "Ledger" group: History, Reports, Targets;
    - "Capture" group: Receipts;
    - spacer;
    - "Capture receipt" link to `/evidence`, styled `ui-button-capture` with the camera icon;
    - "New transaction" link to `/transactions/new`, secondary.
  - Group titles are `<p>` (15/600 `--walnut`).
  - Links are 40px tall with an icon. The current link gets the `--leaf-soft` lens, `--leaf-ink` text and `aria-current="page"`.
  - The product wordmark is removed from the sidebar.
  - `.app-content` sits on the canvas with 20px/24px padding.
  - `.top-bar` becomes a right-aligned glass toolbar group holding the screen action and Account. The ledger title is visually hidden but stays in the DOM.
- **Phone (< 1024px):**
  - Sidebar hidden.
  - `.top-bar`, fixed at the top: glass ledger pill (initial badge + name + chevron, link to `/` with `aria-label="Choose ledger"`), a spacer, then 44px glass circles for New transaction (＋, `aria-label="New transaction"`), the screen action, and Account.
  - `.tab-bar`: fixed at the bottom (16px insets, 24px bottom). A `.glass` 64px pill with the four destinations (22px icon + 10px label); the current one gets the `--leaf-soft` lens with `aria-current`.
  - `.tab-capture`: a sibling link to `/evidence` (`aria-label="Capture receipt"`), a 72px glass ring holding a 58px `--leaf` circle with an ink camera icon.
  - Content gets top and bottom padding so the bars never cover the first or last row.
- **Read-only:** no New transaction and no Capture anywhere. The "Read-only" tag appears once, in the top bar.
- **Entry focus mode:** on `/transactions/new` and `/transactions/*/edit`, the tab bar and capture ring are omitted, as today.

- [ ] **Step 1: Write the failing unit tests**:

```tsx
test("sidebar groups destinations, marks the current one and offers capture first", () => {
  render(<AppShell ledgerName="Synthetic ledger" activePath="/reports" accountAction={<Button>Sign out</Button>}><h1>R</h1></AppShell>);
  const side = document.querySelector(".side-nav") as HTMLElement;
  expect(within(side).getByText("Ledger")).toBeTruthy();
  expect(within(side).getByText("Capture")).toBeTruthy();
  expect(within(side).getByRole("link", { name: "Choose ledger" }).getAttribute("title")).toBe("Synthetic ledger");
  expect(within(side).getByRole("link", { name: "Reports" }).getAttribute("aria-current")).toBe("page");
  expect(within(side).getByRole("link", { name: "Receipts" }).getAttribute("href")).toBe("/evidence");
  const links = within(side).getAllByRole("link").map((l) => l.textContent?.trim());
  expect(links.indexOf("Capture receipt")).toBeLessThan(links.indexOf("New transaction"));
  expect(screen.getAllByRole("link", { name: "Capture receipt" })).toHaveLength(2);
});
test("read-only shell hides capture and creation", () => {
  render(<AppShell ledgerName="Viewer ledger" readOnly activePath="/targets" accountAction={<Button>Sign out</Button>}><h1>T</h1></AppShell>);
  expect(screen.queryByRole("link", { name: "Capture receipt" })).toBeNull();
  expect(screen.queryByRole("link", { name: "New transaction" })).toBeNull();
});
```

- [ ] **Step 2: Add the Playwright test** to `shell.spec.ts`. Mobile project, after the existing login + open-ledger steps:

```ts
const capture = page.getByRole("link", { name: "Capture receipt", exact: true });
await capture.focus();
const style = await capture.evaluate((el) => getComputedStyle(el));
expect(style.outlineStyle).toBe("solid");
expect(parseFloat(style.outlineOffset)).toBeGreaterThanOrEqual(2);
const box = await capture.boundingBox();
expect(box!.width).toBeGreaterThanOrEqual(44);
```

- [ ] **Step 3: Run the unit tests and confirm they fail.**
  - Run: `pnpm --filter frontend exec vitest run tests/unit/ui-foundation.test.tsx`
  - Expected: FAIL.
- [ ] **Step 4: Implement** the markup, icons, CSS, the heading text and the listed test renames.
- [ ] **Step 5: Run the unit suite.**
  - Run: `pnpm --filter frontend test`
  - Expected: PASS. The existing shell tests are unchanged: two "History" links, two "New transaction" links (sidebar + phone top bar), the Account menu Escape behaviour, and entry-focus omission of `.tab-bar`.
- [ ] **Step 6: Stop and report the files changed.**

### Task 4: Login and ledger select with DotField

**Files:**
- Create: `frontend/components/ui/dot-field.tsx`
- Modify: `frontend/app/auth-view.tsx` (markup/classes only; no logic change)
- Modify: `frontend/app/globals.css`: `.auth-*`, `.login-form`, `.ledger-select`, `.ledger-list`, `.dot-field*`
- Test: `frontend/tests/unit/dot-field.test.tsx` (create)
- Test: `frontend/tests/e2e/login-motion.spec.ts` (create)
- Test: `frontend/tests/e2e/shell.spec.ts:21-26` (listed change: login h1 is now "Sign in")

**Interfaces:**
- Consumes: `Button` from Task 2.
- Produces: `DotField()`, a client component with no props.
  - Root: `<div className="dot-field" aria-hidden="true" data-paused={hidden ? "" : undefined}>`.
  - Children (keyframes and masks from mockup `Main.dc.html`):
    - `.dot-field-glow`: `--leaf` radial glow at 0.35 opacity, `float` 26s;
    - `.dot-field-grid`: 22px dot grid of `rgba(30,27,22,.28)` with a centre mask, `drift` 60s linear;
    - inline `<svg>` with two `.dot-field-trail` paths in `#8C929C`: `stroke-dasharray="0 12"`, `stroke-linecap="round"`, `march` 9s and 14s.

**Behaviour:**
- `[data-paused] *` sets `animation-play-state: paused`.
- A `visibilitychange` listener sets `hidden` and is removed on unmount.
- `@media (prefers-reduced-motion: reduce)` sets `animation: none` on all `.dot-field *`.
- Below 640px the second trail is `display: none`.

**Pages:**
- **Login:** DotField behind a solid `--card` card (max 440px, radius 28, soft shadow). The card contains:
  - a 40px espresso rounded-square mark with "pe" in `--instrument-glow` (`aria-hidden`);
  - "Personal Expense Intelligence" as subhead `--ink-muted`;
  - `<h1>Sign in</h1>` at 34/700;
  - the existing form, restyled;
  - the submit as `Button variant="primary"` labelled "Sign in".
- **Ledger select:** the same card, with ledgers as rows in a grouped list inside `.ledger-list`. "Open ledger: X" names are unchanged.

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

- [ ] **Step 2: Write** `login-motion.spec.ts`:

```ts
test("login dot field animates and stops for reduced motion", async ({ page }) => {
  await page.goto("/login");
  const grid = page.locator(".dot-field-grid");
  expect(await grid.evaluate((el) => getComputedStyle(el).animationName)).not.toBe("none");
  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(await grid.evaluate((el) => getComputedStyle(el).animationName)).toBe("none");
});
test("keyboard focus on the espresso Sign in pill is visible outside the fill", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Password").focus();
  await page.keyboard.press("Tab");
  const button = page.getByRole("button", { name: "Sign in", exact: true });
  await expect(button).toBeFocused();
  const style = await button.evaluate((el) => getComputedStyle(el));
  expect(style.outlineStyle).toBe("solid");
  expect(parseFloat(style.outlineWidth)).toBeGreaterThanOrEqual(2);
  expect(parseFloat(style.outlineOffset)).toBeGreaterThanOrEqual(2);
});
```

- [ ] **Step 3: Run the unit test and confirm it fails.**
  - Run: `pnpm --filter frontend exec vitest run tests/unit/dot-field.test.tsx`
  - Expected: FAIL. Playwright runs on the supervisor's machine; Chromium cannot launch in the sandbox.
- [ ] **Step 4: Implement** the component, the restyled login and ledger select, and the CSS.
- [ ] **Step 5: Run the unit suite.**
  - Run: `pnpm --filter frontend test`
  - Expected: PASS. Update only an `auth-view` expectation that pins the old heading, and list it.
- [ ] **Step 6: Stop and report the files changed.**

### Task 5: Verification and visual review

- [ ] **Step 1: Run the frontend gates from the repo root.**
  - Run: `pnpm --filter frontend format && pnpm --filter frontend format:check && pnpm --filter frontend lint && pnpm --filter frontend typecheck && pnpm --filter frontend test && make check-frontend`
  - Expected: all pass.
- [ ] **Step 2 (supervisor): Rebuild with the synthetic env, then run Playwright.**
  - Rebuild: `NEXT_PUBLIC_SUPABASE_URL=https://synthetic.supabase.co NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_synthetic_test_only PEI_BACKEND_ORIGIN=http://127.0.0.1:8103 pnpm --filter frontend build`
  - Then run `npx playwright test` from `frontend/` with the same env.
  - Expected: all pass. The only changed expectations are the ones listed in Tasks 3–4.
- [ ] **Step 3 (supervisor): Screenshot review against mockup row D**, at 1440×900, 390×844 and 320×640.
  - Screens: login, ledger select, History shell, Reports shell, Receipts page, read-only shell.
  - Also check an 80-character ledger name.
  - Then rebuild the demo frontend with the real env.
- [ ] **Step 4: Report** in the HANDOFF format: files changed, token map, listed test changes, any contrast deviation with its measured ratio, and the commit message `feat(frontend): redesign foundation — tokens, glass shell and login (D1)`.
