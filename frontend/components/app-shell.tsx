import type { ReactNode } from "react";
import { SideNav, TabBar } from "./ui/navigation";
import { TopBar } from "./ui/top-bar";

// Phone pages whose large title collapses into the top bar on scroll.
const compactTitles: Record<string, string> = {
  "/transactions": "History",
  "/reports": "Monthly cash flow",
  "/targets": "Monthly targets",
  "/evidence": "Receipts",
};

export function AppShell({
  ledgerName,
  readOnly,
  activePath,
  accountAction,
  topBarAction,
  reviewCount,
  children,
}: {
  ledgerName?: string;
  readOnly?: boolean;
  activePath: string;
  accountAction: ReactNode;
  topBarAction?: ReactNode;
  reviewCount?: number | null;
  children: ReactNode;
}) {
  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        Skip to content
      </a>
      <nav aria-label="Transactions">
        <SideNav
          ledgerName={ledgerName}
          readOnly={readOnly}
          activePath={activePath}
          reviewCount={reviewCount}
        />
        <TabBar readOnly={readOnly} activePath={activePath} reviewCount={reviewCount} />
      </nav>
      <div className="shell-body">
        <TopBar
          ledgerName={ledgerName}
          readOnly={readOnly}
          accountAction={accountAction}
          action={topBarAction}
          compactTitle={compactTitles[activePath]}
        />
        <main id="main-content" className="app-content">
          {children}
        </main>
      </div>
    </div>
  );
}
