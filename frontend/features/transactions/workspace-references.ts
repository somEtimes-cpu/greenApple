import { selectedHistoryIds } from "./history-filters";
import type { WorkspaceModel } from "./workspace-state";
import type { WorkspaceSession } from "./workspace-session";
import { listCategories, listPaymentMethods, listMerchants } from "./api";

export function createWorkspaceReferences(model: WorkspaceModel, session: WorkspaceSession) {
  const { begin, current, resourceFailure, retryAt, publish } = session;
  async function refreshCategories() {
    if (
      model.data.refs.categories.tag === "failed" &&
      Date.now() < (model.data.refs.categories.retryAt ?? 0)
    )
      return;
    const owner = begin("categories");
    if (!owner) return;
    model.data.refs = { ...model.data.refs, categories: { tag: "loading" } };
    publish();
    try {
      const result = await listCategories(session.request, owner.ledgerId, owner.controller.signal);
      if (!current(owner, "categories")) return;
      model.data.refs = {
        ...model.data.refs,
        categories: { tag: "ready", data: result.categories },
      };
      model.data.historyCategoryLabels = {
        ...model.data.historyCategoryLabels,
        ...Object.fromEntries(
          result.categories.map((category) => [
            category.id.toLowerCase(),
            `${category.name}${category.is_active ? "" : ", Inactive"}`,
          ]),
        ),
      };
    } catch (error) {
      if (!current(owner, "categories") || resourceFailure(error, true)) return;
      model.data.refs = {
        ...model.data.refs,
        categories: { tag: "failed", retryAt: retryAt(error) },
      };
    }
    publish();
  }
  async function refreshMethods() {
    if (
      model.data.refs.methods.tag === "failed" &&
      Date.now() < (model.data.refs.methods.retryAt ?? 0)
    )
      return;
    const owner = begin("methods");
    if (!owner) return;
    model.data.refs = { ...model.data.refs, methods: { tag: "loading" } };
    publish();
    try {
      const result = await listPaymentMethods(
        session.request,
        owner.ledgerId,
        owner.controller.signal,
      );
      if (!current(owner, "methods")) return;
      model.data.refs = {
        ...model.data.refs,
        methods: { tag: "ready", data: result.payment_methods },
      };
    } catch (error) {
      if (!current(owner, "methods") || resourceFailure(error, true)) return;
      model.data.refs = { ...model.data.refs, methods: { tag: "failed", retryAt: retryAt(error) } };
    }
    publish();
  }
  async function searchHistoryMerchants(q: string) {
    if (
      model.data.historyMerchants.tag === "failed" &&
      Date.now() < model.data.historyMerchants.retryAt
    )
      return;
    const owner = begin("merchants");
    if (!owner) return;
    model.data.historyMerchants = { tag: "loading" };
    publish();
    try {
      const result = await listMerchants(
        session.request,
        owner.ledgerId,
        q,
        owner.controller.signal,
      );
      if (!current(owner, "merchants")) return;
      model.data.historyMerchants = { tag: "ready", data: result };
      model.data.historyMerchantLabels = {
        ...Object.fromEntries(
          [
            ...selectedHistoryIds(model.data.historyFilterDraft.merchant_id),
            ...selectedHistoryIds(model.data.historyFilters.merchant_id),
          ]
            .filter((id) => model.data.historyMerchantLabels[id] !== undefined)
            .map((id) => [id, model.data.historyMerchantLabels[id]]),
        ),
        ...Object.fromEntries(
          result.items.map((merchant) => [merchant.id.toLowerCase(), merchant.name]),
        ),
      };
    } catch (error) {
      if (!current(owner, "merchants") || resourceFailure(error, true)) return;
      model.data.historyMerchants = {
        tag: "failed",
        error: "Merchants could not be loaded. Try another search.",
        retryAt: retryAt(error),
      };
    }
    publish();
  }
  function cancelHistoryMerchants() {
    model.operations.cancel("merchants");
    if (model.data.historyMerchants.tag === "loading") {
      model.data.historyMerchants = { tag: "idle" };
      publish();
    }
  }
  return { refreshCategories, refreshMethods, searchHistoryMerchants, cancelHistoryMerchants };
}
