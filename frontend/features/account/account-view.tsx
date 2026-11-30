"use client";

import { useAuth } from "../../app/auth-provider";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { NavigationLink } from "../../components/ui/navigation";
import { useTransactionWorkspace } from "../transactions/workspace";
import { AccountSettings } from "./account-settings";

// The phone Account tab, as on the iPhone. Desktop keeps the same links in the sidebar menu.
const places = [
  { href: "/?ledgers", label: "Choose ledger" },
  { href: "/targets", label: "Targets" },
  { href: "/reimbursements", label: "Claims" },
  { href: "/learned", label: "Learned" },
] as const;

export function AccountView() {
  const { state: auth } = useAuth();
  const { state, signOut } = useTransactionWorkspace();
  const email = auth.tag === "authenticated" ? auth.me.user.email : null;
  return (
    <section className="account-view" aria-labelledby="account-heading">
      <div className="page-title">
        <h1 id="account-heading">Account</h1>
      </div>
      <Card>
        <p className="field-help">Signed in as</p>
        <p className="account-view-email">{email ?? "Unknown email"}</p>
        {state.ledger && <p className="field-help">Ledger: {state.ledger.name}</p>}
      </Card>
      <nav className="account-view-links" aria-label="Account">
        {places.map((place) => (
          <NavigationLink key={place.href} activePath="/account" href={place.href}>
            {place.label}
          </NavigationLink>
        ))}
        <AccountSettings />
      </nav>
      <Button onClick={() => void signOut()}>Sign out</Button>
    </section>
  );
}
