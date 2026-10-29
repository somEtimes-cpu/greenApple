"use client";

import { useLayoutEffect } from "react";
import { useWorkspaceScope } from "../../features/transactions/workspace";
import { purgeRollingMoney } from "./rolling-money";

export function RollingMoneyScope() {
  const scope = useWorkspaceScope();
  useLayoutEffect(() => {
    purgeRollingMoney();
    // The workspace publishes privacy closure before notifying React.
    const unsubscribe = scope.subscribe(purgeRollingMoney);
    return () => {
      unsubscribe();
      purgeRollingMoney();
    };
  }, [scope]);
  return null;
}
