"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useLayoutEffect, type ReactNode } from "react";
import { AuthView } from "../auth-view";
import { useTransactionWorkspace } from "../../features/transactions/workspace";
import { Icon } from "../../components/icon";
export default function TransactionsLayout({ children }: { children: ReactNode }) {
  const { state, setNavigation, signOut } = useTransactionWorkspace();
  const pathname = usePathname();
  useLayoutEffect(() => { setNavigation(pathname); }, [pathname, setNavigation]);
  const entry = pathname === "/transactions/new" || pathname.endsWith("/edit");
  return <AuthView route="app" ledgerActions signOutAction={signOut} workspaceLocked={state.tag === "locked"} ledgerDestination={pathname} navigation={<nav aria-label="Transactions"><Link href="/">Home</Link><Link href="/transactions" aria-current="page">Transactions</Link><Link href="/reports">Reports</Link><Link href="/targets">Targets</Link></nav>}>{state.ledger ? <div className={`transaction-workspace${entry ? " transaction-entry" : ""}`}>
    {pathname !== "/transactions" && <div className="transaction-breadcrumb"><Link href="/transactions"><Icon name="back" />Transactions</Link>{!entry && !state.readOnly && <Link className="button button-primary" href="/transactions/new"><Icon name="plus" />New transaction</Link>}</div>}
    {state.draft && (state.save.tag === "uncertain" || pathname !== (state.draft.baseline ? `/transactions/${state.draft.baseline.id}/edit` : "/transactions/new")) && <p className="draft-notice">{state.save.tag === "uncertain" ? "A save outcome is unknown. Your draft is kept in memory." : "Your draft is kept in memory."} <Link href={state.draft.baseline ? `/transactions/${state.draft.baseline.id}/edit` : "/transactions/new"}>Resume draft</Link></p>}
    {children}
  </div> : undefined}</AuthView>;
}
