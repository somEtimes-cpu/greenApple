import type { Page } from "@playwright/test";
import { expect, test } from "./auth-support";
import { proposalFixture, proposalId, receiptId, reviewEnvironment } from "./proposal-support";
import { newTransactionLink } from "./transaction-support";

type Named = { name: string; tag: string; text: string; top: number };
type Capture = {
  before: Named[];
  after: Named[];
  ready: boolean;
  morph: boolean;
  collapse: string[];
};
type MotionWindow = Window & {
  f4Calls: Capture[];
  f4Finished: Promise<unknown>[];
  f4Tracks: { frames: Keyframe[]; duration: number | CSSNumericValue | string | undefined }[];
  f4Wash: string[];
};
async function watchMotion(page: Page) {
  await page.addInitScript(() => {
    const state = window as unknown as MotionWindow;
    state.f4Calls = [];
    state.f4Finished = [];
    state.f4Tracks = [];
    state.f4Wash = [];
    const names = (): Named[] =>
      Array.from(document.querySelectorAll<HTMLElement>("[style]"))
        .filter((element) => /^(receipt|transaction)-/.test(element.style.viewTransitionName))
        .map((element) => ({
          name: getComputedStyle(element).viewTransitionName,
          tag: element.tagName,
          text: element.tagName === "BUTTON" ? element.textContent!.trim() : "",
          top: element.getBoundingClientRect().top,
        }));
    const start = document.startViewTransition.bind(document);
    document.startViewTransition = (...args: Parameters<Document["startViewTransition"]>) => {
      const update = typeof args[0] === "function" ? args[0] : args[0]?.update;
      const record: Capture = {
        before: names(),
        after: [],
        ready: false,
        morph: false,
        collapse: [],
      };
      state.f4Calls.push(record);
      const transition = start(async () => {
        await update?.();
        record.after = names();
      });
      state.f4Finished.push(transition.finished.catch(() => {}));
      void transition.ready.then(
        () => {
          record.ready = true;
          record.morph = document
            .getAnimations()
            .some((animation) =>
              /::view-transition-group\((receipt|transaction)-/.test(
                (animation.effect as KeyframeEffect)?.pseudoElement ?? "",
              ),
            );
          record.collapse = document
            .getAnimations()
            .flatMap((animation) =>
              animation instanceof CSSAnimation && animation.animationName === "history-collapse"
                ? [(animation.effect as KeyframeEffect)?.pseudoElement ?? ""]
                : [],
            );
        },
        () => {},
      );
      return transition;
    };
    const animate = Element.prototype.animate;
    Element.prototype.animate = function (frames, options) {
      if (this.classList.contains("receipt-track-fill"))
        state.f4Tracks.push({
          frames: frames as Keyframe[],
          duration: typeof options === "number" ? options : options?.duration,
        });
      return animate.call(this, frames, options);
    };
    new MutationObserver((records) => {
      for (const { target } of records) {
        if (target instanceof HTMLElement && target.classList.contains("transaction-saved-wash")) {
          const id = target.dataset.transactionSurface ?? target.dataset.transactionId;
          if (id && !state.f4Wash.includes(id)) state.f4Wash.push(id);
        }
      }
    }).observe(document, { subtree: true, attributes: true, attributeFilter: ["class"] });
  });
}
async function finish(page: Page) {
  await page.evaluate(async () => {
    const pending = (window as unknown as MotionWindow).f4Finished;
    let count: number;
    do {
      count = pending.length;
      await Promise.all(pending);
    } while (count !== pending.length);
  });
}
async function count(page: Page) {
  return page.evaluate(() => (window as unknown as MotionWindow).f4Calls.length);
}
async function morph(page: Page, since: number, name: string, beforeTag: string, afterTag: string) {
  await finish(page);
  const captures = await page.evaluate(
    (since) => (window as unknown as MotionWindow).f4Calls.slice(since),
    since,
  );
  const match = captures.find(
    (capture) =>
      capture.ready &&
      capture.morph &&
      capture.before.some((node) => node.name === name && node.tag === beforeTag) &&
      capture.after.some((node) => node.name === name && node.tag === afterTag),
  );
  expect(match).toBeTruthy();
  for (const capture of captures) {
    expect(new Set(capture.before.map((node) => node.name)).size).toBe(capture.before.length);
    expect(new Set(capture.after.map((node) => node.name)).size).toBe(capture.after.length);
  }
  await expect(
    page.locator(
      '[style*="view-transition-name: receipt-"], [style*="view-transition-name: transaction-"]',
    ),
  ).toHaveCount(0);
  return match!;
}
const olderId = "00000000-0000-4000-8000-000000000901";

for (const reducedMotion of ["no-preference", "reduce"] as const) {
  for (const source of ["Take a photo", "Upload files"] as const) {
    test(`${source} grows a card, advances stages, reviews and accepts: ${reducedMotion}`, async ({
      page,
      context,
    }) => {
      await page.emulateMedia({ reducedMotion });
      await watchMotion(page);
      const e = await reviewEnvironment(page, context, { capture: true });
      let stage = "queued";
      const file = {
        id: "00000000-0000-4000-8000-000000000500",
        file_order: 0,
        media_type: "image/png",
        state: "not_processed",
      };
      const older = {
        id: olderId,
        status: "saved",
        title: "Older receipt",
        pending_proposal_id: null,
        created_at: "2026-10-18T12:00:00Z",
        file_count: 0,
        first_file: null,
      };
      await context.route(/\/evidence\/bundles\?limit=20$/, (route) =>
        route.fulfill({
          headers: { "cache-control": "no-store" },
          json: {
            items: e.controls.exists
              ? [
                  {
                    ...older,
                    id: receiptId,
                    title: "Synthetic receipt",
                    status: stage,
                    first_file: file,
                    file_count: 1,
                  },
                  older,
                ]
              : [older],
            next_cursor: null,
          },
        }),
      );
      await context.route(new RegExp(`/evidence/bundles/${receiptId}\\?`), (route) => {
        e.controls.bundleReads++;
        return route.fulfill({
          headers: { "cache-control": "no-store" },
          json: {
            id: receiptId,
            title: "Synthetic receipt",
            created_at: older.created_at,
            status: e.controls.proposal.status === "accepted" ? "saved" : stage,
            pending_proposal_id:
              stage === "review_required" && e.controls.proposal.status === "pending"
                ? proposalId
                : null,
            files: [{ ...file, state: stage === "queued" ? "not_processed" : "processed" }],
            next_file_order: null,
          },
        });
      });
      await page.getByRole("button", { name: "Refresh", exact: true }).click();
      await expect(page.getByRole("button", { name: "Open Older receipt" })).toBeVisible();
      await finish(page);
      let before = await count(page);
      const chooser = page.waitForEvent("filechooser");
      await expect(page.getByRole("button", { name: "Upload files", exact: true })).toHaveCount(1);
      await page
        .locator(".receipt-capture-actions")
        .getByRole("button", { name: source, exact: true })
        .click();
      await (
        await chooser
      ).setFiles({ name: "synthetic-receipt.png", mimeType: "image/png", buffer: e.image });
      if (source === "Take a photo") {
        before = await count(page);
        await page.getByRole("button", { name: "Upload receipt", exact: true }).click();
      }
      const card = page.locator(`[data-receipt-id="${receiptId}"]`);
      await expect(card.getByRole("img", { name: "Reading the receipt" })).toBeVisible();
      if (reducedMotion === "no-preference") {
        const capture = await morph(page, before, `receipt-${receiptId}`, "BUTTON", "DIV");
        expect(capture.before.find((node) => node.name === `receipt-${receiptId}`)?.text).toBe(
          source,
        );
        expect(
          capture.after.find((node) => node.name === `receipt-${olderId}`)!.top,
        ).toBeGreaterThan(capture.before.find((node) => node.name === `receipt-${olderId}`)!.top);
      }
      stage = "interpreting";
      await expect(card.getByRole("img", { name: "Sorting the receipt" })).toBeVisible();
      await expect
        .poll(() =>
          card
            .locator("img")
            .evaluateAll(
              (images) => images.length === 1 && (images[0] as HTMLImageElement).naturalWidth > 0,
            ),
        )
        .toBe(true);
      stage = "review_required";
      e.controls.processing = false;
      await expect(card.getByRole("img", { name: "Ready to check" })).toBeVisible();
      if (reducedMotion === "no-preference") {
        const tracks = await page.evaluate(() => (window as unknown as MotionWindow).f4Tracks);
        expect(
          tracks.some(
            (track) =>
              track.frames[0].transform === `scaleX(${1 / 3})` &&
              track.frames[1].transform === `scaleX(${2 / 3})`,
          ),
        ).toBe(true);
        expect(
          tracks.some(
            (track) =>
              track.frames[0].transform === `scaleX(${2 / 3})` &&
              track.frames[1].transform === "scaleX(1)",
          ),
        ).toBe(true);
      }
      before = await count(page);
      await e.open();
      const review = page.getByRole("dialog", { name: "Review receipt", exact: true });
      if (reducedMotion === "no-preference")
        await morph(page, before, `receipt-${receiptId}`, "DIV", "DIALOG");
      before = await count(page);
      await review.getByRole("button", { name: "Close dialog" }).click();
      await expect(review).toHaveCount(0);
      await expect(card.getByRole("button", { name: "Check Synthetic receipt" })).toBeFocused();
      if (reducedMotion === "no-preference")
        await morph(page, before, `receipt-${receiptId}`, "DIALOG", "DIV");
      await e.open();
      await finish(page);
      before = await count(page);
      const reviewCountReads = e.controls.reviewCountReads;
      await review.getByRole("button", { name: "Accept", exact: true }).click();
      await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
      const id = e.resources.records.at(-1)!.id;
      if (reducedMotion === "no-preference") {
        await morph(page, before, `transaction-${id}`, "DIALOG", "DIV");
        await expect
          .poll(() => page.evaluate(() => (window as unknown as MotionWindow).f4Wash))
          .toContain(id);
        await expect(page.locator(".transaction-saved-wash")).toHaveCount(0);
      } else {
        expect(await count(page)).toBe(0);
        expect(await page.evaluate(() => (window as unknown as MotionWindow).f4Tracks)).toEqual([]);
        expect(await page.evaluate(() => (window as unknown as MotionWindow).f4Wash)).toEqual([]);
      }
      await expect.poll(() => e.controls.reviewCountReads).toBeGreaterThan(reviewCountReads);
      expect(e.controls.writes).toHaveLength(1);
      expect(e.controls.proposalReads).toBe(2);
      await expect(page.locator(".review-count-chip")).toHaveCount(0);
      expect(e.errors).toEqual({ page: 0, csp: 0, sensitive: false });
    });
  }

  test(`reject collapses and reflows while retaining receipt files: ${reducedMotion}`, async ({
    page,
    context,
  }) => {
    await page.emulateMedia({ reducedMotion });
    await watchMotion(page);
    const e = await reviewEnvironment(page, context);
    await context.route(/\/evidence\/bundles\?limit=20$/, (route) =>
      route.fulfill({
        headers: { "cache-control": "no-store" },
        json: {
          items: [
            {
              id: receiptId,
              status: "review_required",
              title: "Synthetic receipt",
              pending_proposal_id: proposalId,
              created_at: e.controls.proposal.created_at,
              file_count: 0,
              first_file: null,
            },
            {
              id: olderId,
              status: "saved",
              title: "Older receipt",
              pending_proposal_id: null,
              created_at: e.controls.proposal.created_at,
              file_count: 0,
              first_file: null,
            },
          ],
          next_cursor: null,
        },
      }),
    );
    await page.getByRole("button", { name: "Refresh", exact: true }).click();
    await expect(page.getByRole("button", { name: "Open Older receipt" })).toBeVisible();
    await finish(page);
    await e.open();
    await finish(page);
    const before = await count(page);
    const countReads = e.controls.reviewCountReads;
    await page.getByRole("button", { name: "Reject", exact: true }).click();
    await page
      .getByRole("dialog", { name: "Reject proposal?" })
      .getByRole("button", { name: "Reject", exact: true })
      .click();
    await expect(page.getByText("Draft rejected.", { exact: true })).toBeVisible();
    await expect(page.locator(`[data-receipt-id="${receiptId}"]`)).toHaveCount(0);
    await finish(page);
    if (reducedMotion === "no-preference") {
      const captures = await page.evaluate(
        (since) => (window as unknown as MotionWindow).f4Calls.slice(since),
        before,
      );
      expect(
        captures.some(
          (capture) =>
            capture.ready &&
            capture.collapse.includes(`::view-transition-old(receipt-${receiptId})`) &&
            capture.before.some(
              (node) => node.name === `receipt-${receiptId}` && node.tag === "DIV",
            ) &&
            !capture.after.some((node) => node.name === `receipt-${receiptId}`),
        ),
      ).toBe(true);
      expect(
        captures.some(
          (capture) =>
            capture.ready &&
            capture.after.find((node) => node.name === `receipt-${olderId}`)!.top <
              capture.before.find((node) => node.name === `receipt-${olderId}`)!.top,
        ),
      ).toBe(true);
    } else expect(await count(page)).toBe(0);
    await expect.poll(() => e.controls.reviewCountReads).toBeGreaterThan(countReads);
    await page.getByRole("button", { name: "View files" }).click();
    await expect(page.getByRole("list", { name: "Receipt files" })).toBeVisible();
    expect(e.controls.writes.map((write) => write.body)).toEqual([null]);
    expect(e.errors).toEqual({ page: 0, csp: 0, sensitive: false });
  });

  for (const destination of ["Today", "New transaction"] as const) {
    test(`${destination} composer morphs into draft and back: ${reducedMotion}`, async ({
      page,
      context,
    }) => {
      await page.emulateMedia({ reducedMotion });
      await watchMotion(page);
      const e = await reviewEnvironment(page, context);
      const proposal = {
        ...proposalFixture(),
        origin: "natural_language",
        evidence_bundle_id: null,
      };
      let creates = 0;
      await context.route(/\/api\/v1\/ledgers\/[^/]+\/proposals$/, (route) => {
        creates++;
        expect(route.request().postDataJSON()).toEqual({
          text: "paid 54.7525 for synthetic groceries",
        });
        return route.fulfill({
          status: 201,
          headers: { "cache-control": "no-store" },
          json: proposal,
        });
      });
      if (destination === "Today")
        await page
          .getByRole("link", { name: "Today", exact: true })
          .filter({ visible: true })
          .click();
      else await newTransactionLink(page).click();
      const composer = page.getByRole("form", { name: "Describe a transaction" });
      await composer
        .getByLabel("Quick add", { exact: true })
        .fill("paid 54.7525 for synthetic groceries");
      await finish(page);
      let before = await count(page);
      await composer.getByRole("button", { name: "Make a draft", exact: true }).click();
      const review = page.getByRole("dialog", { name: "Review transaction", exact: true });
      await expect(review.getByRole("button", { name: "Accept", exact: true })).toBeVisible();
      if (reducedMotion === "no-preference")
        await morph(page, before, "receipt-draft", "FORM", "DIALOG");
      before = await count(page);
      await review.getByRole("button", { name: "Close dialog" }).click();
      await expect(review).toHaveCount(0);
      await expect(composer.getByLabel("Quick add", { exact: true })).toHaveValue(
        "paid 54.7525 for synthetic groceries",
      );
      if (reducedMotion === "no-preference")
        await morph(page, before, "receipt-draft", "DIALOG", "FORM");
      else expect(await count(page)).toBe(0);
      expect(creates).toBe(1);
      expect(e.controls.proposalReads).toBe(0);
      expect(e.controls.writes).toEqual([]);
      expect(e.errors).toEqual({ page: 0, csp: 0, sensitive: false });
    });
  }
}
