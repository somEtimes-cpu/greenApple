import {
  actor,
  expect,
  login,
  mockMe,
  observeErrors,
  provider,
  signOutFromAccount,
  test,
} from "./auth-support";
import { financialResources } from "./transaction-support";

test("mobile capture has an external keyboard focus ring and a touch target", async ({
  page,
  context,
}, testInfo) => {
  test.skip(testInfo.project.name !== "mobile-chromium", "Phone capture control");
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  await page.goto("/login");
  await login(page);
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
  const capture = page.getByRole("link", { name: "Add receipt", exact: true });
  await expect(capture).toBeVisible();
  // Reach the control with the keyboard so :focus-visible reflects real keyboard use.
  for (let step = 0; step < 40; step += 1) {
    if (await capture.evaluate((element) => element === document.activeElement)) break;
    await page.keyboard.press("Tab");
  }
  await expect(capture).toBeFocused();
  const style = await capture.evaluate((el) => {
    const computed = getComputedStyle(el);
    return {
      outlineStyle: computed.outlineStyle,
      outlineWidth: computed.outlineWidth,
      outlineOffset: computed.outlineOffset,
    };
  });
  expect(style.outlineStyle).toBe("solid");
  expect(parseFloat(style.outlineWidth)).toBeGreaterThanOrEqual(2);
  expect(parseFloat(style.outlineOffset)).toBeGreaterThanOrEqual(2);
  const box = await capture.evaluate((element) => element.getBoundingClientRect().toJSON());
  expect(box.width).toBeGreaterThanOrEqual(44);
  expect(box.height).toBeGreaterThanOrEqual(44);
});

