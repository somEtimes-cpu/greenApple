"use client";

import { useLayoutEffect, useState, useSyncExternalStore } from "react";
import { useAuth } from "../../app/auth-provider";
import { closedEvidence, createEvidenceController } from "../evidence/controller";
import { closedTargetState, createMonthlyTargetController } from "../targets/controller";
import { useWorkspaceScope } from "../transactions/workspace";

export function useTodayReceipts() {
  const auth = useAuth();
  const scope = useWorkspaceScope();
  const [controller] = useState(() => createEvidenceController(auth, scope));
  const state = useSyncExternalStore(
    controller.subscribe,
    controller.getSnapshot,
    () => closedEvidence,
  );
  useLayoutEffect(() => {
    // Activate the existing list reader without the evidence provider's preview polling.
    controller.setNavigation("/evidence");
    return controller.connect();
  }, [controller]);
  return { resource: state.list, retry: controller.refresh };
}

export function useTodayTarget() {
  const auth = useAuth();
  const scope = useWorkspaceScope();
  // The overview must not change or display a retained Targets editor selection/draft.
  const [controller] = useState(() => createMonthlyTargetController(auth, scope));
  const state = useSyncExternalStore(
    controller.subscribe,
    controller.getSnapshot,
    () => closedTargetState,
  );
  useLayoutEffect(() => {
    controller.setNavigation("/targets");
    return controller.connect();
  }, [controller]);
  return { resource: state.resource, retryAt: state.retryAt, retry: controller.refresh };
}
