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
import { usePathname } from "next/navigation";
import { useAuth } from "../../app/auth-provider";
import { useWorkspaceScope } from "../transactions/workspace";
import { closedEvidence, createEvidenceController, type EvidenceState } from "./controller";

type Controller = ReturnType<typeof createEvidenceController>;
const Context = createContext<(Controller & { state: EvidenceState }) | null>(null);
export function EvidenceProvider({
  children,
  transactionId,
}: {
  children: ReactNode;
  transactionId?: string;
}) {
  const auth = useAuth();
  const scope = useWorkspaceScope();
  const pathname = usePathname();
  const [controller] = useState(() => createEvidenceController(auth, scope, transactionId));
  const state = useSyncExternalStore(
    controller.subscribe,
    controller.getSnapshot,
    () => closedEvidence,
  );
  useLayoutEffect(() => controller.connect(), [controller]);
  useLayoutEffect(() => {
    controller.setNavigation(transactionId ? "/evidence" : pathname);
  }, [controller, pathname, transactionId]);
  const pendingBundleId =
    state.bundle.tag === "ready" &&
    state.bundle.data.status !== "failed" &&
    !state.processing.stalled &&
    (["queued", "preprocessing", "extracting", "interpreting"].includes(state.bundle.data.status) ||
      state.bundle.data.files.some((file) => file.state === "not_processed"))
      ? state.bundle.data.id
      : null;
  useEffect(() => {
    if (!pendingBundleId) return;
    const interval = setInterval(() => {
      void controller.pollBundle(pendingBundleId);
    }, 2000);
    const deadline = setTimeout(() => {
      clearInterval(interval);
      controller.processingStalled(pendingBundleId);
    }, 120_000);
    return () => {
      clearInterval(interval);
      clearTimeout(deadline);
      controller.stopPolling();
    };
  }, [controller, pendingBundleId, state.processing.version]);
  return <Context.Provider value={{ ...controller, state }}>{children}</Context.Provider>;
}
export function useEvidence() {
  const context = useContext(Context);
  if (!context) throw new Error("evidence_unavailable");
  return context;
}
