import type { TransitionCapture } from "../../lib/navigation-transition";

let morphing = false;
export const historyMorphing = () => morphing;
let cancelActive: (() => void) | undefined;
export function cancelHistoryMotion() {
  cancelActive?.();
}

export function transactionRow(id: string) {
  return Array.from(document.querySelectorAll<HTMLElement>(".history-row")).find(
    (row) => row.dataset.transactionId === id,
  );
}

export function transactionSurface(id: string) {
  const content = Array.from(
    document.querySelectorAll<HTMLElement>("[data-transaction-surface]"),
  ).find((surface) => surface.dataset.transactionSurface === id);
  return content?.closest<HTMLElement>(".transaction-sheet") ?? content;
}

export function focusHistoryRow(id: string) {
  (transactionRow(id) ?? document.getElementById("history-heading"))?.focus();
}

// One owner per name in each snapshot, even while the underlying row remains mounted.
export function historyCapture({
  id,
  destination,
  targetId = id,
  list,
  returnFocus = false,
  origin,
}: {
  id?: string;
  targetId?: string;
  destination?: "row" | "surface";
  list?: HTMLElement | null;
  returnFocus?: boolean;
  origin?: HTMLElement | null;
} = {}): TransitionCapture {
  const named = new Map<HTMLElement, string>();
  let closed = false;
  let prepared = false;
  let transition: ViewTransition | undefined;
  let preference: MediaQueryList | undefined;
  let returningHistory: HTMLElement | null | undefined;
  function cancel() {
    transition?.skipTransition();
    clear();
    preference?.removeEventListener?.("change", changed);
    closed = true;
    if (cancelActive === cancel) {
      cancelActive = undefined;
      morphing = false;
    }
  }
  function changed() {
    if (preference?.matches) cancel();
  }
  function clear() {
    returningHistory?.classList.remove("history-morph-return");
    returningHistory = undefined;
    for (const [element, previous] of named) {
      if (previous) element.style.viewTransitionName = previous;
      else element.style.removeProperty("view-transition-name");
    }
    named.clear();
  }
  function name(element: HTMLElement | undefined, value: string) {
    if (!element) return;
    named.set(element, element.style.viewTransitionName);
    element.style.viewTransitionName = value;
  }
  function rows() {
    const seen = new Set<string>();
    for (const row of list?.querySelectorAll<HTMLElement>(".history-row") ?? []) {
      const key = row.dataset.transactionId;
      if (key && !seen.has(key)) {
        name(row, `transaction-${key}`);
        seen.add(key);
      }
    }
  }
  return {
    before() {
      if (closed) return;
      cancelActive?.();
      cancelActive = cancel;
      morphing = !!id;
      prepared = true;
      preference = window.matchMedia?.("(prefers-reduced-motion: reduce)");
      preference?.addEventListener?.("change", changed);
      if (id) name(origin ?? transactionSurface(id) ?? transactionRow(id), `transaction-${id}`);
      else rows();
      if (id && destination === "row") {
        // The destination belongs only in the new snapshot, after the detail unmounts.
        returningHistory = transactionSurface(id)?.closest<HTMLElement>(".transaction-history");
        returningHistory?.classList.add("history-morph-return");
      }
    },
    after() {
      if (closed) return true;
      clear();
      if (id) {
        const target =
          destination === "row" ? transactionRow(targetId!) : transactionSurface(targetId!);
        const content = target?.matches(".transaction-sheet")
          ? target.querySelector<HTMLElement>("[data-transaction-surface]")
          : target;
        if (destination === "surface" && content?.dataset.transitionReady === "false") return false;
        if (!target && !document.querySelector('[data-history-ready="true"]')) return false;
        if (prepared) name(target, `transaction-${id}`);
        if (returnFocus) focusHistoryRow(id);
      } else rows();
      return true;
    },
    started(value) {
      transition = value;
    },
    cleanup: cancel,
  };
}
