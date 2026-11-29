import type { Page } from "@playwright/test";
import { reviewEnvironment } from "./proposal-support";
import { expect, observeErrors, test } from "./auth-support";
import {
  enterPurchase,
  moreDetails,
  newTransactionLink,
  openHistoryFilters,
  saved,
  startCapture,
} from "./transaction-support";

type Capture = {
  before: string[];
  after: string[];
  morph: boolean;
  collapse: boolean;
  ready: boolean;
};
type MotionWindow = Window & {
  f3Calls: Capture[];
  f3Finished: Promise<unknown>[];
  f3Wash: string[];
  f3WashCleared: number;
};
async function watchHistoryMotion(page: Page) {
  await page.addInitScript(() => {
    const state = window as unknown as MotionWindow;
    state.f3Calls = [];
    state.f3Finished = [];
    state.f3Wash = [];
    state.f3WashCleared = 0;
    const names = () =>
      Array.from(
        document.querySelectorAll<HTMLElement>(
          ".history-row, [data-transaction-surface], .transaction-sheet",
        ),
        (node) => getComputedStyle(node).viewTransitionName,
      ).filter((name) => name.startsWith("transaction-"));
    const start = document.startViewTransition.bind(document);
    document.startViewTransition = (...args: Parameters<Document["startViewTransition"]>) => {
      const update = typeof args[0] === "function" ? args[0] : args[0]?.update;
      const record: Capture = {
        before: names(),
        after: [],
        morph: false,
        collapse: false,
        ready: false,
      };
      state.f3Calls.push(record);
      const transition = start(async () => {
        await update?.();
        record.after = names();
      });
      state.f3Finished.push(transition.finished.catch(() => {}));
      void transition.ready.then(
        () => {
          record.ready = true;
          const animations = document.getAnimations();
          record.morph = animations.some((animation) =>
            (animation.effect as KeyframeEffect)?.pseudoElement?.startsWith(
              "::view-transition-group(transaction-",
            ),
          );
          record.collapse = animations.some(
            (animation) =>
              animation instanceof CSSAnimation && animation.animationName === "history-collapse",
          );
        },
        () => {},
      );
      return transition;
    };
    const seen = new WeakSet<Element>();
    new MutationObserver((records) => {
      for (const { target } of records) {
        if (!(target instanceof HTMLElement)) continue;
        if (target.classList.contains("transaction-saved-wash")) {
          if (!seen.has(target))
            state.f3Wash.push(
              target.dataset.transactionId ?? target.dataset.transactionSurface ?? "unknown",
            );
          seen.add(target);
        } else if (seen.has(target)) {
          seen.delete(target);
          state.f3WashCleared += 1;
        }
      }
    }).observe(document, { subtree: true, attributes: true, attributeFilter: ["class"] });
  });
}
async function finishMotion(page: Page) {
  await page.evaluate(async () => {
    const pending = (window as unknown as MotionWindow).f3Finished;
    let count = 0;
    do {
      count = pending.length;
      await Promise.all(pending);
    } while (pending.length !== count);
  });
}
async function countCalls(page: Page) {
  return page.evaluate(() => (window as unknown as MotionWindow).f3Calls.length);
}
async function expectMorph(page: Page, since: number, id: string) {
  await finishMotion(page);
  const calls = await page.evaluate(
    (since) => (window as unknown as MotionWindow).f3Calls.slice(since),
    since,
  );
  expect(
    calls.some(
      (call) =>
        call.ready &&
        call.morph &&
        call.before.includes(`transaction-${id}`) &&
        call.after.includes(`transaction-${id}`),
    ),
  ).toBe(true);
  for (const call of calls) {
    expect(new Set(call.before).size).toBe(call.before.length);
    expect(new Set(call.after).size).toBe(call.after.length);
  }
  await expect(page.locator('[style*="view-transition-name: transaction-"]')).toHaveCount(0);
}
async function backToHistory(page: Page) {
  const panel = page.getByRole("dialog", { name: "Transaction detail", exact: true });
  if (await panel.isVisible()) await panel.getByRole("button", { name: "Close dialog" }).click();
  else await page.getByRole("link", { name: "Back to history", exact: true }).click();
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
}

