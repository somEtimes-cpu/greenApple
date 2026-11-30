import { prefersReducedMotion } from "../../lib/motion";

// Called only with a controller-confirmed result, never inferred from a read or URL.
let saved: { ledgerId: string; id: string } | null = null;
const active = new Set<() => void>();
export function markSavedTransaction(ledgerId: string, id: string) {
  saved = { ledgerId, id };
}
export function purgeSavedTransaction() {
  saved = null;
  for (const cancel of active) cancel();
}
export function washSavedTransaction(ledgerId: string, id: string, element: HTMLElement) {
  if (saved?.ledgerId !== ledgerId || saved.id !== id) return;
  saved = null;
  if (prefersReducedMotion()) return;
  element.classList.add("transaction-saved-wash");
  // Commit the starting colour, then let the CSS colour transition settle it.
  void getComputedStyle(element).backgroundColor;
  element.classList.add("transaction-saved-settle");
  const preference = window.matchMedia?.("(prefers-reduced-motion: reduce)");
  function cleanup() {
    element.classList.remove("transaction-saved-wash", "transaction-saved-settle");
    element.removeEventListener("transitionend", ended);
    element.removeEventListener("transitioncancel", ended);
    preference?.removeEventListener?.("change", changed);
    active.delete(cleanup);
  }
  function ended(event: TransitionEvent) {
    if (event.target === element && event.propertyName === "background-color") cleanup();
  }
  function changed() {
    if (preference?.matches) cleanup();
  }
  // A colour change the browser never animated (one made while rendering was held back, say)
  // sends no transition events, so there is nothing to wait for.
  const animations = element.getAnimations?.();
  if (
    animations &&
    !animations.some(
      (animation) =>
        animation instanceof CSSTransition && animation.transitionProperty === "background-color",
    )
  ) {
    cleanup();
    return cleanup;
  }
  element.addEventListener("transitionend", ended);
  element.addEventListener("transitioncancel", ended);
  preference?.addEventListener?.("change", changed);
  active.add(cleanup);
  return cleanup;
}
