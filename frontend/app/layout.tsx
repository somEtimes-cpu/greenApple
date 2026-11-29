import "./globals.css";
import "./fluid-today.css";
import "./fluid-history.css";
import "./fluid-receipts.css";
import "./fluid-reports.css";
import "./shell.css";

import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { headers } from "next/headers";
import { motionRootCSS } from "../lib/motion";
import { NavigationTransitionProvider } from "../lib/navigation-transition";
import { RollingMoneyScope } from "../components/ui/rolling-money-scope";
import { SelectPickerScope } from "../components/ui/select-picker";
import { ReceiptTrackScope } from "../features/evidence/receipt-track";
import { AuthProvider } from "./auth-provider";
import { TransactionWorkspaceProvider } from "../features/transactions/workspace";
import { TransactionMotionScope } from "../features/transactions/motion-scope";
import { MonthlyReportProvider } from "../features/reports/provider";
import { MonthlyTargetProvider } from "../features/targets/provider";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Personal Expense Intelligence",
  description: "Your spending, with the receipts to back it up.",
};
// Browser chrome matches the canvas in each appearance.
export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#efeae0" },
    { media: "(prefers-color-scheme: dark)", color: "#15130f" },
  ],
};

const exactMoneyGuard = `if(typeof BigInt!=="function"){const show=()=>{if(!document.body)return;if(document.body.children.length===1&&document.getElementById("pei-money-unsupported"))return;const main=document.createElement("main");main.id="pei-money-unsupported";const message=document.createElement("p");message.setAttribute("role","alert");message.textContent="This browser does not support exact money entry. Use a browser with BigInt support.";main.append(message);document.body.replaceChildren(main)};new MutationObserver(show).observe(document.documentElement,{childList:true,subtree:true});addEventListener("DOMContentLoaded",show,{once:true});show()}`;

export default async function RootLayout({ children }: { children: ReactNode }) {
  const nonce = (await headers()).get("x-nonce") ?? "";
  // Zod also requires BigInt at import time, so this fixed fallback precedes hydration.
  return (
    <html lang="en">
      <head>
        <style nonce={nonce} id="motion-tokens">
          {motionRootCSS}
        </style>
      </head>
      <body>
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: exactMoneyGuard }} />
        <NavigationTransitionProvider>
          <AuthProvider>
            <TransactionWorkspaceProvider>
              <RollingMoneyScope />
              <SelectPickerScope />
              <ReceiptTrackScope />
              <TransactionMotionScope />
              <MonthlyReportProvider>
                <MonthlyTargetProvider>{children}</MonthlyTargetProvider>
              </MonthlyReportProvider>
            </TransactionWorkspaceProvider>
          </AuthProvider>
        </NavigationTransitionProvider>
      </body>
    </html>
  );
}
