"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useLayoutEffect, type ReactNode } from "react";
import { AuthView } from "../auth-view";
import { useTransactionWorkspace } from "../../features/transactions/workspace";

export default function TargetsLayout({ children }: { children: ReactNode }) {
  const { state, setNavigation, signOut } = useTransactionWorkspace();
  const pathname = usePathname();
  useLayoutEffect(() => { setNavigation(pathname); }, [pathname, setNavigation]);
  return <AuthView route="app" ledgerActions signOutAction={signOut} workspaceLocked={state.tag === "locked"} ledgerDestination="/targets" navigation={<nav aria-label="Targets"><Link href="/">Home</Link><Link href="/transactions">Transactions</Link><Link href="/reports">Reports</Link><Link href="/targets" aria-current="page">Targets</Link></nav>}>
    {state.ledger ? <div className="target-workspace">
      <p className="report-ledger">{state.ledger.name}{state.readOnly && <span className="status-badge status-voided">Read-only</span>}</p>
      {state.draft && <p className="draft-notice">{state.save.tag === "uncertain" ? "A save outcome is unknown. Your draft is kept in memory." : "Your draft is kept in memory."} <Link href={state.draft.baseline ? `/transactions/${state.draft.baseline.id}/edit` : "/transactions/new"}>Resume draft</Link></p>}
      {children}
    </div> : undefined}
  </AuthView>;
}
