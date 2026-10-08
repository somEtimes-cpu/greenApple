import "./globals.css";

import type { Metadata } from "next";
import type { ReactNode } from "react";
import { AuthProvider } from "./auth-provider";
import { TransactionWorkspaceProvider } from "../features/transactions/workspace";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Personal Expense Intelligence",
  description: "A personal, evidence-backed financial record.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return <html lang="en"><body><AuthProvider><TransactionWorkspaceProvider>{children}</TransactionWorkspaceProvider></AuthProvider></body></html>;
}