test("production shell loads with responsive Tailwind styles", async ({ page }) => {
  const errors = observeErrors(page);
  const response = await page.goto("/login");
  expect(response?.status()).toBe(200);
  await expect(page).toHaveTitle("Personal Expense Intelligence");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  const main = page.getByRole("main");
  await expect(main).toBeVisible();
  await expect(
    page.getByRole("heading", {
      name: "Sign in",
      level: 1,
    }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeVisible();
  // Computed styles prove that the production stylesheet is loaded.
  await expect(main).toHaveCSS("padding-top", "24px");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  await page.getByLabel("Email").focus();
  expect(
    await page
      .getByLabel("Email")
      .evaluate((element) => getComputedStyle(element).outlineStyle === "solid"),
  ).toBe(true);
  expect(
    await page
      .getByRole("button", { name: "Sign in", exact: true })
      .evaluate((element) => element.getBoundingClientRect().height >= 44),
  ).toBe(true);
  const policy = response!.headers()["content-security-policy"];
  expect(
    policy.includes("'nonce-") &&
      !policy.includes("unsafe-inline") &&
      !policy.includes("unsafe-eval"),
  ).toBe(true);
  const html = await response!.text();
  expect(html.includes("Connecting securely") && !html.includes("synthetic@example.invalid")).toBe(
    true,
  );
  const second = await page.request.get("/login");
  expect(second.headers()["content-security-policy"] !== policy).toBe(true);
  expect(errors.page + errors.csp).toBe(0);
  expect(errors.sensitive).toBe(false);
});

test("responsive shell exposes navigation and account actions in both themes", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  await page.goto("/login");
  await login(page);
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  const navigation = page.getByRole("navigation", { name: "Transactions", exact: true });
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
  await expect(page.getByText(actor.displayName, { exact: true })).toHaveCount(0);
  await expect(
    page.getByRole("heading", { name: "Personal Expense Intelligence", exact: true }),
  ).toHaveCount(0);
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    // The canvas follows the system appearance.
    await expect(page.locator("body")).toHaveCSS(
      "background-color",
      colorScheme === "light" ? "rgb(239, 234, 224)" : "rgb(21, 19, 15)",
    );
    for (const width of [320, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await expect(navigation.getByRole("link", { name: "History", exact: true })).toBeVisible();
      await expect(
        page.locator(".top-bar").getByRole("link", {
          name: "Add payment",
          exact: true,
        }),
      ).toBeVisible();
      await expect(page.locator(width < 1024 ? ".tab-bar" : ".desktop-navigation")).toBeVisible();
      const skip = page.getByRole("link", { name: "Skip to content", exact: true });
      await expect(skip).toHaveCSS("clip-path", "inset(50%)");
      await skip.focus();
      await expect(skip).toHaveCSS("clip-path", "none");
      await expect(skip).toHaveCSS("top", "8px");
      await navigation.getByRole("link", { name: "History", exact: true }).focus();
      await expect(skip).toHaveCSS("clip-path", "inset(50%)");
      if (width < 1024) {
        const plus = page.locator(".tab-capture svg");
        await expect(plus).toBeVisible();
        expect(
          await plus.evaluate(
            (element) =>
              getComputedStyle(element).color !==
              getComputedStyle(element.parentElement!).backgroundColor,
          ),
        ).toBe(true);
        const title = page.locator(".top-bar-title > span:first-child");
        await expect(title).toHaveCSS("white-space", "nowrap");
        await expect(title).toHaveCSS("text-overflow", "ellipsis");
        await expect(page.getByRole("button", { name: "Refresh", exact: true })).toHaveText("");
        const slots = await page
          .locator(".tab-bar > a")
          .evaluateAll((elements) =>
            elements.map(
              (element) =>
                element.getBoundingClientRect().x + element.getBoundingClientRect().width / 2,
            ),
          );
        const gaps = slots.slice(1).map((center, index) => center - slots[index]);
        expect(Math.max(...gaps) - Math.min(...gaps)).toBeLessThan(1);
      } else {
        // Desktop: the top bar is a full-height sticky sidebar.
        await expect(page.locator(".top-bar")).toHaveCSS("position", "sticky");
        await expect(page.locator(".top-bar")).toHaveCSS("top", "0px");
        expect(
          await page
            .locator(".top-bar")
            .evaluate((element) => element.getBoundingClientRect().width),
        ).toBeLessThan(260);
      }
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true);
    }
  }
  // A data-theme attribute is not an appearance switch; only the system setting is.
  await page.emulateMedia({ colorScheme: "light" });
  await page.locator("html").evaluate((element) => element.setAttribute("data-theme", "light"));
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(239, 234, 224)");
  await page.locator("html").evaluate((element) => element.setAttribute("data-theme", "dark"));
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(239, 234, 224)");
  await page.getByRole("button", { name: "Account", exact: true }).click();
  await expect(
    page.locator(".account-menu").getByRole("link", { name: "Choose ledger", exact: true }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Account", exact: true })).toBeFocused();
  await signOutFromAccount(page);
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
});

test("Receipts preserves navigation labels and compact-title reduced-motion fallback", async ({
  page,
  context,
}) => {
  const { reviewEnvironment } = await import("./proposal-support");
  const e = await reviewEnvironment(page, context);
  const nav = page.locator(page.viewportSize()!.width < 1024 ? ".tab-bar" : ".desktop-navigation");
  // The fixture has a pending proposal, so the review count joins the link name.
  await expect(nav.locator('a[href="/evidence"]').first()).toHaveAccessibleName(
    /^Receipts(, \d+ to review)?$/,
  );
  await expect(page.locator(".top-bar-compact-title")).toHaveText("Receipts");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(page.locator("#receipts-heading")).toHaveCSS("animation-name", "none");
  await expect(page.locator(".top-bar-compact-title")).toHaveCSS("opacity", "0");
  expect(e.controls.listReads).toBe(2);
  expect(e.controls.proposalReads).toBe(0);
});

test("Receipts review count is shared by nav surfaces, refreshes across routes, and fails quietly", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  let count = 3;
  let status = 200;
  const requests: string[] = [];
  await context.route("**/evidence/review-count", async (route) => {
    const request = route.request();
    requests.push(request.url());
    expect(auth.issuedTokens.has((request.headers().authorization ?? "").slice(7))).toBe(true);
    expect(request.headers().cookie).toBeUndefined();
    await route.fulfill({
      status,
      headers: { "cache-control": "no-store" },
      json:
        status === 200
          ? { count }
          : {
              error: { code: "evidence_unavailable", message: "private-count-error", details: {} },
            },
    });
  });
  await context.route("**/evidence/bundles?**", (route) =>
    route.fulfill({
      headers: { "cache-control": "no-store" },
      json: { items: [], next_cursor: null },
    }),
  );
  await page.goto("/login");
  await login(page);
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  const link = page.getByRole("link", { name: "Receipts, 3 to review", exact: true });
  await expect(link).toBeVisible();
  for (const width of [320, 430, 1440]) {
    await page.setViewportSize({ width, height: 800 });
    await expect(link).toBeVisible();
    const chip = link.locator(".review-count-chip");
    await expect(chip).toHaveCSS("background-color", "rgb(127, 178, 74)");
    const box = (await link.boundingBox())!;
    // Touch layouts keep 44px targets; the pointer sidebar uses 40px rows.
    const target = width < 1024 ? 44 : 40;
    expect(box.width).toBeGreaterThanOrEqual(target);
    expect(box.height).toBeGreaterThanOrEqual(target);
    const chipBox = (await chip.boundingBox())!;
    expect(chipBox.x).toBeGreaterThanOrEqual(0);
    expect(chipBox.x + chipBox.width).toBeLessThanOrEqual(width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
  }
  count = 2;
  await link.click();
  await expect(
    page.getByRole("link", { name: "Receipts, 2 to review", exact: true }),
  ).toBeVisible();
  count = 0;
  await page.getByRole("link", { name: "History", exact: true }).click();
  await expect(page.getByRole("link", { name: "Receipts", exact: true })).toBeVisible();
  count = 1;
  await page.getByRole("link", { name: "Receipts", exact: true }).click();
  await expect(
    page.getByRole("link", { name: "Receipts, 1 to review", exact: true }),
  ).toBeVisible();
  status = 503;
  await page.getByRole("link", { name: "History", exact: true }).click();
  await expect(page.getByRole("link", { name: "Receipts", exact: true })).toBeVisible();
  await expect(page.getByText("private-count-error")).toHaveCount(0);
  expect(
    requests.every(
      (url) => new URL(url).pathname === `/api/v1/ledgers/${actor.ledgerId}/evidence/review-count`,
    ),
  ).toBe(true);
  await signOutFromAccount(page);
  await expect(page.locator(".review-count-chip")).toHaveCount(0);
});

test("top left goes home from any page and is sized to the ledger name", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  const errors = observeErrors(page);
  await page.goto("/login");
  await login(page);
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
  const home = page.locator(".top-bar-ledger");
  await expect(home).toHaveAccessibleName(/^Home, /);
  // On phones it fits the name instead of stretching across the bar; on desktop it is
  // a row of the sidebar.
  if (page.viewportSize()!.width < 1024) {
    const { pill, bar } = await home.evaluate((element) => ({
      pill: element.getBoundingClientRect().width,
      bar: element.closest(".top-bar")!.getBoundingClientRect().width,
    }));
    expect(pill).toBeLessThan(Math.min(240, bar * 0.6));
  }
  await home.click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { name: "Choose ledger" })).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  expect(errors.page + errors.csp).toBe(0);
});
