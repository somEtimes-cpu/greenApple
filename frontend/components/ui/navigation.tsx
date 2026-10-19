import Link from "next/link";
import { Icon } from "../icon";

type NavigationProps = { activePath: string; readOnly?: boolean; ledgerName?: string };
const destinations = [
  { href: "/transactions", label: "History" },
  { href: "/reports", label: "Reports" },
  { href: "/evidence", label: "Evidence" },
  { href: "/targets", label: "Targets" },
];

function Destination({
  destination,
  activePath,
}: {
  destination: (typeof destinations)[number];
  activePath: string;
}) {
  return (
    <Link
      href={destination.href}
      aria-current={
        activePath.startsWith(destination.href) && activePath !== "/transactions/new"
          ? "page"
          : undefined
      }
    >
      {destination.label}
    </Link>
  );
}

export function SideNav({ activePath, readOnly, ledgerName }: NavigationProps) {
  return (
    <div className="side-nav">
      <span className="side-wordmark">Personal Expense Intelligence</span>
      <Link className="ledger-switcher" href="/" aria-label="Choose ledger">
        {ledgerName ?? "Choose ledger"}
        <span aria-hidden="true">⌄</span>
      </Link>
      <div className="side-links">
        {destinations.map((destination) => (
          <Destination key={destination.href} destination={destination} activePath={activePath} />
        ))}
      </div>
      {!readOnly && (
        <Link className="ui-button ui-button-primary ui-button-lg" href="/transactions/new">
          <Icon name="plus" />
          New transaction
        </Link>
      )}
    </div>
  );
}

export function TabBar({ activePath, readOnly }: NavigationProps) {
  if (activePath === "/transactions/new" || /^\/transactions\/[^/]+\/edit$/.test(activePath))
    return null;
  return (
    <div className={`tab-bar${readOnly ? " tab-bar-readonly" : ""}`}>
      {destinations.slice(0, 2).map((destination) => (
        <Destination key={destination.href} destination={destination} activePath={activePath} />
      ))}
      {!readOnly && (
        <Link className="tab-add" href="/transactions/new" aria-label="New transaction">
          <Icon name="plus" />
        </Link>
      )}
      {destinations.slice(2).map((destination) => (
        <Destination key={destination.href} destination={destination} activePath={activePath} />
      ))}
    </div>
  );
}
