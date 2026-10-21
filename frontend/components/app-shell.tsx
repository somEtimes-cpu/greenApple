import type { ReactNode } from "react";
import { SideNav, TabBar } from "./ui/navigation";
import { TopBar } from "./ui/top-bar";

export function AppShell({
  ledgerName,
  readOnly,
  activePath,
  accountAction,
  topBarAction,
  children,
}: {
  ledgerName?: string;
  readOnly?: boolean;
  activePath: string;
  accountAction: ReactNode;
  topBarAction?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        Skip to content
      </a>
      <nav aria-label="Transactions">
        <SideNav ledgerName={ledgerName} readOnly={readOnly} activePath={activePath} />
        <TabBar readOnly={readOnly} activePath={activePath} />
      </nav>
      <div className="shell-body">
        <TopBar
          ledgerName={ledgerName}
          readOnly={readOnly}
          accountAction={accountAction}
          action={topBarAction}
          compactTitle={activePath === "/transactions" ? "History" : undefined}
        />
        <main id="main-content" className="app-content">
          {children}
        </main>
      </div>
    </div>
  );
}
