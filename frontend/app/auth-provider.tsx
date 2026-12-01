"use client";

import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { ApiFailure, type ApiRequest } from "../lib/api";
import type { OAuthCallback } from "../lib/auth/oauth";
import { createSessionCoordinator, INITIAL_AUTH_STATE, type AuthState } from "../lib/auth/session";

type Coordinator = ReturnType<typeof createSessionCoordinator>;
type Observer = (state: AuthState) => void;
type AuthContextValue = Pick<
  Coordinator,
  | "getSnapshot"
  | "signIn"
  | "startOAuth"
  | "completeOAuth"
  | "retry"
  | "signOut"
  | "request"
  | "readSecurity"
  | "enrollFactor"
  | "discardFactor"
  | "verifyFactor"
  | "removeFactor"
  | "reauthenticate"
> & { state: AuthState; observeState: (listener: Observer) => () => void };
const serverSnapshot = () => INITIAL_AUTH_STATE;
const cleanupFailure: AuthState = Object.freeze({
  tag: "auth_error",
  reason: "contract",
  pending: false,
});
const AuthContext = createContext<AuthContextValue>({
  state: INITIAL_AUTH_STATE,
  getSnapshot: serverSnapshot,
  observeState: (listener) => {
    listener(INITIAL_AUTH_STATE);
    return () => {};
  },
  signIn: async () => {},
  startOAuth: async () => {},
  completeOAuth: async () => {},
  retry: () => {},
  signOut: async () => {},
  readSecurity: async () => {
    throw new ApiFailure("unauthenticated");
  },
  discardFactor: async () => {
    throw new ApiFailure("unauthenticated");
  },
  enrollFactor: async () => {
    throw new ApiFailure("unauthenticated");
  },
  verifyFactor: async () => {
    throw new ApiFailure("unauthenticated");
  },
  removeFactor: async () => {
    throw new ApiFailure("unauthenticated");
  },
  reauthenticate: async () => {
    throw new ApiFailure("unauthenticated");
  },
  request: async () => {
    throw new ApiFailure("unauthenticated");
  },
});

export function AuthProvider({ children }: { children: ReactNode }) {
  const coordinator = useRef<Coordinator | null>(null);
  const observers = useRef(new Set<Observer>());
  const notifyReact = useRef<(() => void) | null>(null);
  const failed = useRef(false);
  const getSnapshot = useCallback(
    () =>
      failed.current ? cleanupFailure : (coordinator.current?.getSnapshot() ?? INITIAL_AUTH_STATE),
    [],
  );
  const observe = useCallback((next: AuthState) => {
    for (const observer of Array.from(observers.current)) {
      try {
        observer(failed.current ? cleanupFailure : next);
      } catch {
        failed.current = true;
      }
    }
    if (failed.current) {
      for (const observer of Array.from(observers.current)) {
        try {
          observer(cleanupFailure);
        } catch {
          /* The whole private subtree stays closed. */
        }
      }
    }
  }, []);
  const observeState = useCallback(
    (listener: Observer) => {
      observers.current.add(listener);
      try {
        listener(getSnapshot());
      } catch {
        failed.current = true;
        observe(cleanupFailure);
        notifyReact.current?.();
      }
      return () => {
        observers.current.delete(listener);
      };
    },
    [getSnapshot, observe],
  );
  const subscribe = useCallback(
    (listener: () => void) => {
      // Subscribe after browser commit: no SDK/storage during SSR or a discarded render.
      const current = createSessionCoordinator();
      coordinator.current = current;
      notifyReact.current = listener;
      const publish = () => {
        observe(current.getSnapshot());
        listener();
      };
      const unsubscribe = current.subscribe(publish);
      publish();
      current.start();
      return () => {
        observe({ tag: "unauthenticated", pending: false });
        unsubscribe();
        current.dispose();
        if (coordinator.current === current) {
          coordinator.current = null;
          notifyReact.current = null;
        }
      };
    },
    [observe],
  );
  const state = useSyncExternalStore(subscribe, getSnapshot, serverSnapshot);
  const actions = useMemo(
    () => ({
      getSnapshot,
      observeState,
      signIn: async (email: string, password: string) => {
        if (!failed.current) await coordinator.current?.signIn(email, password);
      },
      startOAuth: async () => {
        if (!failed.current) await coordinator.current?.startOAuth();
      },
      completeOAuth: async (callback: OAuthCallback) => {
        if (!failed.current) await coordinator.current?.completeOAuth(callback);
      },
      retry: () => {
        if (!failed.current) coordinator.current?.retry();
      },
      signOut: async () => {
        await coordinator.current?.signOut();
      },
      readSecurity: async () => {
        if (failed.current || !coordinator.current) throw new ApiFailure("unauthenticated");
        return coordinator.current.readSecurity();
      },
      discardFactor: async (factorId: string) => {
        if (failed.current || !coordinator.current) throw new ApiFailure("unauthenticated");
        return coordinator.current.discardFactor(factorId);
      },
      enrollFactor: async () => {
        if (failed.current || !coordinator.current) throw new ApiFailure("unauthenticated");
        return coordinator.current.enrollFactor();
      },
      verifyFactor: async (factorId: string, code: string) => {
        if (failed.current || !coordinator.current) throw new ApiFailure("unauthenticated");
        return coordinator.current.verifyFactor(factorId, code);
      },
      removeFactor: async (factorId: string, code: string) => {
        if (failed.current || !coordinator.current) throw new ApiFailure("unauthenticated");
        return coordinator.current.removeFactor(factorId, code);
      },
      reauthenticate: async (password: string, factorId?: string, code?: string) => {
        if (failed.current || !coordinator.current) throw new ApiFailure("unauthenticated");
        return coordinator.current.reauthenticate(password, factorId, code);
      },
      request: async <T,>(options: ApiRequest<T>): Promise<T> => {
        if (failed.current || !coordinator.current) throw new ApiFailure("unauthenticated");
        const result = await coordinator.current.request(options);
        if (failed.current) throw new ApiFailure("unauthenticated");
        return result;
      },
    }),
    [getSnapshot, observeState],
  );
  return (
    <AuthContext.Provider value={{ state, ...actions }}>
      {state === cleanupFailure ? (
        <main>
          <p role="alert">
            Session cleanup could not be completed. Reload this page before continuing.
          </p>
          <button
            type="button"
            onClick={() => {
              void actions.signOut();
            }}
          >
            Sign out
          </button>
        </main>
      ) : (
        children
      )}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
