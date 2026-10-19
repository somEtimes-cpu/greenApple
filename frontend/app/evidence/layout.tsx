"use client";

import { usePathname } from "next/navigation";
import { useLayoutEffect, type ReactNode } from "react";
import { AuthView } from "../auth-view";
import { useTransactionWorkspace } from "../../features/transactions/workspace";
import { EvidenceProvider } from "../../features/evidence/provider";

export default function EvidenceLayout({ children }: { children: ReactNode }) {
  const { state, setNavigation, signOut } = useTransactionWorkspace();
  const pathname = usePathname();
  useLayoutEffect(() => {
    setNavigation(pathname);
  }, [pathname, setNavigation]);
  return (
    <AuthView
      route="app"
      ledgerActions
      signOutAction={signOut}
      workspaceLocked={state.tag === "locked"}
      ledgerDestination="/evidence"
      ledgerName={state.ledger?.name}
      readOnly={state.readOnly}
      activePath={pathname}
    >
      {state.ledger ? <EvidenceProvider>{children}</EvidenceProvider> : undefined}
    </AuthView>
  );
}
