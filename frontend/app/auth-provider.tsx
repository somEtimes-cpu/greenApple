"use client";

import { createContext, useCallback, useContext, useMemo, useRef, useSyncExternalStore, type ReactNode } from "react";
import { ApiFailure, type ApiRequest } from "../lib/api";
import { createSessionCoordinator, INITIAL_AUTH_STATE, type AuthState } from "../lib/auth/session";

type Coordinator = ReturnType<typeof createSessionCoordinator>;
type AuthContextValue = Pick<Coordinator, "getSnapshot" | "signIn" | "retry" | "signOut" | "request"> & { state: AuthState };
const serverSnapshot = () => INITIAL_AUTH_STATE;
const AuthContext = createContext<AuthContextValue>({
  state: INITIAL_AUTH_STATE, getSnapshot: serverSnapshot,
  signIn: async () => {}, retry: () => {}, signOut: async () => {},
  request: async () => { throw new ApiFailure("unauthenticated"); },
});

export function AuthProvider({ children }: { children: ReactNode }) {
  const coordinator = useRef<Coordinator | null>(null);
  const subscribe = useCallback((listener: () => void) => {
    // Subscribe after browser commit: no SDK/storage during SSR or a discarded
    // render. Strict Mode cleanup owns exactly this lifetime.
    const current = createSessionCoordinator();
    coordinator.current = current;
    const unsubscribe = current.subscribe(listener);
    current.start();
    return () => {
      unsubscribe(); current.dispose();
      if (coordinator.current === current) coordinator.current = null;
    };
  }, []);
  const getSnapshot = useCallback(() => coordinator.current?.getSnapshot() ?? INITIAL_AUTH_STATE, []);
  const state = useSyncExternalStore(subscribe, getSnapshot, serverSnapshot);
  const actions = useMemo(() => ({
    getSnapshot,
    signIn: async (email: string, password: string) => { await coordinator.current?.signIn(email, password); },
    retry: () => { coordinator.current?.retry(); },
    signOut: async () => { await coordinator.current?.signOut(); },
    request: async <T,>(options: ApiRequest<T>): Promise<T> => {
      if (!coordinator.current) throw new ApiFailure("unauthenticated");
      return await coordinator.current.request(options);
    },
  }), [getSnapshot]);
  return <AuthContext.Provider value={{ state, ...actions }}>{children}</AuthContext.Provider>;
}

export function useAuth() { return useContext(AuthContext); }
