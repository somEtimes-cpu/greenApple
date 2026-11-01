"use client";

import {
  createContext,
  useCallback,
  useContext,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { useAuth } from "../../app/auth-provider";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import { useWorkspaceScope, type WorkspaceScope } from "../transactions/workspace";
import { closedScope } from "../transactions/workspace-state";
import type { ResourceRequest } from "../transactions/api";
import { claimError, definiteRejection } from "./api";

type Ready = Extract<WorkspaceScope, { tag: "ready" }>;
const Context = createContext<{
  request: ResourceRequest;
  ledger: Ready["ledger"];
  readOnly: boolean;
  write: ReturnType<typeof useWrite>;
} | null>(null);
export function ClaimScope({ children }: { children: ReactNode }) {
  const source = useWorkspaceScope();
  const owner = useSyncExternalStore(source.subscribe, source.getSnapshot, () => closedScope);
  return owner.tag === "ready" ? (
    <Session key={`${owner.epoch}/${owner.userId}/${owner.ledgerId}`} owner={owner}>
      {children}
    </Session>
  ) : (
    <p role="status">Select an available ledger to see claims.</p>
  );
}
function Session({ owner, children }: { owner: Ready; children: ReactNode }) {
  const { request: authenticatedRequest } = useAuth();
  const source = useWorkspaceScope();
  const controller = useRef<AbortController | null>(null);
  const current = useCallback(() => {
    const now = source.getSnapshot();
    return (
      now.tag === "ready" &&
      now.epoch === owner.epoch &&
      now.userId === owner.userId &&
      now.ledgerId === owner.ledgerId
    );
  }, [source, owner.epoch, owner.userId, owner.ledgerId]);
  useLayoutEffect(() => {
    const abort = new AbortController();
    controller.current = abort;
    const stop = source.subscribe(() => {
      if (!current()) abort.abort();
    });
    return () => {
      abort.abort();
      stop();
    };
  }, [source, current]);
  const request = useCallback(
    async <T,>(options: ApiRequest<T>): Promise<T> => {
      const scopeSignal = controller.current?.signal;
      if (!scopeSignal || scopeSignal.aborted || !current()) throw new ApiFailure("cancelled");
      const signal = options.signal ? AbortSignal.any([scopeSignal, options.signal]) : scopeSignal;
      try {
        const result = await authenticatedRequest({ ...options, signal });
        if (signal.aborted || !current()) throw new ApiFailure("cancelled");
        return result;
      } catch (error) {
        if (signal.aborted || !current()) throw new ApiFailure("cancelled");
        if (error instanceof ApiFailure) {
          if (error.kind === "unauthenticated" || error.status === 401)
            source.reject(owner, "authentication");
          else if (error.status === 403) source.reject(owner, "permission");
          else if (
            error.status === 404 &&
            /\/(?:reimbursements|transactions)(?:\?|$)/.test(options.path)
          )
            source.reject(owner, "missing");
        }
        throw error;
      }
    },
    [authenticatedRequest, current, source, owner],
  );
  const write = useWrite(owner.ledger.role === "viewer");
  return (
    <Context
      value={{ request, ledger: owner.ledger, readOnly: owner.ledger.role === "viewer", write }}
    >
      {children}
    </Context>
  );
}
function useSession() {
  const context = useContext(Context);
  if (!context) throw new Error("claims_unavailable");
  return context;
}
export function useClaims() {
  const context = useSession();
  const baseRequest = context.request;
  const controller = useRef<AbortController | null>(null);
  useLayoutEffect(() => {
    const abort = new AbortController();
    controller.current = abort;
    return () => abort.abort();
  }, []);
  const request = useCallback(
    async <T,>(options: ApiRequest<T>): Promise<T> => {
      const signal = controller.current?.signal;
      if (!signal || signal.aborted) throw new ApiFailure("cancelled");
      return baseRequest({
        ...options,
        signal: options.signal ? AbortSignal.any([signal, options.signal]) : signal,
      });
    },
    [baseRequest],
  );
  return { ...context, request };
}
export function useClaimWrite(target = "create") {
  const { write } = useSession();
  const reviewTarget = write.reviewed;
  const reviewed = useCallback(() => reviewTarget(target), [reviewTarget, target]);
  const mounted = useRef(false);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  return {
    ...write,
    run: <T,>(operation: () => Promise<T>, accept: (value: T) => void) =>
      write.run(target, operation, (value) => {
        if (mounted.current) accept(value);
      }),
    reviewed,
  };
}
function useWrite(readOnly: boolean) {
  const lock = useRef(false);
  const uncertainRef = useRef<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [uncertainTarget, setUncertainTarget] = useState<string | null>(null);
  async function run<T>(target: string, operation: () => Promise<T>, accept: (value: T) => void) {
    if (lock.current || readOnly || uncertainRef.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      accept(await operation());
    } catch (failure) {
      setError(claimError(failure));
      // A cancelled dispatched write may already have committed, just like a timeout.
      if (!definiteRejection(failure)) {
        uncertainRef.current = target;
        setUncertainTarget(target);
      }
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  return {
    run,
    busy,
    error,
    uncertain: uncertainTarget !== null,
    uncertainTarget,
    disabled: busy || uncertainTarget !== null || readOnly,
    reviewed: useCallback((target: string) => {
      if (!uncertainRef.current || target === uncertainRef.current) {
        uncertainRef.current = null;
        setUncertainTarget(null);
        setError("");
      }
    }, []),
  };
}
