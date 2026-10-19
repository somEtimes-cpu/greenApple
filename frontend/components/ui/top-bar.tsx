"use client";

import Link from "next/link";
import { useRef, type ReactNode } from "react";
import { Tag } from "./tag";

export function TopBar({
  ledgerName,
  readOnly,
  accountAction,
  action,
}: {
  ledgerName?: string;
  readOnly?: boolean;
  accountAction: ReactNode;
  action?: ReactNode;
}) {
  const menu = useRef<HTMLDetailsElement>(null);
  return (
    <header className="top-bar">
      <div className="top-bar-title">
        <span>{ledgerName ?? "Choose ledger"}</span>
        {readOnly && ledgerName && <Tag>Read-only</Tag>}
      </div>
      {action}
      <details
        ref={menu}
        className="account-menu"
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            menu.current!.open = false;
            menu.current!.querySelector("summary")?.focus();
          }
        }}
      >
        <summary role="button" aria-label="Account">
          Account
        </summary>
        <div className="account-menu-content">
          <Link
            href="/"
            onClick={() => {
              menu.current!.open = false;
            }}
          >
            Choose ledger
          </Link>
          {accountAction}
        </div>
      </details>
    </header>
  );
}
