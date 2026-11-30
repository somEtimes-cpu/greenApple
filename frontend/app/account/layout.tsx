"use client";

import "./account.css";

import { usePathname } from "next/navigation";
import { useLayoutEffect, type ReactNode } from "react";
import { AuthView } from "../auth-view";
import { useTransactionWorkspace } from "../../features/transactions/workspace";

export default function AccountLayout({ children }: { children: ReactNode }) {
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
      ledgerDestination="/account"
      ledgerName={state.ledger?.name}
      readOnly={state.readOnly}
      activePath={pathname}
    >
      {state.ledger ? children : undefined}
    </AuthView>
  );
}
