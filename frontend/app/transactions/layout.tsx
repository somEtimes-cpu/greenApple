"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useLayoutEffect, type ReactNode } from "react";
import { AuthView } from "../auth-view";
import { useTransactionWorkspace } from "../../features/transactions/workspace";
export default function TransactionsLayout({ children }: { children: ReactNode }) {
  const { state, setNavigation, signOut } = useTransactionWorkspace();
  const pathname = usePathname();
  useLayoutEffect(() => { setNavigation(pathname); }, [pathname, setNavigation]);
  return <AuthView route="app" ledgerActions signOutAction={signOut}>{state.ledger ? <div className="transaction-workspace">
    <p>Ledger: {state.ledger.name} · {state.ledger.role}</p>
    <nav aria-label="Transactions"><Link href="/transactions">History</Link>{!state.readOnly && <Link href="/transactions/new">New transaction</Link>}<Link href="/">Choose ledger</Link></nav>
    {children}
  </div> : undefined}</AuthView>;
}
