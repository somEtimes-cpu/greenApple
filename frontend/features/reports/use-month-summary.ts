"use client";

import { useEffect, useState } from "react";
import { useAuth } from "../../app/auth-provider";
import { ApiFailure } from "../../lib/api";
import { useWorkspaceScope } from "../transactions/workspace";
import { loadMonthlyReport } from "./api";
import { monthForLedger, type CurrencyReport, type MonthString } from "./contracts";

type MonthSummary =
  | { tag: "loading" }
  | { tag: "unavailable" }
  | { tag: "ready"; month: MonthString; currency: CurrencyReport | null; otherCurrencies: number };

export function otherCurrenciesLabel(count: number) {
  return `${count} more ${count === 1 ? "currency" : "currencies"} in Reports →`;
}

export function useMonthSummary(retry = 0): MonthSummary {
  const { request } = useAuth();
  const scope = useWorkspaceScope();
  const [summary, setSummary] = useState<MonthSummary>({ tag: "loading" });
  useEffect(() => {
    let controller: AbortController | undefined;
    function reconcile() {
      controller?.abort();
      setSummary({ tag: "loading" });
      const snapshot = scope.getSnapshot();
      if (snapshot.tag !== "ready") return;
      const owner = snapshot;
      const attempt = new AbortController();
      controller = attempt;
      function current() {
        const active = scope.getSnapshot();
        return (
          !attempt.signal.aborted &&
          active.tag === "ready" &&
          active.epoch === owner.epoch &&
          active.userId === owner.userId &&
          active.ledgerId === owner.ledgerId
        );
      }
      async function read() {
        try {
          const month = monthForLedger(new Date(), owner.ledger.timezone);
          const report = await loadMonthlyReport(request, owner.ledgerId, month, attempt.signal);
          if (!current()) return;
          const currency =
            report.currencies.find((entry) => entry.currency === owner.ledger.base_currency) ??
            null;
          setSummary({
            tag: "ready",
            month,
            currency,
            otherCurrencies: report.currencies.length - (currency ? 1 : 0),
          });
        } catch (error) {
          if (!current()) return;
          if (error instanceof ApiFailure) {
            const reason =
              error.kind === "unauthenticated" || error.status === 401
                ? "authentication"
                : error.status === 403
                  ? "permission"
                  : error.status === 404
                    ? "missing"
                    : null;
            if (reason) {
              scope.reject(owner, reason);
              return;
            }
          }
          setSummary({ tag: "unavailable" });
        }
      }
      void read();
    }
    const unsubscribe = scope.subscribe(reconcile);
    reconcile();
    return () => {
      controller?.abort();
      unsubscribe();
    };
  }, [request, scope, retry]);
  return summary;
}
