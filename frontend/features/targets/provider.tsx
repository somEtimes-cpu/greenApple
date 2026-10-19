"use client";

import {
  createContext,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { usePathname } from "next/navigation";
import { useAuth } from "../../app/auth-provider";
import { useWorkspaceScope } from "../transactions/workspace";
import { closedTargetState, createMonthlyTargetController, type TargetState } from "./controller";

type Controller = ReturnType<typeof createMonthlyTargetController>;
type TargetContextValue = Omit<Controller, "connect" | "subscribe"> & { state: TargetState };
const TargetContext = createContext<TargetContextValue | null>(null);
const serverSnapshot = () => closedTargetState;

export function MonthlyTargetProvider({ children }: { children: ReactNode }) {
  const auth = useAuth();
  const scope = useWorkspaceScope();
  const pathname = usePathname();
  const [controller] = useState(() => createMonthlyTargetController(auth, scope));
  const state = useSyncExternalStore(controller.subscribe, controller.getSnapshot, serverSnapshot);
  useLayoutEffect(() => controller.connect(), [controller]);
  useLayoutEffect(() => {
    controller.setNavigation(pathname);
  }, [controller, pathname]);
  const warnOnClose =
    state.dirty || state.mutation.tag === "submitting" || state.mutation.tag === "uncertain";
  useEffect(() => {
    if (!warnOnClose) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [warnOnClose]);
  const actions = useMemo(
    () => ({
      getSnapshot: controller.getSnapshot,
      setNavigation: controller.setNavigation,
      updateSelectionDraft: controller.updateSelectionDraft,
      applySelection: controller.applySelection,
      updateDraft: controller.updateDraft,
      save: controller.save,
      clear: controller.clear,
      checkSaved: controller.checkSaved,
      resumeReviewedDraft: controller.resumeReviewedDraft,
      discardDraft: controller.discardDraft,
      refresh: controller.refresh,
    }),
    [controller],
  );
  return <TargetContext.Provider value={{ state, ...actions }}>{children}</TargetContext.Provider>;
}
export function useMonthlyTarget(): TargetContextValue {
  const target = useContext(TargetContext);
  if (!target) throw new Error("target_unavailable");
  return target;
}
