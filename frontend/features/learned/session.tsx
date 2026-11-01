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
import { useReadCooldown, useWorkspaceScope, type WorkspaceScope } from "../transactions/workspace";
import { closedScope } from "../transactions/workspace-state";
import type { ResourceRequest } from "../transactions/api";
import { learnedError } from "./api";

type Ready = Extract<WorkspaceScope, { tag: "ready" }>;
const Context = createContext<{
  request: ResourceRequest;
  ledger: Ready["ledger"];
  readOnly: boolean;
} | null>(null);
export function LearnedScope({ children }: { children: ReactNode }) {
  const source = useWorkspaceScope();
  const owner = useSyncExternalStore(source.subscribe, source.getSnapshot, () => closedScope);
  return owner.tag === "ready" ? (
    <Session key={`${owner.epoch}/${owner.userId}/${owner.ledgerId}`} owner={owner}>
      {children}
    </Session>
  ) : (
    <p role="status">Select an available ledger to see learned rules.</p>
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
            /\/(?:category-preferences|merchant-item-mappings|merchants)(?:\?|$)/.test(options.path)
          )
            source.reject(owner, "missing");
        }
        throw error;
      }
    },
    [authenticatedRequest, current, source, owner],
  );
  return (
    <Context value={{ request, ledger: owner.ledger, readOnly: owner.ledger.role === "viewer" }}>
      {children}
    </Context>
  );
}
export function useLearned() {
  const context = useContext(Context);
  if (!context) throw new Error("learned_unavailable");
  return context;
}
export function useLearnedWrite() {
  const { readOnly } = useLearned();
  const lock = useRef(false);
  const mounted = useRef(false);
  const uncertain = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [needsReview, setNeedsReview] = useState(false);
  const [retryAt, setRetryAt] = useState(0);
  const cooling = useReadCooldown(retryAt);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  async function run(operation: () => Promise<unknown>, accept: () => void) {
    if (readOnly || lock.current || uncertain.current || Date.now() < retryAt) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      await operation();
      if (mounted.current) accept();
    } catch (failure) {
      if (!mounted.current) return;
      setError(learnedError(failure));
      if (failure instanceof ApiFailure && failure.status === 429)
        setRetryAt(Date.now() + failure.retryAfter * 1000);
      else if (!(
        failure instanceof ApiFailure &&
        failure.kind === "http" &&
        [400, 403, 404, 409, 413, 415, 422].includes(failure.status ?? 0)
      )) {
        uncertain.current = true;
        setNeedsReview(true);
      }
    } finally {
      lock.current = false;
      if (mounted.current) setBusy(false);
    }
  }
  const reviewed = useCallback(() => {
    uncertain.current = false;
    setNeedsReview(false);
    setError("");
  }, []);
  return {
    run,
    busy,
    error,
    needsReview,
    disabled: readOnly || busy || needsReview || cooling,
    reviewed,
  };
}
