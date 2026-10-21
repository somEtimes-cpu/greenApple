"use client";

import Link from "next/link";
import { useRef, type ReactNode } from "react";
import { Tag } from "./tag";
import { Icon } from "../icon";

export function TopBar({
  ledgerName,
  readOnly,
  accountAction,
  action,
  compactTitle,
}: {
  ledgerName?: string;
  readOnly?: boolean;
  accountAction: ReactNode;
  action?: ReactNode;
  compactTitle?: string;
}) {
  const menu = useRef<HTMLDetailsElement>(null);
  return (
    <header className="top-bar">
      <span className="sr-only top-bar-desktop-title">{ledgerName ?? "Choose ledger"}</span>
      <Link
        className="top-bar-ledger glass"
        href="/"
        aria-label="Choose ledger"
        title={ledgerName ?? "Choose ledger"}
      >
        <span className="ledger-mark" aria-hidden="true">
          {ledgerName?.slice(0, 1) ?? "pe"}
        </span>
        <span className="top-bar-title">
          <span>{ledgerName ?? "Choose ledger"}</span>
          {compactTitle && (
            <span className="top-bar-compact-title" aria-hidden="true">
              {compactTitle}
            </span>
          )}
        </span>
        <span aria-hidden="true">⌄</span>
      </Link>
      {readOnly && ledgerName && <Tag>Read-only</Tag>}
      <div className="top-bar-actions glass">
        {!readOnly && (
          <Link className="top-bar-new glass" href="/transactions/new" aria-label="New transaction">
            <Icon name="plus" />
          </Link>
        )}
        {action && <div className="top-bar-action glass">{action}</div>}
        <details
          ref={menu}
          className="account-menu"
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget))
              event.currentTarget.open = false;
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              menu.current!.open = false;
              menu.current!.querySelector("summary")?.focus();
            }
          }}
        >
          <summary className="glass" role="button" aria-label="Account">
            <Icon name="account" />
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
      </div>
    </header>
  );
}
