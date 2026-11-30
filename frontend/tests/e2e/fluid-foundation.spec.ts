import type { Page } from "@playwright/test";
import { expect, login, mockMe, observeErrors, provider, test } from "./auth-support";
import { financialResources } from "./transaction-support";
import { openFullReport, reportGold, reportResources } from "./report-support";

type TransitionRecord = {
  direction: string | null;
  width: number;
  slide: boolean;
  lens: boolean;
  anchored: boolean;
  duration: string;
  pointerEvents: string;
};
type MotionWindow = Window & {
  f1TransitionCalls: { direction: string | null; width: number }[];
  f1Transitions: TransitionRecord[];
  f1TransitionFailures: number;
  f1Rolls: number;
};

async function watchMotion(page: Page) {
  await page.addInitScript(() => {
    const state = window as unknown as MotionWindow;
    state.f1TransitionCalls = [];
    state.f1Transitions = [];
    state.f1TransitionFailures = 0;
    state.f1Rolls = 0;
    const original = document.startViewTransition.bind(document);
    document.startViewTransition = (...args: Parameters<Document["startViewTransition"]>) => {
      const call = { direction: document.documentElement.dataset.nav ?? null, width: innerWidth };
      state.f1TransitionCalls.push(call);
      const transition = original(...args);
      void transition.ready.then(
        () => {
          const root = document.documentElement;
          state.f1Transitions.push({
            ...call,
            slide: document
              .getAnimations()
              .some(
                (animation) =>
                  animation instanceof CSSAnimation && animation.animationName === "page-slide",
              ),
            lens: document
              .getAnimations()
              .some(
                (animation) =>
                  (animation.effect as KeyframeEffect)?.pseudoElement ===
                  "::view-transition-group(lens)",
              ),
            anchored: ["topbar", "tabbar"].every(
              (name) =>
                getComputedStyle(root, `::view-transition-group(${name})`).animationName === "none",
            ),
            duration: getComputedStyle(root, "::view-transition-group(lens)").animationDuration,
            pointerEvents: getComputedStyle(root, "::view-transition").pointerEvents,
          });
        },
        () => {
          state.f1TransitionFailures += 1;
        },
      );
      return transition;
    };
    const animate = Element.prototype.animate;
    Element.prototype.animate = function (...args: Parameters<Element["animate"]>) {
      if (this.classList.contains("rolling-money-strip")) state.f1Rolls += 1;
      return animate.apply(this, args);
    };
  });
}

test("root springs work before hydration under the strict nonce CSP", async ({ page, context }) => {
  const errors = observeErrors(page);
  // No JavaScript is needed to deliver or apply the root motion tokens.
  await context.route("**/_next/**/*.js*", (route) => route.abort());
  const response = await page.goto("/login", { waitUntil: "domcontentloaded" });
  const policy = response!.headers()["content-security-policy"];
  expect(policy.includes("unsafe-inline")).toBe(false);
  const tokenStyle = page.locator("style#motion-tokens");
  await expect(tokenStyle).toHaveCount(1);
  const nonce = await tokenStyle.evaluate((style) => (style as HTMLStyleElement).nonce);
  expect(policy.includes(`style-src 'self' 'nonce-${nonce}'`)).toBe(true);
  for (const name of ["snappy", "gentle", "fluid"]) {
    const values = await page.evaluate((name) => {
      const style = getComputedStyle(document.documentElement);
      return [style.getPropertyValue(`--ease-${name}`), style.getPropertyValue(`--dur-${name}`)];
    }, name);
    expect(values[0].trim().startsWith("linear(")).toBe(true);
    expect(parseFloat(values[1])).toBeGreaterThan(0);
  }
  expect(errors.csp).toBe(0);
});

