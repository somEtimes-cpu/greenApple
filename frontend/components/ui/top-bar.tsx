"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { Tag } from "./tag";
import { Icon } from "../icon";
import { DesktopNavigation, NavigationLink } from "./navigation";

export function TopBar({
  ledgerName,
  readOnly,
  accountEmail,
  accountAction,
  action,
  compactTitle,
  activePath,
  reviewCount,
}: {
  ledgerName?: string;
  readOnly?: boolean;
  accountEmail?: string | null;
  accountAction: ReactNode;
  action?: ReactNode;
  compactTitle?: string;
  activePath: string;
  reviewCount?: number | null;
}) {
  const menu = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const dismiss = (event: PointerEvent) => {
      const details = menu.current;
      if (details?.open && !details.contains(event.target as Node)) details.open = false;
    };
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, []);
  return (
    <header className="top-bar">
      {/* Top left goes home once a ledger is open; switching lives in the Account menu. */}
      <NavigationLink
        activePath={activePath}
        className="top-bar-ledger glass"
        href={ledgerName ? "/" : "/?ledgers"}
        aria-label={ledgerName ? `Home, ${ledgerName}` : "Choose ledger"}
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
        {!ledgerName && <span aria-hidden="true">⌄</span>}
      </NavigationLink>
      {readOnly && ledgerName && <Tag>Read-only</Tag>}
      <DesktopNavigation activePath={activePath} reviewCount={reviewCount} />
      <div className="top-bar-actions">
        {!readOnly && (
          <NavigationLink
            activePath={activePath}
            className="top-bar-new glass"
            href="/transactions/new"
            aria-label="Add payment"
          >
            <Icon name="plus" />
            <span>Add payment</span>
          </NavigationLink>
        )}
        {!readOnly && (
          <NavigationLink
            activePath={activePath}
            className="top-bar-capture ui-button ui-button-capture"
            href="/evidence"
          >
            <Icon name="camera" />
            <span>Add receipt</span>
          </NavigationLink>
        )}
        {action && <div className="top-bar-action glass">{action}</div>}
        <details
          ref={menu}
          className="account-menu"
          onBlur={(event) => {
            // Safari does not focus a clicked link, so a blur without a new focus target is
            // left to the outside-pointer handler; closing here would swallow the click.
            const next = event.relatedTarget;
            if (next && !event.currentTarget.contains(next)) event.currentTarget.open = false;
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              menu.current!.open = false;
              menu.current!.querySelector("summary")?.focus();
            }
          }}
        >
          <summary
            className="glass"
            role="button"
            aria-label={accountEmail ? `Account, ${accountEmail}` : "Account"}
            title={accountEmail ?? undefined}
          >
            <Icon name="account" />
            <span className="account-menu-label">{accountEmail ?? "Account"}</span>
          </summary>
          <div className="account-menu-content">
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
              className="account-learned"
              href="/learned"
              aria-current={activePath === "/learned" ? "page" : undefined}
              onClick={() => {
                menu.current!.open = false;
              }}
            >
              Learned
            </NavigationLink>
            {accountAction}
          </div>
        </details>
      </div>
    </header>
  );
}
