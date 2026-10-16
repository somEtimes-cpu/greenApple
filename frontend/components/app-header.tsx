import type { ReactNode } from "react";

export function AppHeader({ navigation, accountAction }: { navigation: ReactNode; accountAction: ReactNode }) {
  return <header className="app-header">
    <div className="app-header-inner">
      <span className="app-brand">Personal Expense Intelligence</span>
      {navigation}
      <div className="account-action">{accountAction}</div>
    </div>
  </header>;
}
