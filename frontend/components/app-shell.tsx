"use client";

import type { ReactNode } from "react";
import { TabBar } from "./ui/navigation";
import { TopBar } from "./ui/top-bar";

// Phone pages whose large title collapses into the top bar on scroll.
const compactTitles: Record<string, string> = {
  "/transactions": "History",
  "/reports": "Reports",
  "/learned": "Learned",
  "/targets": "Monthly targets",
  "/reimbursements": "Claims",
  "/evidence": "Receipts",
};

export function AppShell({
  ledgerName,
  readOnly,
  activePath,
  accountEmail,
  accountAction,
  topBarAction,
  reviewCount,
  children,
}: {
  ledgerName?: string;
  readOnly?: boolean;
  activePath: string;
  accountEmail?: string | null;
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
      <div className="shell-body">
        <TopBar
          ledgerName={ledgerName}
          readOnly={readOnly}
          accountEmail={accountEmail}
          accountAction={accountAction}
          action={topBarAction}
          compactTitle={compactTitles[activePath]}
          activePath={activePath}
          reviewCount={reviewCount}
        />
        <main id="main-content" className="app-content">
          {children}
        </main>
        <TabBar readOnly={readOnly} activePath={activePath} reviewCount={reviewCount} />
      </div>
    </div>
  );
}
