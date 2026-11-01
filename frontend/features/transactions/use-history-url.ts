"use client";

import { useLayoutEffect } from "react";
import { historyFilterParams, parseHistoryQuery } from "./history-filters";
import { useTransactionWorkspace, useWorkspaceScope } from "./workspace";

export function useHistoryUrl() {
  const { subscribe, getSnapshot, restoreHistoryFilters, loadHistory } = useTransactionWorkspace();
  const scope = useWorkspaceScope();
  useLayoutEffect(() => {
    let owner = "";
    let initialized = false;
    let restoring = false;
    function scopeKey() {
      const current = scope.getSnapshot();
      return current.tag === "ready"
        ? `${current.epoch}:${current.userId}:${current.ledgerId}`
        : "";
    }
    function write(replace = false) {
      if (window.location.pathname !== "/transactions") return;
      const query = historyFilterParams(getSnapshot().historyFilters);
      const current = scope.getSnapshot();
      if (query.size && current.tag === "ready") query.set("filter_ledger", current.ledgerId);
      const search = query.size ? `?${query}` : "";
      if (search === window.location.search) return;
      window.history[replace ? "replaceState" : "pushState"](
        window.history.state,
        "",
        `${window.location.pathname}${search}${window.location.hash}`,
      );
    }
    function restore(read = false) {
      if (!scopeKey() || window.location.pathname !== "/transactions") return;
      const current = scope.getSnapshot();
      if (current.tag !== "ready") return;
      const query = new URLSearchParams(window.location.search);
      const ledger = query.getAll("filter_ledger");
      const wrongLedger =
        ledger.length > 0 && (ledger.length !== 1 || ledger[0] !== current.ledgerId);
      const existing = getSnapshot().historyFilters;
      const parsed = wrongLedger
        ? {}
        : !read && query.size === 0
          ? existing
          : parseHistoryQuery(query);
      restoring = true;
      if (
        parsed === null ||
        historyFilterParams(parsed).toString() !== historyFilterParams(existing).toString()
      )
        restoreHistoryFilters(parsed ?? {}, parsed === null);
      restoring = false;
      write(true);
      if (read) void loadHistory();
    }
    function syncScope() {
      const next = scopeKey();
      if (!initialized && next) {
        owner = next;
        initialized = true;
        restore();
      } else if (initialized && owner !== next) {
        owner = next;
        // A URL's selected references belong to one session and ledger only.
        write(true);
      }
    }
    const offScope = scope.subscribe(syncScope);
    syncScope();
    const offStore = subscribe(() => {
      syncScope();
      if (initialized && owner && !restoring) write();
    });
    const pop = () => restore(true);
    window.addEventListener("popstate", pop);
    return () => {
      offScope();
      offStore();
      window.removeEventListener("popstate", pop);
    };
  }, [scope, subscribe, getSnapshot, restoreHistoryFilters, loadHistory]);
}
