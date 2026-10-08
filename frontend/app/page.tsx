"use client";
import { AuthView } from "./auth-view";
import { useTransactionWorkspace } from "../features/transactions/workspace";

export const dynamic = "force-dynamic";
export default function Home() { const { state, signOut } = useTransactionWorkspace(); return <AuthView route="app" ledgerActions signOutAction={signOut} workspaceLocked={state.tag === "locked"} />; }