for (const reducedMotion of ["no-preference", "reduce"] as const) {
  test(`History open/close, edit, filters, pagination, void and saved wash: ${reducedMotion}`, async ({
    page,
    context,
  }) => {
    await page.emulateMedia({ reducedMotion });
    await watchHistoryMotion(page);
    const errors = observeErrors(page);
    const { resources } = await startCapture(page, context);
    const market = saved({ merchant_display_name: "F3 Market", occurred_on: "2026-10-09" });
    const income = saved({
      direction: "inflow",
      transaction_kind: "income",
      source_name: "F3 Income",
      occurred_on: "2026-10-10",
    });
    resources.records.push(
      market,
      income,
      ...Array.from({ length: 49 }, (_, index) =>
        saved({ merchant_display_name: `Older ${index}`, occurred_on: "2026-09-01" }),
      ),
    );
    await page.getByRole("button", { name: "Discard", exact: true }).click();
    await expect(page.locator(".history-row")).toHaveCount(50);
    await finishMotion(page);
    const row = page.getByRole("link", { name: "F3 Market", exact: true });
    let before = await countCalls(page);
    await row.click();
    await expect(page.locator(".transaction-detail .detail-counterparty")).toHaveText("F3 Market");
    if (reducedMotion === "no-preference") await expectMorph(page, before, market.id);
    before = await countCalls(page);
    await backToHistory(page);
    await expect(row).toBeFocused();
    if (reducedMotion === "no-preference") await expectMorph(page, before, market.id);

    const reads = resources.reads.history;
    before = await countCalls(page);
    await page.getByRole("button", { name: "Load more", exact: true }).click();
    await expect(page.locator(".history-row")).toHaveCount(51);
    await finishMotion(page);
    expect(resources.reads.history).toBe(reads + 1);
    if (reducedMotion === "no-preference") expect(await countCalls(page)).toBeGreaterThan(before);

    await openHistoryFilters(page);
    await page.getByLabel("Direction", { exact: true }).selectOption("inflow");
    before = await countCalls(page);
    const filterReads = resources.reads.history;
    await page.getByRole("button", { name: "Apply filters", exact: true }).click();
    await expect(page.locator(".history-row")).toHaveCount(1);
    await finishMotion(page);
    expect(resources.reads.history).toBe(filterReads + 1);
    if (reducedMotion === "no-preference") {
      expect(await countCalls(page)).toBeGreaterThan(before);
      const captures = await page.evaluate(
        (since) => (window as unknown as MotionWindow).f3Calls.slice(since),
        before,
      );
      expect(
        captures.some(
          (capture) =>
            capture.ready &&
            capture.before.includes(`transaction-${market.id}`) &&
            !capture.after.includes(`transaction-${market.id}`),
        ),
      ).toBe(true);
      expect(
        captures.some(
          (capture) => capture.ready && capture.after.includes(`transaction-${income.id}`),
        ),
      ).toBe(true);
    }
    before = await countCalls(page);
    await page.getByRole("button", { name: "Remove Money in filter", exact: true }).click();
    await expect(page.locator(".history-row")).toHaveCount(50);
    await finishMotion(page);
    if (reducedMotion === "no-preference") expect(await countCalls(page)).toBeGreaterThan(before);

    await row.click();
    await expect(page.locator(".detail-counterparty")).toHaveText("F3 Market");
    await finishMotion(page);
    before = await countCalls(page);
    await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
    await expect(page.getByRole("form", { name: "Manual transaction" })).toBeVisible();
    if (reducedMotion === "no-preference") await expectMorph(page, before, market.id);
    if (page.viewportSize()!.width >= 1024) await expect(page).toHaveURL("/transactions");
    await moreDetails(page);
    await page.getByLabel("Notes", { exact: true }).fill("F3 saved edit");
    before = await countCalls(page);
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.locator(".transaction-detail")).toContainText("F3 saved edit");
    if (reducedMotion === "no-preference") {
      await expectMorph(page, before, market.id);
      await expect
        .poll(() => page.evaluate(() => (window as unknown as MotionWindow).f3Wash))
        .toContain(market.id);
      await expect
        .poll(() => page.evaluate(() => (window as unknown as MotionWindow).f3WashCleared))
        .toBeGreaterThan(0);
    }
    await expect(page.locator(".transaction-saved-wash")).toHaveCount(0);

    // Voiding retains the existing audit-row contract and refreshes History once.
    before = await countCalls(page);
    await page.getByRole("button", { name: "Void transaction", exact: true }).click();
    await page
      .getByRole("dialog", { name: "Void this transaction?" })
      .getByRole("button", { name: "Void transaction", exact: true })
      .click();
    await expect(
      page.locator(".transaction-detail").getByText("Voided", { exact: true }),
    ).toBeVisible();
    await finishMotion(page);
    if (reducedMotion === "no-preference" && page.viewportSize()!.width >= 1024) {
      const captures = await page.evaluate(
        (since) => (window as unknown as MotionWindow).f3Calls.slice(since),
        before,
      );
      expect(
        captures.some(
          (capture) =>
            capture.ready &&
            capture.collapse &&
            capture.before.includes(`transaction-${market.id}`),
        ),
      ).toBe(true);
    }
    await backToHistory(page);
    // A voided transaction leaves the default History; focus falls back to the heading.
    await expect(row).toHaveCount(0);
    await expect(page.locator("#history-heading")).toBeFocused();
    await finishMotion(page);
    expect(resources.fixedList).toBe(true);
    expect(resources.writes).toHaveLength(2);

    await newTransactionLink(page).click();
    await enterPurchase(page, "3.2500");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.locator(".transaction-detail .detail-hero .money")).toHaveText("$3.25");
    const created = resources.records.at(-1)!;
    if (reducedMotion === "no-preference") {
      await expect
        .poll(() => page.evaluate(() => (window as unknown as MotionWindow).f3Wash))
        .toContain(created.id);
      await expect(page.locator(".transaction-saved-wash")).toHaveCount(0);
    } else {
      expect(await countCalls(page)).toBe(0);
      expect(await page.evaluate(() => (window as unknown as MotionWindow).f3Wash)).toEqual([]);
    }
    expect(errors.page + errors.csp).toBe(0);
  });

  test(`accepted proposal washes its controller-returned transaction: ${reducedMotion}`, async ({
    page,
    context,
  }) => {
    await page.emulateMedia({ reducedMotion });
    await watchHistoryMotion(page);
    const environment = await reviewEnvironment(page, context);
    await environment.open();
    await page.getByRole("button", { name: "Accept", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
    const id = environment.resources.records.at(-1)!.id;
    if (reducedMotion === "no-preference") {
      await expect
        .poll(() => page.evaluate(() => (window as unknown as MotionWindow).f3Wash))
        .toContain(id);
      await expect
        .poll(() => page.evaluate(() => (window as unknown as MotionWindow).f3WashCleared))
        .toBe(1);
      await expect(page.locator(".transaction-saved-wash")).toHaveCount(0);
    } else {
      expect(await countCalls(page)).toBe(0);
      expect(await page.evaluate(() => (window as unknown as MotionWindow).f3Wash)).toEqual([]);
    }
    expect(environment.controls.acceptStatuses).toEqual([201]);
    expect(environment.errors.page + environment.errors.csp).toBe(0);
  });
}

for (const width of [1440, 390, 320]) {
  test(`polish: detail facts share a solid content surface at ${width}px`, async ({
    page,
    context,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    const { resources } = await startCapture(page, context);
    resources.records.push(saved({ merchant_display_name: "Polish market" }));
    await page.getByRole("button", { name: "Discard", exact: true }).click();
    await page.getByRole("link", { name: "Polish market", exact: true }).click();
    await expect(page.locator(".detail-counterparty")).toHaveText("Polish market");
    const content = page.locator(".detail-scroll");
    await expect(content).toBeVisible();
    const surface = await content.evaluate((element) => {
      const facts = element.querySelector("dl")!;
      return {
        fill: getComputedStyle(element).backgroundColor,
        card: getComputedStyle(document.querySelector(".history-day > ul") ?? element)
          .getPropertyValue("--card")
          .trim(),
        border: getComputedStyle(facts).borderTopWidth,
        shadow: getComputedStyle(facts).boxShadow,
        radius: getComputedStyle(facts).borderTopLeftRadius,
        rows: [...facts.children].map((row) => getComputedStyle(row).borderBottomWidth),
      };
    });
    expect(surface.fill).toBe("rgb(251, 248, 242)");
    expect(surface.card).toBe("#fbf8f2");
    expect(surface.border).toBe("0px");
    expect(surface.shadow).toBe("none");
    expect(surface.radius).toBe("0px");
    expect(surface.rows.every((border) => border === "0px")).toBe(true);
    if (width >= 1024) {
      const panel = page.getByRole("dialog", { name: "Transaction detail", exact: true });
      await expect(panel).toHaveClass(/glass/);
      await expect(panel.getByRole("link", { name: "Back to history", exact: true })).toBeVisible();
      await expect(panel.getByRole("button", { name: "Close dialog", exact: true })).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(page.getByRole("link", { name: "Polish market", exact: true })).toBeFocused();
    }
  });
}
