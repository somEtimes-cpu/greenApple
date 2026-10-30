"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useLayoutEffect, type ReactNode } from "react";
import { AuthView } from "../auth-view";
import { Button } from "../../components/ui/button";
import { useReadCooldown, useTransactionWorkspace } from "../../features/transactions/workspace";
import { TransactionLink } from "../../features/transactions/transaction-link";
import { Icon } from "../../components/icon";
export default function TransactionsLayout({ children }: { children: ReactNode }) {
  const { state, setNavigation, signOut, loadHistory } = useTransactionWorkspace();
  const pathname = usePathname();
  const cooling = useReadCooldown(
    state.history.tag === "failed"
      ? state.history.retryAt
      : state.historyMore.tag === "failed"
        ? state.historyMore.retryAt
        : 0,
  );
  useLayoutEffect(() => {
    setNavigation(pathname);
  }, [pathname, setNavigation]);
  const entry = pathname === "/transactions/new" || pathname.endsWith("/edit");
  return (
    <AuthView
      route="app"
      ledgerActions
      signOutAction={signOut}
      workspaceLocked={state.tag === "locked"}
      ledgerDestination={pathname}
      ledgerName={state.ledger?.name}
      readOnly={state.readOnly}
      activePath={pathname}
      topBarAction={
        pathname === "/transactions" && state.ledger ? (
          <Button
            variant="quiet"
            className="icon-button"
            aria-label="Refresh"
            title="Refresh"
            aria-disabled={cooling}
            onClick={() => {
              if (!cooling) void loadHistory();
            }}
          >
            <Icon name="refresh" />
          </Button>
        ) : undefined
      }
    >
      {state.ledger ? (
        <div className={`transaction-workspace${entry ? " transaction-entry" : ""}`}>
          {pathname !== "/transactions" && (
            <div className="transaction-breadcrumb">
              <TransactionLink
                href="/transactions"
                transactionId={pathname.split("/")[2]}
                destination="row"
              >
                <Icon name="back" />
                History
              </TransactionLink>
            </div>
          )}
          {state.draft &&
            (state.save.tag === "uncertain" ||
              pathname !==
                (state.draft.baseline
                  ? `/transactions/${state.draft.baseline.id}/edit`
                  : "/transactions/new")) && (
              <p className="draft-notice">
                {state.save.tag === "uncertain" ? "A save outcome is unknown." : ""}{" "}
                <Link
                  href={
                    state.draft.baseline
                      ? `/transactions/${state.draft.baseline.id}/edit`
                      : "/transactions/new"
                  }
                >
                  Resume draft
                </Link>
              </p>
            )}
          {children}
        </div>
      ) : undefined}
    </AuthView>
  );
}
