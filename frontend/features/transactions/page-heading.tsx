"use client";
import { useEffect, useRef, type ReactNode } from "react";
import { useTransactionWorkspace } from "./workspace";
export function TransactionHeading({ id, children }: { id?: string; children: ReactNode }) {
  const { state } = useTransactionWorkspace();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus(); }, []);
  return <div className="page-title"><h1 id={id} ref={heading} tabIndex={-1}>{children}</h1>{state.ledger && <p className="ledger-subtitle">{state.ledger.name}{state.readOnly && <span className="status-badge status-voided">Read-only</span>}</p>}</div>;
}
