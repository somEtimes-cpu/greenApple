"use client";

import {
  createContext,
  useContext,
  useEffect,
  useLayoutEffect,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { useAuth } from "../../app/auth-provider";
import { createWorkspace } from "./workspace-controller";
import { serverState, type WorkspaceScopeSource } from "./workspace-state";
export type {
  WorkspaceScopeOwner,
  WorkspaceScope,
  WorkspaceScopeSource,
  WorkspaceState,
} from "./workspace-state";

const WorkspaceContext = createContext<ReturnType<typeof createWorkspace> | null>(null);
const subscribeSupport = () => () => {};
const exactSupport = () => typeof BigInt === "function";
const serverSupport = () => true;
export function TransactionWorkspaceProvider({ children }: { children: ReactNode }) {
  const auth = useAuth();
  const [store] = useState(() => createWorkspace(auth));
  const supported = useSyncExternalStore(subscribeSupport, exactSupport, serverSupport);
  useLayoutEffect(() => store.connect(), [store]);
  return (
    <WorkspaceContext.Provider value={store}>
      {supported ? (
        children
      ) : (
        <main>
          <p role="alert">
            This browser does not support exact money entry. Use a browser with BigInt support.
          </p>
          <button
            type="button"
            onClick={() => {
              void store.actions.signOut();
            }}
          >
            Sign out
          </button>
        </main>
      )}
    </WorkspaceContext.Provider>
  );
}
export function useTransactionWorkspace() {
  const store = useContext(WorkspaceContext);
  if (!store) throw new Error("workspace_unavailable");
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot, () => serverState);
  return { state, getSnapshot: store.getSnapshot, subscribe: store.subscribe, ...store.actions };
}
export function useWorkspaceScope(): WorkspaceScopeSource {
  const store = useContext(WorkspaceContext);
  if (!store) throw new Error("workspace_unavailable");
  return store.scope;
}
export function useReadCooldown(retryAt = 0) {
  const [clock, setClock] = useState(() => Date.now());
  useEffect(() => {
    const timer = setTimeout(() => setClock(Date.now()), Math.max(0, retryAt - Date.now()));
    return () => clearTimeout(timer);
  }, [retryAt]);
  return clock < retryAt;
}
