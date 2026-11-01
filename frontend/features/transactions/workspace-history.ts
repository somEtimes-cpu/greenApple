import type { WorkspaceModel, WorkspaceScopeOwner } from "./workspace-state";
import type { WorkspaceSession } from "./workspace-session";
import { listTransactions, transactionError } from "./api";
import {
  HistoryFiltersSchema,
  historyFilterDraft,
  validateHistoryFilters,
  type HistoryFilters,
  type HistoryFilterDraft,
} from "./history-filters";
import { empty } from "./workspace-state";

export function createWorkspaceHistory(model: WorkspaceModel, session: WorkspaceSession) {
  const { authorize, current, resourceFailure, retryAt, publish } = session;
  let navigation = "";
  function setNavigation(path: string) {
    if (path !== navigation) {
      navigation = path;
      model.navigationRevision += 1;
      if (model.data.voidAttempt.tag === "submitting")
        model.data.voidAttempt = { ...model.data.voidAttempt, tag: "uncertain" };
      for (const channel of ["history", "detail", "void", "item"] as const) {
        model.operations.cancel(channel);
      }
      model.resetHistory();
      model.data.detail = { tag: "idle" };
      model.data.itemAttempt = { tag: "idle" };
      publish();
    }
  }
  function historyCooling() {
    return (
      (model.data.history.tag === "failed" && Date.now() < model.data.history.retryAt) ||
      (model.data.historyMore.tag === "failed" && Date.now() < model.data.historyMore.retryAt)
    );
  }
  function readableScope(append = false) {
    // Keep the failed page intact until its server cooldown expires.
    if (historyCooling() || (append && model.data.historyMore.tag === "loading")) return null;
    return authorize();
  }
  async function readHistory(
    scope: WorkspaceScopeOwner,
    starts: (string | undefined)[],
    filters = model.data.historyFilters,
    append = false,
  ) {
    const owner = model.operations.begin("history", scope);
    const prior =
      append && model.data.history.tag === "ready" ? model.data.history.data.transactions : [];
    model.data.historyMore = { tag: append ? "loading" : "idle" };
    if (!append) model.data.history = { tag: "loading" };
    publish();
    try {
      const result = await listTransactions(
        session.request,
        owner.ledgerId,
        owner.controller.signal,
        starts.at(-1),
        navigation === "/" ? {} : filters,
      );
      if (!current(owner, "history") || filters !== model.data.historyFilters) return;
      model.pageStarts = starts;
      model.data.historyPage = starts.length - 1;
      const incoming = new Set(result.transactions.map((row) => row.id));
      model.data.history = {
        tag: "ready",
        data: {
          ...result,
          transactions: [...prior.filter((row) => !incoming.has(row.id)), ...result.transactions],
        },
      };
      model.data.historyMore = { tag: "idle" };
    } catch (error) {
      if (
        !current(owner, "history") ||
        filters !== model.data.historyFilters ||
        resourceFailure(error, true)
      )
        return;
      const failure = {
        tag: "failed" as const,
        error: transactionError(error),
        retryAt: retryAt(error),
      };
      if (append) model.data.historyMore = failure;
      else model.data.history = failure;
    }
    publish();
  }
  function loadHistory(cursor?: string) {
    const scope = readableScope();
    if (!scope) return Promise.resolve();
    model.resetHistory();
    return readHistory(scope, [cursor]);
  }
  function updateHistoryFilterDraft(draft: HistoryFilterDraft) {
    if (!authorize()) return;
    model.data.historyFilterDraft = { ...draft };
    model.data.historyFilterErrors = {};
    publish();
  }
  async function applyHistoryFilters(): Promise<boolean> {
    const scope = readableScope();
    if (!scope) return false;
    const result = validateHistoryFilters(model.data.historyFilterDraft);
    if (result.tag === "invalid") {
      model.data.historyFilterErrors = result.errors;
      publish();
      return false;
    }
    model.data.historyFilters = result.filters;
    model.data.historyFilterErrors = {};
    model.resetHistory();
    await readHistory(scope, [undefined]);
    return true;
  }
  async function clearHistoryFilters(): Promise<void> {
    const scope = readableScope();
    if (!scope) return;
    const cleared = empty();
    model.operations.cancel("merchants");
    model.data.historyMerchants = { tag: "idle" };
    model.data.historyMerchantLabels = {};
    model.data.historyFilterDraft = cleared.historyFilterDraft;
    model.data.historyFilters = cleared.historyFilters;
    model.data.historyFilterErrors = {};
    model.resetHistory();
    await readHistory(scope, [undefined]);
  }
  function restoreHistoryFilters(filters: HistoryFilters, invalid = false) {
    if (!readableScope()) return;
    const parsed = HistoryFiltersSchema.safeParse(filters);
    if (!parsed.success) return;
    model.data.historyFilters = Object.freeze(parsed.data);
    model.data.historyFilterDraft = historyFilterDraft(parsed.data);
    model.data.historyFilterErrors = invalid
      ? { merchant_q: "The URL filters are invalid. Review and apply filters again." }
      : {};
    model.resetHistory();
    publish();
  }
  function nextHistory() {
    if (model.data.history.tag === "ready" && model.data.history.data.next_cursor) {
      const scope = readableScope();
      if (scope)
        return readHistory(scope, [...model.pageStarts, model.data.history.data.next_cursor]);
      return Promise.resolve();
    }
  }
  function loadMoreHistory() {
    if (model.data.history.tag === "ready" && model.data.history.data.next_cursor) {
      const scope = readableScope(true);
      if (scope)
        return readHistory(
          scope,
          [...model.pageStarts, model.data.history.data.next_cursor],
          model.data.historyFilters,
          true,
        );
      return Promise.resolve();
    }
  }
  function previousHistory() {
    if (model.data.history.tag === "ready" && model.pageStarts.length > 1) {
      const scope = readableScope();
      if (scope) return readHistory(scope, model.pageStarts.slice(0, -1));
      return Promise.resolve();
    }
  }
  return {
    setNavigation,
    restoreHistoryFilters,
    loadHistory,
    loadMoreHistory,
    nextHistory,
    previousHistory,
    updateHistoryFilterDraft,
    applyHistoryFilters,
    clearHistoryFilters,
  };
}
