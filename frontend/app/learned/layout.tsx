"use client";

import "./learned.css";

import { usePathname } from "next/navigation";
import { useLayoutEffect, type ReactNode } from "react";
import { AuthView } from "../auth-view";
import { useTransactionWorkspace } from "../../features/transactions/workspace";
import { LearnedScope } from "../../features/learned/session";
import { NavigationLink } from "../../components/ui/navigation";

export default function LearnedLayout({ children }: { children: ReactNode }) {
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
      ledgerDestination="/learned"
      ledgerName={state.ledger?.name}
      readOnly={state.readOnly}
      activePath={pathname}
    >
      {state.ledger ? (
        <LearnedScope>
          <div className="learned-workspace">
            {state.draft && (
              <p className="draft-notice">
                <NavigationLink
                  activePath={pathname}
                  href={
                    state.draft.baseline
                      ? `/transactions/${state.draft.baseline.id}/edit`
                      : "/transactions/new"
                  }
                >
                  Resume draft
                </NavigationLink>
              </p>
            )}
            {children}
          </div>
        </LearnedScope>
      ) : undefined}
    </AuthView>
  );
}