for (const reducedMotion of ["no-preference", "reduce"] as const) {
  test(`shell navigation morphs one lens, anchors bars and respects ${reducedMotion}`, async ({
    page,
    context,
  }) => {
    await page.emulateMedia({ reducedMotion });
    const auth = await provider(context);
    await mockMe(context, auth);
    await financialResources(context, auth);
    await reportResources(context, auth.issuedTokens);
    await context.route("**/evidence/bundles?**", (route) =>
      route.fulfill({ json: { items: [], next_cursor: null } }),
    );
    await context.route("**/evidence/review-count", (route) =>
      route.fulfill({ json: { count: 3 } }),
    );
    const errors = observeErrors(page);
    await watchMotion(page);
    await page.goto("/login");
    await login(page);
    await expect(page.getByRole("heading", { name: "Today", level: 1 })).toBeVisible();
    for (const width of [1440, 1024, 390, 320]) {
      await page.setViewportSize({ width, height: 900 });
      const nav = page.locator(width < 1024 ? ".tab-bar" : ".desktop-navigation");
      // The sidebar shows four everyday places, with Claims, Targets and Learned folded
      // under "More". Phones swap Today for Account; Today stays on the ledger button.
      const phone = width < 1024;
      const expected = phone
        ? ["Add receipt", "History", "Reports", "Account"]
        : ["Today", "History", "Reports", "Receipts"];
      const visits = phone
        ? ["History", "Add receipt, 3 to review", "Reports", "History", "Account"]
        : ["History", "Receipts, 3 to review", "Reports", "History", "Today"];
      await expect(nav.getByRole("link")).toHaveCount(expected.length);
      for (const [index, name] of expected.entries())
        // Receipts carries the review count once a page has read it.
        await expect(nav.getByRole("link").nth(index)).toHaveAccessibleName(
          new RegExp(`^${name}(, \\d+ to review)?$`),
        );
      for (const name of visits) {
        await nav.getByRole("link", { name, exact: true }).click();
        await expect(nav.getByRole("link", { name, exact: true })).toHaveAttribute(
          "aria-current",
          "page",
        );
        await expect(nav.locator(".navigation-lens")).toHaveCount(1);
        expect(
          await page
            .locator(".navigation-lens")
            .evaluateAll(
              (elements) =>
                elements.filter(
                  (element) =>
                    getComputedStyle(element).viewTransitionName === "lens" &&
                    element.getClientRects().length,
                ).length,
            ),
        ).toBe(1);
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        );
        // Wait for the current transition so the next click tests a separate navigation.
        await page.evaluate(async () => {
          await Promise.all(
            document
              .getAnimations()
              .filter((animation) => (animation.effect as KeyframeEffect)?.pseudoElement)
              .map((animation) => animation.finished.catch(() => {})),
          );
        });
        await expect(page.locator("html")).not.toHaveAttribute("data-nav");
      }
      if (width >= 1024) {
        const more = nav.locator(".navigation-more");
        await more.locator("summary").click();
        await expect(nav.getByRole("link")).toHaveCount(7);
        await expect(more.getByRole("link", { name: "Claims", exact: true })).toHaveAttribute(
          "href",
          "/reimbursements",
        );
        await more.locator("summary").click();
        await expect(nav.getByRole("link")).toHaveCount(4);
      }
      if (phone)
        await expect(
          page.locator(".account-view").getByRole("link", { name: "Targets" }),
        ).toHaveAttribute("href", "/targets");
    }
    const records = await page.evaluate(() => (window as unknown as MotionWindow).f1Transitions);
    const calls = await page.evaluate(() => (window as unknown as MotionWindow).f1TransitionCalls);
    expect(records.every((record) => record.anchored && record.pointerEvents === "none")).toBe(
      true,
    );
    if (reducedMotion === "reduce") {
      expect(calls).toHaveLength(0);
      expect(records).toHaveLength(0);
    } else {
      for (const width of [1440, 1024, 390, 320]) {
        for (const direction of ["forward", "back"]) {
          expect(calls.some((call) => call.width === width && call.direction === direction)).toBe(
            true,
          );
          expect(
            records.some(
              (record) =>
                record.width === width &&
                record.direction === direction &&
                record.slide &&
                record.lens,
            ),
          ).toBe(true);
        }
      }
      expect(records.some((record) => record.slide)).toBe(true);
      expect(records.some((record) => record.lens)).toBe(true);
    }
    expect(
      await page.evaluate(() => (window as unknown as MotionWindow).f1TransitionFailures),
    ).toBe(0);
    expect(errors.page + errors.csp).toBe(0);
  });

  test(`money rolls from remembered figures and resolves immediately with ${reducedMotion}`, async ({
    page,
    context,
  }) => {
    await page.emulateMedia({ reducedMotion });
    const auth = await provider(context);
    await mockMe(context, auth);
    await financialResources(context, auth);
    const reports = await reportResources(context, auth.issuedTokens);
    await watchMotion(page);
    await page.goto("/login");
    await login(page);
    await page
      .getByRole("link", { name: "History", exact: true })
      .filter({ visible: true })
      .click();
    await openFullReport(page);
    const view = page.getByRole("region", { name: "Cash flow report", exact: true });
    await expect(view.getByRole("status")).toContainText("Report ready");
    const rollsBefore = await page.evaluate(() => (window as unknown as MotionWindow).f1Rolls);
    const month = view.getByLabel("Month", { exact: true });
    const original = await month.inputValue();
    const next = original === "2026-09" ? "2026-08" : "2026-09";
    const report = reportGold(next);
    report.currencies[1].net = "0.9001";
    report.currencies[1].inflows = "1.2002";
    reports.queue.push({ body: report });
    await month.fill(next);
    await expect(view.getByRole("img", { name: "+$0.9001", exact: true })).toBeVisible();
    const rolled =
      (await page.evaluate(() => (window as unknown as MotionWindow).f1Rolls)) - rollsBefore;
    expect(rolled > 0).toBe(reducedMotion === "no-preference");
    const figure = view.getByRole("img", { name: "+$0.9001", exact: true });
    await expect(figure.locator(".rolling-money-visual")).toHaveAttribute("aria-hidden", "true");
    await page.emulateMedia({ reducedMotion: "reduce" });
    await expect
      .poll(() => figure.evaluate((element) => element.getAnimations({ subtree: true }).length))
      .toBe(0);
    expect(
      await figure.evaluate((element) =>
        Array.from(element.querySelectorAll<HTMLElement>(".rolling-money-strip")).every((strip) => {
          const matrix = new DOMMatrixReadOnly(getComputedStyle(strip).transform);
          return (
            Math.abs(
              matrix.m42 +
                (Number(strip.dataset.digit) * strip.getBoundingClientRect().height) / 10,
            ) < 1
          );
        }),
      ),
    ).toBe(true);
  });
}
