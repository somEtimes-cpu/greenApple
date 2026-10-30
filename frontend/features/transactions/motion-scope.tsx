"use client";

import { useLayoutEffect } from "react";
import { useWorkspaceScope } from "./workspace";
import { cancelHistoryMotion } from "./history-motion";
import { purgeSavedTransaction } from "./saved-wash";

function purge() {
  cancelHistoryMotion();
  purgeSavedTransaction();
}

export function TransactionMotionScope() {
  const scope = useWorkspaceScope();
  useLayoutEffect(() => {
    purge();
    const unsubscribe = scope.subscribe(purge);
    return () => {
      unsubscribe();
      purge();
    };
  }, [scope]);
  return null;
}
