"use client";
import { AuthView } from "./auth-view";
import { Suspense, useLayoutEffect, useSyncExternalStore } from "react";
import { useSearchParams } from "next/navigation";
import { useTransactionWorkspace, useWorkspaceScope } from "../features/transactions/workspace";
import { Today } from "../features/today/today";

export const dynamic = "force-dynamic";
export default function Home() {
  return (
    <Suspense fallback={<AuthView route="app" />}>
      <HomeWorkspace />
    </Suspense>
  );
}

function HomeWorkspace() {
  const { state, signOut, setNavigation } = useTransactionWorkspace();
  const scope = useWorkspaceScope();
  const owner = useSyncExternalStore(scope.subscribe, scope.getSnapshot, scope.getSnapshot);
  const picker = useSearchParams().has("ledgers");
  useLayoutEffect(() => {
    setNavigation("/");
    return () => setNavigation("");
  }, [setNavigation]);
  return (
    <AuthView
      route="app"
      ledgerName={state.ledger?.name}
      readOnly={state.readOnly}
      activePath="/"
      ledgerActions
      signOutAction={signOut}
      workspaceLocked={state.tag === "locked"}
    >
      {!picker && owner.tag === "ready" && state.tag === "ready" ? (
        <Today ledger={owner.ledger} readOnly={state.readOnly} />
      ) : undefined}
    </AuthView>
  );
}
