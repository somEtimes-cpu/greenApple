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
const roles = { owner: "Owner", editor: "Editor", viewer: "Viewer" } as const;

export function AccountView() {
  const { state: auth } = useAuth();
  const { state, signOut } = useTransactionWorkspace();
  const email = auth.tag === "authenticated" ? auth.me.user.email : null;
  return (
    <section className="account-view" aria-labelledby="account-heading">
      <div className="page-title page-band">
        <h1 id="account-heading">Account</h1>
      </div>
      <section className="account-group" aria-labelledby="account-signed-in">
        <h2 id="account-signed-in" className="mono-label">
          Signed in as
        </h2>
        <Card>
          <p className="account-view-email">{email ?? "Unknown email"}</p>
          {state.ledger && <p className="field-help">{roles[state.ledger.role]}</p>}
        </Card>
      </section>
      {state.ledger && (
        <section className="account-group" aria-labelledby="account-ledger">
          <h2 id="account-ledger" className="mono-label">
            Ledger
          </h2>
          <Card>
            <p>{state.ledger.name}</p>
            <p className="field-help">
              {roles[state.ledger.role]} · {state.ledger.base_currency}
            </p>
          </Card>
        </section>
      )}
      <nav className="account-view-links" aria-label="Account">
        {places.map((place) => (
          <NavigationLink key={place.href} activePath="/account" href={place.href}>
            {place.label}
          </NavigationLink>
        ))}
        <AccountSettings />
      </nav>
      <Button size="lg" onClick={() => void signOut()}>
        Sign out
      </Button>
    </section>
  );
}
