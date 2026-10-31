import { act, cleanup, render } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import {
  receiptCapture,
  receiptCard,
  receiptOrigin,
  cancelReceiptMotion,
} from "../../features/evidence/receipt-motion";
import { ReceiptList } from "../../features/evidence/receipt-list";
import { historyCapture, cancelHistoryMotion } from "../../features/transactions/history-motion";
import { withViewTransition } from "../../lib/navigation-transition";
import { list, deferred, flush } from "./evidence-support";

const id = list.items[0].id;
function native(reduced = false) {
  const listeners = new Set<() => void>();
  const preference = {
    matches: reduced,
    addEventListener: (_: string, fn: () => void) => listeners.add(fn),
    removeEventListener: (_: string, fn: () => void) => listeners.delete(fn),
  };
  vi.stubGlobal("matchMedia", () => preference);
  const calls: {
    update: () => void | Promise<void>;
    ready: ReturnType<typeof deferred<void>>;
    finished: ReturnType<typeof deferred<void>>;
    skipTransition: ReturnType<typeof vi.fn>;
  }[] = [];
  const start = vi.fn((update: () => void | Promise<void>) => {
    const call = {
      update,
      ready: deferred<void>(),
      finished: deferred<void>(),
      skipTransition: vi.fn(),
    };
    calls.push(call);
    return {
      ready: call.ready.promise,
      finished: call.finished.promise,
      skipTransition: call.skipTransition,
    };
  });
  Object.defineProperty(document, "startViewTransition", { configurable: true, value: start });
  return {
    calls,
    start,
    reduce() {
      preference.matches = true;
      for (const fn of listeners) fn();
    },
  };
}
function surfaces() {
  document.body.innerHTML = `<button id="capture">Capture</button><div data-receipt-id="${id}"><button>Review</button></div><form class="describe-entry"><button>Create draft</button></form>`;
  const review = document.createElement("dialog");
  review.className = "receipt-review";
  review.open = true;
  review.innerHTML = '<span data-transition-ready="true"></span>';
  return {
    capture: document.getElementById("capture")!,
    card: receiptCard(id)!,
    composer: document.querySelector<HTMLElement>("form")!,
    review,
  };
}
afterEach(() => {
  cleanup();
  cancelReceiptMotion();
  cancelHistoryMotion();
  document.body.replaceChildren();
  Reflect.deleteProperty(document, "startViewTransition");
  vi.unstubAllGlobals();
});

test("origin is the touched card or composer, otherwise the exact capture/upload control", () => {
  const { card, composer, capture } = surfaces();
  expect(receiptOrigin(card.querySelector("button"))).toBe(card);
  expect(receiptOrigin(composer.querySelector("button"))).toBe(composer);
  expect(receiptOrigin(capture)).toBe(capture);
  expect(receiptOrigin(null)).toBeNull();
});

test("card and review share exactly one CSSOM name per snapshot and restore prior styles", () => {
  const { card, review } = surfaces();
  card.style.viewTransitionName = "previous";
  const open = receiptCapture({ id, destination: "review" });
  open.before();
  expect(card.style.viewTransitionName).toBe(`receipt-${id}`);
  expect(open.after()).toBe(false);
  document.body.append(review);
  expect(open.after()).toBe(true);
  expect(card.style.viewTransitionName).toBe("previous");
  expect(review.style.viewTransitionName).toBe(`receipt-${id}`);
  open.cleanup();
  expect(review.style.viewTransitionName).toBe("");
  const close = receiptCapture({ id, origin: review, destination: "card" });
  close.before();
  review.remove();
  close.after();
  expect(card.style.viewTransitionName).toBe(`receipt-${id}`);
  close.cleanup();
  expect(card.style.viewTransitionName).toBe("previous");
});

test("composer and draft exchange a name; closing restores the composer", () => {
  const { composer, review } = surfaces();
  const open = receiptCapture({ origin: composer, destination: "review" });
  open.before();
  document.body.append(review);
  open.after();
  expect(composer.style.viewTransitionName).toBe("");
  expect(review.style.viewTransitionName).toBe("receipt-draft");
  open.cleanup();
  const close = receiptCapture({ origin: review, target: composer, destination: "composer" });
  close.before();
  review.remove();
  close.after();
  expect(composer.style.viewTransitionName).toBe("receipt-draft");
  close.cleanup();
});

test("rejection names the departing card separately from its dialog, leaving siblings to reflow", () => {
  const { card, review } = surfaces();
  document.body.append(review);
  const capture = receiptCapture({
    id,
    origin: review,
    destination: "remove",
    list: document.body,
  });
  capture.before();
  expect(card.style.viewTransitionName).toBe(`receipt-${id}`);
  expect(review.style.viewTransitionName).toBe(`receipt-review-${id}`);
  card.remove();
  review.remove();
  capture.after();
  expect(document.querySelector('[style*="view-transition-name"]')).toBeNull();
  capture.cleanup();
});

