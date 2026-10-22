import Link from "next/link";
import { Icon } from "../icon";
import { Chip } from "./chip";

type NavigationProps = {
  activePath: string;
  readOnly?: boolean;
  ledgerName?: string;
  reviewCount?: number | null;
};
const destinations = [
  { href: "/transactions", label: "History", icon: "list" },
  { href: "/reports", label: "Reports", icon: "chart" },
  { href: "/targets", label: "Targets", icon: "target" },
  { href: "/evidence", label: "Receipts", icon: "receipt" },
] as const;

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
  return (
    <Link
      href={destination.href}
      aria-label={count ? `Receipts, ${count} to review` : undefined}
      aria-current={
        activePath.startsWith(destination.href) && activePath !== "/transactions/new"
          ? "page"
          : undefined
      }
    >
      <Icon name={destination.icon} />
      <span>{destination.label}</span>
      {count && (
        <Chip className="review-count-chip" aria-hidden="true">
          {count} to review
        </Chip>
      )}
    </Link>
  );
}

export function SideNav({ activePath, readOnly, ledgerName, reviewCount }: NavigationProps) {
  return (
    <div className="side-nav glass">
      <Link
        className="ledger-switcher"
        href="/"
        aria-label="Choose ledger"
        title={ledgerName ?? "Choose ledger"}
      >
        <span className="ledger-mark" aria-hidden="true">
          {ledgerName?.slice(0, 1) ?? "pe"}
        </span>
        <span className="ledger-name">{ledgerName ?? "Choose ledger"}</span>
        <span aria-hidden="true">⌄</span>
      </Link>
      <div className="side-links">
        <p className="side-group-title">Ledger</p>
        {destinations.slice(0, 3).map((destination) => (
          <Destination key={destination.href} destination={destination} activePath={activePath} />
        ))}
      </div>
      <div className="side-links">
        <p className="side-group-title">Capture</p>
        <Destination
          destination={destinations[3]}
          activePath={activePath}
          reviewCount={reviewCount}
        />
      </div>
      {!readOnly && (
        <div className="side-actions">
          <Link className="ui-button ui-button-capture ui-button-lg" href="/evidence">
            <Icon name="camera" />
            Capture receipt
          </Link>
          <Link className="ui-button ui-button-secondary" href="/transactions/new">
            <Icon name="plus" />
            New transaction
          </Link>
        </div>
      )}
    </div>
  );
}

export function TabBar({ activePath, readOnly, reviewCount }: NavigationProps) {
  if (activePath === "/transactions/new" || /^\/transactions\/[^/]+\/edit$/.test(activePath))
    return null;
  return (
    <div className="mobile-navigation">
      <div className={`tab-bar glass${readOnly ? " tab-bar-readonly" : ""}`}>
        {destinations.map((destination) => (
          <Destination
            key={destination.href}
            destination={destination}
            activePath={activePath}
            reviewCount={reviewCount}
          />
        ))}
      </div>
      {!readOnly && (
        <Link className="tab-capture glass" href="/evidence" aria-label="Capture receipt">
          <span>
            <Icon name="camera" />
          </span>
        </Link>
      )}
    </div>
  );
}
