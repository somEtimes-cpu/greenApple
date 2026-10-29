"use client";

import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  type ReactNode,
} from "react";
import { flushSync } from "react-dom";
import { prefersReducedMotion } from "./motion";

type Navigate = (href: string, direction?: "forward" | "back") => void;
type PendingNavigation = { pathname: string; release: () => void; cancel: () => void };
const NavigationContext = createContext<Navigate | null>(null);

function canTransition() {
  return typeof document.startViewTransition === "function" && !prefersReducedMotion();
}

export function withViewTransition(update: () => void) {
  if (!canTransition()) {
    flushSync(update);
    return;
  }
  const transition = document.startViewTransition(() => flushSync(update));
  void transition.ready.catch(() => {});
  return transition;
}

export function NavigationTransitionProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const pending = useRef<PendingNavigation | null>(null);

  // Release as soon as the destination commits: browsers suspend animation frames while a
  // view transition captures, so waiting for a frame here would stall until the watchdog.
  useLayoutEffect(() => {
    const navigation = pending.current;
    if (navigation?.pathname === pathname) navigation.release();
  }, [pathname]);

  useEffect(() => () => pending.current?.cancel(), []);

  const navigate = useCallback<Navigate>(
    (href, direction) => {
      pending.current?.cancel();
      const destination = new URL(href, window.location.href).pathname;
      if (!canTransition() || destination === pathname) {
        router.push(href);
        return;
      }

      let resolve!: () => void;
      const committed = new Promise<void>((done) => {
        resolve = done;
      });
      const release = () => {
        clearTimeout(watchdog);
        resolve();
      };
      // This watchdog releases a stalled route snapshot; it never schedules movement.
      const watchdog = setTimeout(release, 1500);
      let transition: ViewTransition | undefined;
      let pushed = false;
      const navigation: PendingNavigation = {
        pathname: destination,
        release,
        cancel: () => {
          release();
          transition?.skipTransition();
          if (pending.current === navigation) {
            pending.current = null;
            delete document.documentElement.dataset.nav;
          }
        },
      };
      pending.current = navigation;
      if (direction) document.documentElement.dataset.nav = direction;
      try {
        transition = document.startViewTransition(() => {
          if (pending.current === navigation) {
            pushed = true;
            router.push(href);
          }
          return committed;
        });
        void transition.ready.catch(() => {});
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
