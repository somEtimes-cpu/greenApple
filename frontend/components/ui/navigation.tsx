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
// Ordered as the sidebar reads. The first four are the everyday places at the top of
// the sidebar. The rest are visited now and then and sit under "More".
const destinations = [
  { href: "/", label: "Today", icon: "today" },
  { href: "/transactions", label: "History", icon: "list" },
  { href: "/reports", label: "Reports", icon: "chart" },
  { href: "/evidence", label: "Receipts", icon: "receipt" },
  { href: "/reimbursements", label: "Claims", icon: "claim" },
  { href: "/targets", label: "Targets", icon: "target" },
  { href: "/learned", label: "Learned", icon: "learned" },
] as const;
const everyday = destinations.slice(0, 4);
const occasional = destinations.slice(4);
// Phone tabs match the iPhone app: capture first (typing a payment in is offered there),
// then History, Reports and Account. Today stays one tap away on the ledger button.
const phoneTabs = [
  { href: "/evidence", label: "Add receipt", icon: "camera" },
  destinations[1],
  destinations[2],
  { href: "/account", label: "Account", icon: "account" },
] as const;
type Place = {
  href: string;
  label: string;
  icon: (typeof phoneTabs)[number]["icon"] | (typeof destinations)[number]["icon"];
};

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
  destination: Place;
  activePath: string;
  reviewCount?: number | null;
}) {
  const count =
    destination.href === "/evidence" && reviewCount && reviewCount > 0 ? reviewCount : null;
  const active =
    (destination.href === activePath ||
      (destination.href !== "/" && activePath.startsWith(`${destination.href}/`))) &&
    activePath !== "/transactions/new";
  return (
    <NavigationLink
      activePath={activePath}
      href={destination.href}
      aria-label={count ? `${destination.label}, ${count} to review` : undefined}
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
  const link = (destination: Place) => (
    <Destination
      key={destination.href}
      destination={destination}
      activePath={activePath}
      reviewCount={reviewCount}
    />
  );
  // Open while one of its pages is showing; otherwise it stays folded away.
  const occasionalActive = occasional.some(
    (destination) => tabIndex(activePath) === destinations.indexOf(destination),
  );
  return (
    <nav className="desktop-navigation" aria-label="Transactions">
      <div className="navigation-group">{everyday.map(link)}</div>
      <details
        key={occasionalActive ? "open" : "closed"}
        className="navigation-more"
        open={occasionalActive}
      >
        <summary>
          <span>More</span>
          <Icon name="chevron" />
        </summary>
        <div className="navigation-group">{occasional.map(link)}</div>
      </details>
    </nav>
  );
}

export function TabBar({ activePath, reviewCount }: NavigationProps) {
  if (activePath === "/transactions/new" || /^\/transactions\/[^/]+\/edit$/.test(activePath))
    return null;
  return (
    <nav className="mobile-navigation" aria-label="Transactions">
      <div className="tab-bar glass">
        {phoneTabs.map((destination) => (
          <Destination
            key={destination.href}
            destination={destination}
            activePath={activePath}
            reviewCount={reviewCount}
          />
        ))}
      </div>
    </nav>
  );
}
