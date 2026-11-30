"use client";

import { useSyncExternalStore } from "react";

// The desktop layout (sidebar navigation) starts at the same width as in shell.css.
const wide = "(min-width: 1024px)";

function subscribe(change: () => void) {
  const query = window.matchMedia?.(wide);
  query?.addEventListener?.("change", change);
  return () => query?.removeEventListener?.("change", change);
}

/**
 * True at desktop widths. Phone layouts render first, before the browser can answer;
 * an environment without media queries (jsdom) gets the desktop layout.
 */
export function useWideLayout() {
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia?.(wide).matches ?? true,
    () => false,
  );
}
