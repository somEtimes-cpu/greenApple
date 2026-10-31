import type { TransitionCapture } from "../../lib/navigation-transition";

let cancelActive: (() => void) | undefined;
export const cancelReceiptMotion = () => cancelActive?.();
export const receiptMorphing = () => !!cancelActive;

export function receiptCard(id: string) {
  return Array.from(document.querySelectorAll<HTMLElement>("[data-receipt-id]")).find(
    (card) => card.dataset.receiptId === id,
  );
}
export const reviewSurface = () => document.querySelector<HTMLElement>(".receipt-review");

export function receiptOrigin(trigger: HTMLElement | null) {
  return trigger?.closest<HTMLElement>("[data-receipt-id], .describe-entry") ?? trigger;
}

// Names exist only during capture; the card and its modal never own one together.
export function receiptCapture({
  id,
  origin,
  destination,
  target: returnTarget,
  list,
}: {
  id?: string;
  origin?: HTMLElement | null;
  target?: HTMLElement | null;
  destination?: "review" | "card" | "composer" | "remove";
  list?: HTMLElement | null;
} = {}): TransitionCapture {
  const named = new Map<HTMLElement, string>();
  const usedNames = new Set<string>();
  const sharedName =
    destination === "remove"
      ? `receipt-review-${id ?? "draft"}`
      : id
        ? `receipt-${id}`
        : "receipt-draft";
  let prepared = false;
  let closed = false;
  let transition: ViewTransition | undefined;
  let preference: MediaQueryList | undefined;
  function clear() {
    for (const [element, previous] of named) {
      if (previous) element.style.viewTransitionName = previous;
      else element.style.removeProperty("view-transition-name");
    }
    named.clear();
    usedNames.clear();
  }
  function name(element: HTMLElement | null | undefined, value: string) {
    if (!element || named.has(element) || usedNames.has(value)) return;
    usedNames.add(value);
    named.set(element, element.style.viewTransitionName);
    element.style.viewTransitionName = value;
  }
  function rows() {
    for (const card of list?.querySelectorAll<HTMLElement>("[data-receipt-id]") ?? []) {
      if (destination === "remove" || id !== card.dataset.receiptId)
        name(card, `receipt-${card.dataset.receiptId}`);
    }
  }
  function cancel() {
    transition?.skipTransition();
    clear();
    preference?.removeEventListener?.("change", changed);
    closed = true;
    if (cancelActive === cancel) cancelActive = undefined;
  }
  function changed() {
    if (preference?.matches) cancel();
  }
  return {
    before() {
      if (closed) return;
      cancelActive?.();
      cancelActive = cancel;
      prepared = true;
      preference = window.matchMedia?.("(prefers-reduced-motion: reduce)");
      preference?.addEventListener?.("change", changed);
      if (destination)
        name(receiptOrigin(origin ?? null) ?? (id ? receiptCard(id) : null), sharedName);
      if (destination === "remove" && id) name(receiptCard(id), `receipt-${id}`);
      rows();
    },
    after() {
      if (closed || !prepared) return true;
      clear();
      const target =
        destination === "review"
          ? reviewSurface()
          : destination === "card" && id
            ? receiptCard(id)
            : destination === "composer"
              ? returnTarget
              : null;
      if (
        destination === "review" &&
        (!target?.hasAttribute("open") || !target.querySelector('[data-transition-ready="true"]'))
      )
        return false;
      name(target, sharedName);
      rows();
      return true;
    },
    started(value) {
      transition = value;
    },
    cleanup: cancel,
  };
}