test("accepted review uses F3's transaction name and waits for loaded detail", () => {
  const { review } = surfaces();
  document.body.append(review);
  const capture = historyCapture({ id, origin: review, destination: "surface" });
  capture.before();
  expect(review.style.viewTransitionName).toBe(`transaction-${id}`);
  const detail = document.createElement("section");
  detail.dataset.transactionSurface = id;
  detail.dataset.transitionReady = "false";
  document.body.append(detail);
  expect(capture.after()).toBe(false);
  detail.dataset.transitionReady = "true";
  expect(capture.after()).toBe(true);
  expect(review.style.viewTransitionName).toBe("");
  expect(detail.style.viewTransitionName).toBe(`transaction-${id}`);
  capture.cleanup();
  expect(detail.style.viewTransitionName).toBe("");
});

test.each(["finish", "failure", "reduced", "scope", "replacement", "throw"])(
  "names clean up on %s",
  async (reason) => {
    const env = native();
    const { card, review } = surfaces();
    if (reason === "throw")
      env.start.mockImplementationOnce(() => {
        throw new Error("unsupported");
      });
    const update = vi.fn(() => document.body.append(review));
    withViewTransition(update, receiptCapture({ id, destination: "review" }));
    if (reason === "throw") expect(update).toHaveBeenCalledOnce();
    else {
      await env.calls[0].update();
      if (reason === "finish") env.calls[0].finished.resolve();
      if (reason === "failure") env.calls[0].ready.reject(new Error("duplicate"));
      if (reason === "reduced") env.reduce();
      if (reason === "scope") cancelReceiptMotion();
      if (reason === "replacement") {
        const next = receiptCapture();
        next.before();
        next.cleanup();
      }
      await flush();
    }
    expect(card.style.viewTransitionName).toBe("");
    expect(review.style.viewTransitionName).toBe("");
  },
);

test("reduced motion commits immediately with zero native calls or temporary names", () => {
  const env = native(true);
  const { card, review } = surfaces();
  withViewTransition(
    () => document.body.append(review),
    receiptCapture({ id, destination: "review" }),
  );
  expect(review.isConnected).toBe(true);
  expect(env.start).not.toHaveBeenCalled();
  expect(card.style.viewTransitionName).toBe("");
  expect(review.style.viewTransitionName).toBe("");
});

test("upload retains old cards until capture, grows from the selected control and reflows unique rows", async () => {
  const env = native();
  const old = { ...list.items[0], id: "older" };
  const origin = document.createElement("button");
  document.body.append(origin);
  const row = (bundle: typeof old) => <div data-receipt-id={bundle.id}>{bundle.id}</div>;
  const root = render(
    <ReceiptList rows={[old]} upload={null}>
      {row}
    </ReceiptList>,
  );
  root.rerender(
    <ReceiptList rows={null} upload={null}>
      {row}
    </ReceiptList>,
  );
  root.rerender(
    <ReceiptList rows={[list.items[0], old]} upload={{ id, origin }}>
      {row}
    </ReceiptList>,
  );
  expect(env.start).toHaveBeenCalledOnce();
  expect(receiptCard(id)).toBeUndefined();
  expect(origin.style.viewTransitionName).toBe(`receipt-${id}`);
  expect(receiptCard(old.id)?.style.viewTransitionName).toBe("receipt-older");
  await act(async () => {
    await env.calls[0].update();
  });
  expect(receiptCard(id)?.style.viewTransitionName).toBe(`receipt-${id}`);
  expect(origin.style.viewTransitionName).toBe("");
  await act(async () => {
    env.calls[0].finished.resolve();
    await flush();
  });
  expect(receiptCard(id)?.style.viewTransitionName).toBe("");
  root.rerender(
    <ReceiptList rows={[old]} upload={null}>
      {row}
    </ReceiptList>,
  );
  await act(async () => {
    await env.calls[1].update();
  });
  expect(receiptCard(id)).toBeUndefined();
  expect(receiptCard(old.id)?.style.viewTransitionName).toBe("receipt-older");
});

test("duplicate DOM cards never receive duplicate names and unmount cancels a pending insert", () => {
  const env = native();
  const row = (bundle: (typeof list.items)[0]) => (
    <>
      <div data-receipt-id={bundle.id} />
      <div data-receipt-id={bundle.id} />
    </>
  );
  const root = render(
    <ReceiptList rows={list.items} upload={null}>
      {row}
    </ReceiptList>,
  );
  const capture = receiptCapture({ list: document.body });
  capture.before();
  expect(document.querySelectorAll('[style*="view-transition-name"]')).toHaveLength(1);
  capture.cleanup();
  root.rerender(
    <ReceiptList rows={[...list.items, { ...list.items[0], id: "next" }]} upload={null}>
      {row}
    </ReceiptList>,
  );
  root.unmount();
  expect(env.calls[0].skipTransition).toHaveBeenCalled();
});
