"use client";

import { createContext, useContext, useLayoutEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import { usePathname } from "next/navigation";
import { useAuth } from "../../app/auth-provider";
import { useWorkspaceScope } from "../transactions/workspace";
import { closedEvidence, createEvidenceController, type EvidenceState } from "./controller";

type Controller = ReturnType<typeof createEvidenceController>;
const Context = createContext<(Controller & { state: EvidenceState }) | null>(null);
export function EvidenceProvider({ children, transactionId }: { children: ReactNode; transactionId?: string }) {
  const auth = useAuth(); const scope = useWorkspaceScope(); const pathname = usePathname();
  const [controller] = useState(() => createEvidenceController(auth, scope, transactionId));
  const state = useSyncExternalStore(controller.subscribe, controller.getSnapshot, () => closedEvidence);
  useLayoutEffect(() => controller.connect(), [controller]);
  useLayoutEffect(() => { controller.setNavigation(transactionId ? "/evidence" : pathname); }, [controller, pathname, transactionId]);
  return <Context.Provider value={{ ...controller, state }}>{children}</Context.Provider>;
}
export function useEvidence() {
  const context = useContext(Context);
  if (!context) throw new Error("evidence_unavailable");
  return context;
}
