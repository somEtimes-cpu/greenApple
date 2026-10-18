"use client";
import { AuthView } from "./auth-view";
import { useTransactionWorkspace } from "../features/transactions/workspace";
import { useAuth } from "./auth-provider";
import Link from "next/link";

export const dynamic = "force-dynamic";
export default function Home() {
  const { state, signOut } = useTransactionWorkspace();
  const auth = useAuth();
  return <><AuthView route="app" ledgerActions signOutAction={signOut} workspaceLocked={state.tag === "locked"} />
    {auth.state.tag === "authenticated" && state.tag !== "locked" && <nav className="target-home-link" aria-label="Reference targets"><Link href="/targets">Targets</Link></nav>}
  </>;
}
