"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useRef, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { prefersReducedMotion } from "./motion";

export type TransitionCapture = {
  before(): void;
  after(): boolean;
  cleanup(): void;
  started?(transition: ViewTransition): void;
};
type Navigate = (href: string, direction?: "forward" | "back", capture?: TransitionCapture) => void;
type PendingNavigation = { pathname: string; capture: () => void; cancel: () => void };
const NavigationContext = createContext<Navigate | null>(null);

function canTransition() {
  return typeof document.startViewTransition === "function" && !prefersReducedMotion();
}

function transitionCommit(capture?: TransitionCapture, onRelease?: () => void) {
  let resolve!: () => void;
  const committed = new Promise<void>((done) => {
    resolve = done;
  });
  let observer: MutationObserver | undefined;
  let released = false;
  const release = () => {
    if (released) return;
    released = true;
    clearTimeout(watchdog);
    observer?.disconnect();
    resolve();
    onRelease?.();
  };
  // This watchdog releases a stalled snapshot; it never schedules movement.
  const watchdog = setTimeout(release, 1500);
  return {
    committed,
    release,
    capture() {
      if (released) return;
      if (!capture || capture.after()) release();
      else if (!observer) {
        observer = new MutationObserver(() => {
          if (capture.after()) release();
        });
        observer.observe(document.body, {
          childList: true,
          subtree: true,
          attributes: true,
          attributeFilter: ["data-transition-ready"],
        });
      }
    },
  };
}

export function withViewTransition(update: () => void, capture?: TransitionCapture) {
  if (!canTransition()) {
    flushSync(update);
    capture?.after();
    capture?.cleanup();
    return;
  }
  const commit = transitionCommit(capture);
  const cleanup = () => {
    commit.release();
    capture?.cleanup();
  };
  let updated = false;
  try {
    capture?.before();
    const transition = document.startViewTransition(() => {
      updated = true;
      flushSync(update);
      commit.capture();
      return commit.committed;
    });
    capture?.started?.(transition);
    void transition.ready.catch(cleanup);
    void transition.finished.then(cleanup, cleanup);
    return transition;
  } catch {
    cleanup();
    if (!updated) flushSync(update);
  }
}

export function NavigationTransitionProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const pending = useRef<PendingNavigation | null>(null);

  // Frames are suspended during snapshot capture; destination data can settle without a frame.
  useEffect(() => {
    const navigation = pending.current;
    if (navigation?.pathname === pathname) navigation.capture();
  }, [pathname]);
  useEffect(() => () => pending.current?.cancel(), []);

  const navigate = useCallback<Navigate>(
    (href, direction, capture) => {
      pending.current?.cancel();
      const destination = new URL(href, window.location.href).pathname;
      const animated = canTransition();
      if ((!animated && !capture) || destination === pathname) {
        capture?.cleanup();
        router.push(href);
        return;
      }
      let transition: ViewTransition | undefined;
      let pushed = false;
      const commit = transitionCommit(capture, () => {
        if (!animated) navigation.cancel();
      });
      const navigation: PendingNavigation = {
        pathname: destination,
        capture: commit.capture,
        cancel: () => {
          commit.release();
          transition?.skipTransition();
          capture?.cleanup();
          if (pending.current === navigation) {
            pending.current = null;
            delete document.documentElement.dataset.nav;
            delete document.documentElement.dataset.navigationTransition;
          }
        },
      };
      pending.current = navigation;
      if (!animated) {
        router.push(href);
        return;
      }
      document.documentElement.dataset.navigationTransition = "true";
      if (direction) document.documentElement.dataset.nav = direction;
      try {
        capture?.before();
        transition = document.startViewTransition(() => {
          if (pending.current === navigation) {
            pushed = true;
            router.push(href);
          }
          return commit.committed;
        });
        capture?.started?.(transition);
        void transition.ready.catch(() => {
          commit.release();
          capture?.cleanup();
        });
        void transition.finished.then(navigation.cancel, navigation.cancel);
      } catch {
        navigation.cancel();
        if (!pushed) router.push(href);
      }
    },
    [pathname, router],
  );
  return <NavigationContext value={navigate}>{children}</NavigationContext>;
}

export function useNavigationTransition() {
  return useContext(NavigationContext);
}
