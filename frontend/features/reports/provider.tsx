"use client";

import {
  createContext,
  useContext,
  useLayoutEffect,
  useMemo,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { usePathname } from "next/navigation";
import { useAuth } from "../../app/auth-provider";
import { useWorkspaceScope } from "../transactions/workspace";
import { createMonthlyReportController, type ReportState } from "./controller";

import { createReportPresentation } from "./motion";

type Controller = ReturnType<typeof createMonthlyReportController>;
type ReportContextValue = Omit<Controller, "connect" | "subscribe"> & { state: ReportState };
const ReportContext = createContext<ReportContextValue | null>(null);
const serverState: ReportState = {
  tag: "closed",
  draftMonth: "",
  appliedMonth: null,
  monthError: null,
  retryAt: 0,
  resource: { tag: "idle" },
};
const serverSnapshot = () => serverState;

export function MonthlyReportProvider({ children }: { children: ReactNode }) {
  const auth = useAuth();
  const scope = useWorkspaceScope();
  const pathname = usePathname();
  const [controller] = useState(() => createMonthlyReportController(auth, scope));
  const presentation = useMemo(
    () => createReportPresentation(controller, scope),
    [controller, scope],
  );
  const state = useSyncExternalStore(
    presentation.subscribe,
    presentation.getSnapshot,
    serverSnapshot,
  );
  useLayoutEffect(() => controller.connect(), [controller]);
  useLayoutEffect(() => {
    controller.setNavigation(pathname);
  }, [controller, pathname]);
  const actions = useMemo(
    () => ({
      getSnapshot: controller.getSnapshot,
      updateDraftMonth: controller.updateDraftMonth,
      applyMonth: controller.applyMonth,
      refresh: controller.refresh,
      setNavigation: controller.setNavigation,
    }),
    [controller],
  );
  return <ReportContext.Provider value={{ state, ...actions }}>{children}</ReportContext.Provider>;
}
export function useMonthlyReport(): ReportContextValue {
  const report = useContext(ReportContext);
  if (!report) throw new Error("report_unavailable");
  return report;
}
