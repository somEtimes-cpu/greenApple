"use client";

import { useRef, type ReactNode } from "react";
import { Tag } from "./tag";
import { Icon } from "../icon";
import { DesktopNavigation, NavigationLink } from "./navigation";

export function TopBar({
  ledgerName,
  readOnly,
  accountAction,
  action,
  compactTitle,
  activePath,
  reviewCount,
}: {
  ledgerName?: string;
  readOnly?: boolean;
  accountAction: ReactNode;
  action?: ReactNode;
  compactTitle?: string;
  activePath: string;
  reviewCount?: number | null;
}) {
  const menu = useRef<HTMLDetailsElement>(null);
  return (
    <header className="top-bar">
      <NavigationLink
        activePath={activePath}
        className="top-bar-ledger glass"
        href="/?ledgers"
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
      </NavigationLink>
      {readOnly && ledgerName && <Tag>Read-only</Tag>}
      <DesktopNavigation activePath={activePath} reviewCount={reviewCount} />
      <div className="top-bar-actions">
        {!readOnly && (
          <NavigationLink
            activePath={activePath}
            className="top-bar-new glass"
            href="/transactions/new"
            aria-label="New transaction"
          >
            <Icon name="plus" />
            <span>New</span>
          </NavigationLink>
        )}
        {!readOnly && (
          <NavigationLink
            activePath={activePath}
            className="top-bar-capture ui-button ui-button-capture"
            href="/evidence"
          >
            <Icon name="camera" />
            <span>Capture receipt</span>
          </NavigationLink>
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
          <div className="account-menu-content glass">
            <NavigationLink
              activePath={activePath}
              href="/?ledgers"
              onClick={() => {
                menu.current!.open = false;
              }}
            >
              Choose ledger
            </NavigationLink>
            <NavigationLink
              activePath={activePath}
              className="account-targets"
              href="/targets"
              aria-current={activePath === "/targets" ? "page" : undefined}
              onClick={() => {
                menu.current!.open = false;
              }}
            >
              Targets
            </NavigationLink>
            <NavigationLink
              activePath={activePath}
              className="account-targets"
              href="/reimbursements"
              aria-current={activePath.startsWith("/reimbursements") ? "page" : undefined}
              onClick={() => {
                menu.current!.open = false;
              }}
            >
              Claims
            </NavigationLink>
            <NavigationLink
              activePath={activePath}
              className="account-targets"
              href="/learned"
              aria-current={activePath === "/learned" ? "page" : undefined}
              onClick={() => {
                menu.current!.open = false;
              }}
            >
              Learned from you
            </NavigationLink>
            {accountAction}
          </div>
        </details>
      </div>
    </header>
  );
}
