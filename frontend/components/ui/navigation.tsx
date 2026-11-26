"use client";

import Link from "next/link";
import type { ComponentProps } from "react";
import { useNavigationTransition } from "../../lib/navigation-transition";
import { Icon } from "../icon";
import { Chip } from "./chip";

type NavigationProps = {
  activePath: string;
  readOnly?: boolean;
  reviewCount?: number | null;
};
// Ordered as the sidebar reads; phone tabs show the first four.
const destinations = [
  { href: "/", label: "Today", icon: "today", group: "Money" },
  { href: "/transactions", label: "History", icon: "list", group: "Money" },
  { href: "/reports", label: "Reports", icon: "chart", group: "Money" },
  { href: "/evidence", label: "Receipts", icon: "receipt", group: "Paperwork" },
  { href: "/reimbursements", label: "Claims", icon: "claim", group: "Paperwork" },
  { href: "/targets", label: "Targets", icon: "target", group: "Planning" },
  { href: "/learned", label: "Learned", icon: "learned", group: "Planning" },
] as const;
const groups = ["Money", "Paperwork", "Planning"] as const;

function tabIndex(path: string) {
  return destinations.findIndex(
    ({ href }) => href === path || (href !== "/" && path.startsWith(`${href}/`)),
  );
}

export function navigationTransitionTypes(from: string, to: string): string[] {
  const origin = tabIndex(from);
  const destination = tabIndex(to);
  return origin === destination || origin < 0 || destination < 0
    ? []
    : [destination > origin ? "nav-forward" : "nav-back"];
}

export function NavigationLink({
  activePath,
  href,
  onClick,
  ...props
}: Omit<ComponentProps<typeof Link>, "href" | "transitionTypes"> & {
  activePath: string;
  href: string;
}) {
  const navigate = useNavigationTransition();
  return (
    <Link
      {...props}
      href={href}
      onClick={(event) => {
        onClick?.(event);
        if (
          !navigate ||
          event.defaultPrevented ||
          event.button !== 0 ||
          event.metaKey ||
          event.ctrlKey ||
          event.shiftKey ||
          event.altKey ||
          (event.currentTarget.target && event.currentTarget.target !== "_self") ||
          event.currentTarget.hasAttribute("download")
        )
          return;
        event.preventDefault();
        const [type] = navigationTransitionTypes(activePath, href);
        navigate(
          href,
          type === "nav-forward" ? "forward" : type === "nav-back" ? "back" : undefined,
        );
      }}
    />
  );
}

function Destination({
  destination,
  activePath,
  reviewCount,
}: {
  destination: (typeof destinations)[number];
  activePath: string;
  reviewCount?: number | null;
}) {
  const count =
    destination.href === "/evidence" && reviewCount && reviewCount > 0 ? reviewCount : null;
  const active =
    tabIndex(activePath) === destinations.indexOf(destination) &&
    activePath !== "/transactions/new";
  return (
    <NavigationLink
      activePath={activePath}
      href={destination.href}
      aria-label={count ? `Receipts, ${count} to review` : undefined}
      aria-current={active ? "page" : undefined}
    >
      {active && <span className="navigation-lens" aria-hidden="true" />}
      <Icon name={destination.icon} />
      <span>{destination.label}</span>
      {count && (
        <Chip className="review-count-chip" aria-hidden="true">
          {count}
        </Chip>
      )}
    </NavigationLink>
  );
}

export function DesktopNavigation({ activePath, reviewCount }: NavigationProps) {
  return (
    <nav className="desktop-navigation" aria-label="Transactions">
      {groups.map((group) => (
        <div className="navigation-group" role="group" aria-label={group} key={group}>
          <span className="navigation-group-label" aria-hidden="true">
            {group}
          </span>
          {destinations
            .filter((destination) => destination.group === group)
            .map((destination) => (
              <Destination
                key={destination.href}
                destination={destination}
                activePath={activePath}
                reviewCount={reviewCount}
              />
            ))}
        </div>
      ))}
    </nav>
  );
}

export function TabBar({ activePath, readOnly, reviewCount }: NavigationProps) {
  if (activePath === "/transactions/new" || /^\/transactions\/[^/]+\/edit$/.test(activePath))
    return null;
  return (
    <nav className="mobile-navigation" aria-label="Transactions">
      <div className={`tab-bar glass${readOnly ? " tab-bar-readonly" : ""}`}>
        {destinations.slice(0, 4).map((destination) => (
          <Destination
            key={destination.href}
            destination={destination}
            activePath={activePath}
            reviewCount={reviewCount}
          />
        ))}
      </div>
      {!readOnly && (
        <NavigationLink
          activePath={activePath}
          className="tab-capture glass"
          href="/evidence"
          aria-label="Add receipt"
        >
          <span>
            <Icon name="camera" />
          </span>
        </NavigationLink>
      )}
    </nav>
  );
}
