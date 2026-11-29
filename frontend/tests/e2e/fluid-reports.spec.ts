import type { BrowserContext, Page } from "@playwright/test";
import { expect, login, mockMe, observeErrors, provider, test } from "./auth-support";
import { financialResources } from "./transaction-support";
import { reportGold, reportResources } from "./report-support";
import { targetResources } from "./target-support";

type MotionRecord = {
  kind: "month-in" | "month-out" | "bar" | "money";
  name: string;
  frames: (string | undefined)[];
  delay: number;
};
type Capture = { ready: boolean; names: string[]; pageSlide: boolean };
type MotionWindow = Window & {
  f5Money: MotionRecord[];
  f5Transitions: Capture[];
  f5Finished: Promise<unknown>[];
};
async function watchMotion(page: Page) {
  await page.addInitScript(() => {
    const state = window as unknown as MotionWindow;
    state.f5Money = [];
    state.f5Transitions = [];
    state.f5Finished = [];
    const animate = Element.prototype.animate;
    Element.prototype.animate = function (frames, options) {
      const animation = animate.call(this, frames, options);
      const figure = this.closest(".rolling-money");
      const kind = this.matches(".month-label > input")
        ? "month-in"
        : this.matches(".month-label > span")
          ? "month-out"
          : this.matches(".bar-list-fill")
            ? "bar"
            : figure
              ? "money"
              : null;
      if (kind) {
        state.f5Money.push({
          kind,
          name:
            figure?.getAttribute("aria-label") ??
            this.closest("li")?.querySelector("h4")?.textContent ??
            "",
          frames: (animation.effect as KeyframeEffect)
            .getKeyframes()
            .map((frame) => frame.transform as string | undefined),
          delay: animation.effect!.getTiming().delay ?? 0,
        });
        state.f5Finished.push(animation.finished.catch(() => {}));
      }
      return animation;
    };
    const start = document.startViewTransition.bind(document);
    document.startViewTransition = (...args: Parameters<Document["startViewTransition"]>) => {
      const update = typeof args[0] === "function" ? args[0] : args[0]?.update;
      const record: Capture = { ready: false, names: [], pageSlide: false };
      state.f5Transitions.push(record);
      const transition = start(async () => {
        await update?.();
      });
      state.f5Finished.push(transition.finished.catch(() => {}));
      void transition.ready.then(
        () => {
          record.ready = true;
          for (const animation of document.getAnimations()) {
            const effect = animation.effect as KeyframeEffect | null;
            const pseudo = effect?.pseudoElement ?? "";
            if (
              // Unmoved rows may run only their old/new image animations, not a group transform.
              /^::view-transition-(group|old|new)\(report-/.test(pseudo) ||
              pseudo.includes("target-reference")
            )
              record.names.push(pseudo);
            if (
              (pseudo === "::view-transition-old(page)" ||
                pseudo === "::view-transition-new(page)") &&
              effect
                ?.getKeyframes()
                .some(
                  (frame) =>
                    frame.transform &&
                    frame.transform !== "none" &&
                    frame.transform !== "translateX(0px)",
                )
            )
              record.pageSlide = true;
          }
        },
        () => {},
      );
      return transition;
    };
  });
}
async function settle(page: Page) {
  await page.evaluate(async () => {
    const state = window as unknown as MotionWindow;
    let count = 0;
    do {
      count = state.f5Finished.length;
      await Promise.all(state.f5Finished);
    } while (count !== state.f5Finished.length);
  });
}
async function resetMotion(page: Page) {
  await settle(page);
  await page.evaluate(() => {
    const state = window as unknown as MotionWindow;
    state.f5Money = [];
    state.f5Transitions = [];
    state.f5Finished = [];
  });
}
async function setup(page: Page, context: BrowserContext) {
  await page.clock.install({ time: new Date("2026-09-15T12:00:00Z") });
  await watchMotion(page);
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  const reports = await reportResources(context, auth.issuedTokens);
  const targets = await targetResources(context, auth.issuedTokens);
  const errors = observeErrors(page, () => [...auth.issuedTokens]);
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("heading", { name: "Today", exact: true })).toBeVisible();
  await expect(page.locator(".today-skeleton")).toHaveCount(0);
  return { reports, targets, errors };
}
async function openTargets(page: Page) {
  if (page.viewportSize()!.width < 1024) {
    await page.getByRole("button", { name: "Account", exact: true }).click();
    await page.locator(".account-menu").getByRole("link", { name: "Targets", exact: true }).click();
  } else {
    // Occasional pages sit under "More" in the sidebar.
    await page.locator(".navigation-more summary").click();
    await page
      .locator(".desktop-navigation")
      .getByRole("link", { name: "Targets", exact: true })
      .click();
  }
  await expect(page.getByRole("region", { name: "Saved target", exact: true })).toBeVisible();
}

for (const reducedMotion of ["no-preference", "reduce"] as const) {
  test(`F5 Reports: label direction, exact rolls and bar scales, list reflow (${reducedMotion})`, async ({
    page,
    context,
  }) => {
    await page.emulateMedia({ reducedMotion });
    const { reports, errors } = await setup(page, context);
    await page
      .getByRole("link", { name: "Reports", exact: true })
      .filter({ visible: true })
      .click();
    await expect(page.getByRole("status")).toContainText("Report ready");
    await resetMotion(page);
    for (const [nextMonth, direction, action] of [
      ["2026-08", "left", "Previous month"],
      ["2026-09", "right", "Next month"],
      ["2025-01", "left", "input"],
      ["2027-01", "right", "input"],
    ] as const) {
      const wire = reportGold(nextMonth);
      if (direction === "left") {
        const usd = wire.currencies[1];
        usd.outflows = "0.4001";
        usd.inflows = "1.1253";
        usd.net = "0.7252";
        usd.categories[0].outflows = "0.1500";
        usd.categories[0].inflows = "1.1253";
        usd.categories[0].net = "0.9753";
        usd.categories[3].inflows = "0.0000";
        usd.categories[3].net = "0.0000";
      }
      reports.queue.push({ body: wire });
      const count = reports.calls;
      if (action === "input") await page.getByLabel("Month", { exact: true }).fill(nextMonth);
      else await page.getByRole("button", { name: action, exact: true }).click();
      await expect(page.getByRole("status")).toContainText(
        `Applied month: ${nextMonth}. Report ready`,
      );
      await settle(page);
      expect(reports.calls).toBe(count + 1);
      const content = page.locator(".report-currency-content").first();
      await expect(content).toHaveCSS("transform", "none");
      expect(await content.evaluate((element) => element.getAnimations().length)).toBe(0);
      const scales = direction === "left" ? [0.9993, 1, 0.6662, 0] : [0.3331, 1, 0.6662, 0];
      expect(
        await page
          .getByRole("list", { name: "USD category cash flow", exact: true })
          .locator(".bar-list-fill")
          .evaluateAll((fills) =>
            fills.map((fill) => new DOMMatrixReadOnly(getComputedStyle(fill).transform).a),
          ),
      ).toEqual(scales);
      const summary = page.getByRole("region", { name: /USD summary$/ });
      await expect(
        summary.getByRole("img", {
          name: direction === "left" ? "$0.4001" : "$0.3001",
          exact: true,
        }),
      ).toBeVisible();
      await expect(
        summary.getByRole("img", {
          name: direction === "left" ? "+$1.1253" : "+$1.1002",
          exact: true,
        }),
      ).toBeVisible();
      await expect(
        summary.getByRole("img", {
          name: direction === "left" ? "+$0.7252" : "+$0.8001",
          exact: true,
        }),
      ).toBeVisible();
      await expect(
        page.getByRole("list", { name: "USD money in", exact: true }).getByRole("listitem"),
      ).toHaveCount(direction === "left" ? 1 : 2);
      const outgoing = page.getByRole("list", { name: "USD category cash flow", exact: true });
      await expect(
        outgoing.getByRole("img", { name: direction === "left" ? "$0.15" : "$0.05", exact: true }),
      ).toBeVisible();
      await expect(
        outgoing.getByRole("img", {
          name: direction === "left" ? "+$0.9753" : "+$0.9752",
          exact: true,
        }),
      ).toBeVisible();
      await expect(
        page
          .getByRole("list", { name: "USD money in", exact: true })
          .getByRole("img", { name: direction === "left" ? "+$1.1253" : "+$1.0252", exact: true }),
      ).toBeVisible();
      const motion = await page.evaluate(() => ({
        money: (window as unknown as MotionWindow).f5Money,
        transitions: (window as unknown as MotionWindow).f5Transitions,
      }));
      expect(motion.transitions.every((call) => !call.pageSlide)).toBe(true);
      if (reducedMotion === "reduce") {
        expect(motion.money).toEqual([]);
        expect(motion.transitions).toEqual([]);
      } else {
        expect(motion.money.find((call) => call.kind === "month-in")?.frames).toEqual([
          `translateX(${direction === "left" ? "-40" : "40"}%)`,
          "translateX(0px)",
        ]);
        expect(motion.money.find((call) => call.kind === "month-out")?.frames).toEqual([
          "translateX(0px)",
          `translateX(${direction === "left" ? "40" : "-40"}%)`,
        ]);
        expect(
          motion.money.some(
            (call) =>
              call.kind === "money" &&
              call.name === (direction === "left" ? "+$0.7252" : "+$0.8001"),
          ),
        ).toBe(true);
        expect(motion.money.find((call) => call.kind === "bar")?.frames).toEqual(
          direction === "left"
            ? ["scaleX(0.3331)", "scaleX(0.9993)"]
            : ["scaleX(0.9993)", "scaleX(0.3331)"],
        );
        expect(
          motion.transitions.some(
            (call) => call.ready && call.names.some((name) => name.includes("report-usd-")),
          ),
        ).toBe(true);
      }
      await resetMotion(page);
    }
    expect(errors.page + errors.csp).toBe(0);
    expect(errors.sensitive).toBe(false);
  });

  test(`F5 Targets: grid reveal, saved roll and compact clear (${reducedMotion})`, async ({
    page,
    context,
  }) => {
    await page.emulateMedia({ reducedMotion });
    const { targets, errors } = await setup(page, context);
    await openTargets(page);
    await resetMotion(page);
    const reveal = page.locator(".target-reveal");
    await expect(reveal).toHaveAttribute("data-open", "false");
    await expect(reveal).toHaveCSS("grid-template-rows", "0px");
    await page.getByRole("button", { name: "Set target", exact: true }).click();
    await expect(page.getByLabel("Amount", { exact: true })).toBeFocused();
    await expect(reveal).toHaveAttribute("data-open", "true");
    expect(await reveal.evaluate((node) => getComputedStyle(node).transitionProperty)).toBe(
      reducedMotion === "reduce" ? "none" : "grid-template-rows",
    );
    await page.getByLabel("Amount", { exact: true }).fill("12.34");
    await page.getByRole("button", { name: "Set target", exact: true }).click();
    await expect(page.getByRole("img", { name: "$12.34", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Edit target", exact: true }).click();
    await page.getByLabel("Amount", { exact: true }).fill("56.78");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByRole("img", { name: "$56.78", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Monthly targets", exact: true })).toBeFocused();
    await expect(reveal).toHaveCSS("grid-template-rows", "0px");
    await settle(page);
    const rolls = await page.evaluate(() => (window as unknown as MotionWindow).f5Money);
    if (reducedMotion === "reduce") expect(rolls).toEqual([]);
    else
      expect(rolls.find((call) => call.name === "$56.78")?.frames).toEqual([
        "translateY(-10%)",
        "translateY(-50%)",
      ]);
    await page.getByRole("button", { name: "Edit target", exact: true }).click();
    await page.getByRole("button", { name: "Clear target", exact: true }).click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Clear target", exact: true })
      .click();
    await expect(page.locator(".target-unset")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Monthly targets", exact: true })).toBeFocused();
    await expect(reveal).toHaveCSS("grid-template-rows", "0px");
    await settle(page);
    const transitions = await page.evaluate(
      () => (window as unknown as MotionWindow).f5Transitions,
    );
    if (reducedMotion === "reduce") expect(transitions).toEqual([]);
    else
      expect(
        transitions.some(
          (call) => call.ready && call.names.some((name) => name.includes("target-reference")),
        ),
      ).toBe(true);
    expect(targets.writes).toEqual(["POST", "PATCH", "DELETE"]);
    expect(errors.page + errors.csp).toBe(0);
    expect(errors.sensitive).toBe(false);
  });
}

for (const width of [1440, 390, 320]) {
  test(`polish: empty Money in uses the list inset at ${width}px`, async ({ page, context }) => {
    await page.setViewportSize({ width, height: 900 });
    await setup(page, context);
    await page
      .getByRole("link", { name: "Reports", exact: true })
      .filter({ visible: true })
      .click();
    await expect(page.getByRole("status")).toContainText("Report ready");
    await settle(page);
    const eur = page.getByRole("region", { name: "EUR cash flow", exact: true });
    const empty = eur.getByText("No money came in this month.", { exact: true });
    await expect(empty).toBeVisible();
    const padding = await empty.evaluate((element) => {
      const style = getComputedStyle(element);
      const card = element.closest(".report-category-group")!;
      const range = document.createRange();
      range.selectNodeContents(element);
      return {
        // Measured from the card's padding edge so the hairline border is not counted.
        inset:
          range.getBoundingClientRect().left - card.getBoundingClientRect().left - card.clientLeft,
        bottom: style.paddingBottom,
        shadow: getComputedStyle(card).boxShadow,
      };
    });
    const rowPadding = await eur
      .locator(".bar-list li")
      .first()
      .evaluate((element) => Number.parseFloat(getComputedStyle(element).paddingLeft));
    expect(padding.inset).toBe(rowPadding);
    expect(padding.bottom).toBe(`${rowPadding}px`);
    expect(padding.shadow).toBe("none");
  });
}
