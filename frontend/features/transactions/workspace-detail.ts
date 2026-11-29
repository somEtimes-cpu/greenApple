import type { ItemAction, WorkspaceModel, WorkspaceScopeOwner } from "./workspace-state";
import type { WorkspaceSession } from "./workspace-session";
import { ApiFailure } from "../../lib/api";
import {
  deleteTransactionItem,
  getTransaction,
  patchTransactionItem,
  voidTransaction,
  transactionError,
  isDefiniteRejection,
} from "./api";
import type { TransactionDetail } from "./contracts";

export function createWorkspaceDetail(model: WorkspaceModel, session: WorkspaceSession) {
  const { authorize, current, resourceFailure, retryAt, publish } = session;
  function closeDetail() {
    model.navigationRevision += 1;
    for (const channel of ["detail", "void", "item"] as const) {
      model.operations.cancel(channel);
    }
    if (model.data.voidAttempt.tag === "submitting")
      model.data.voidAttempt = { ...model.data.voidAttempt, tag: "uncertain" };
    model.data.detail = { tag: "idle" };
    model.data.itemAttempt = { tag: "idle" };
    publish();
  }
  function loadDetail(id: string) {
    const scope = authorize();
    return scope ? readDetail(id, scope) : Promise.resolve();
  }
  async function readDetail(id: string, scope: WorkspaceScopeOwner) {
    if (model.data.itemAttempt.tag === "submitting") return;
    if (model.data.detail.tag === "failed" && Date.now() < model.data.detail.retryAt) return;
    const owner = model.operations.begin("detail", scope);
    model.data.detail = { tag: "loading" };
    publish();
    try {
      const result = await getTransaction(
        session.request,
        owner.ledgerId,
        id,
        owner.controller.signal,
      );
      if (!current(owner, "detail")) return;
      model.data.detail = { tag: "ready", data: result };
      model.data.itemAttempt = { tag: "idle" };
      if (
        model.data.voidAttempt.transactionId === id &&
        model.data.voidAttempt.tag !== "submitting"
      )
        model.data.voidAttempt = { tag: "idle" };
      if (model.data.save.tag === "uncertain" && model.data.draft?.baseline?.id === id)
        model.data.save = { ...model.data.save, reviewed: true };
    } catch (error) {
      if (!current(owner, "detail") || resourceFailure(error)) return;
      model.data.detail = {
        tag: "failed",
        error: transactionError(error),
        retryAt: retryAt(error),
        retryable: !(error instanceof ApiFailure && (error.status === 403 || error.status === 404)),
      };
    }
    publish();
  }
  async function voidDetail(id: string, expectedDetail?: TransactionDetail) {
    if (
      expectedDetail &&
      (model.data.detail.tag !== "ready" || model.data.detail.data !== expectedDetail)
    )
      return;
    const scope = authorize(true);
    if (
      !scope ||
      model.data.detail.tag !== "ready" ||
      model.data.detail.data.id !== id ||
      model.data.detail.data.status !== "confirmed" ||
      model.data.voidAttempt.tag === "submitting" ||
      model.data.itemAttempt.tag === "submitting" ||
      (model.data.voidAttempt.tag === "uncertain" && model.data.voidAttempt.transactionId === id)
    )
      return;
    const owner = model.operations.begin("void", scope);
    const intent = model.navigationRevision;
    model.data.voidAttempt = { tag: "submitting", transactionId: id };
    publish();
    try {
      const result = await voidTransaction(
        session.request,
        owner.ledgerId,
        id,
        owner.controller.signal,
      );
      if (!current(owner, "void") || intent !== model.navigationRevision) return;
      if (model.data.detail.tag === "ready" && model.data.detail.data.id === id)
        model.data.detail = { tag: "ready", data: result };
      model.data.voidAttempt = { tag: "idle" };
      model.resetHistory();
    } catch (error) {
      if (!current(owner, "void") || intent !== model.navigationRevision) return;
      model.data.voidAttempt = {
        tag: isDefiniteRejection(error) ? "rejected" : "uncertain",
        transactionId: id,
        error: transactionError(error),
      };
      if (resourceFailure(error)) return;
    }
    publish();
  }
  /** Saves a category (`categoryId` given) or removes the item (`null` change). */
  async function changeItem(
    transactionId: string,
    itemId: string,
    change: { categoryId: string | null } | null,
  ) {
    const action: ItemAction = change ? "save" : "remove";
    const scope = authorize(true);
    const resource = model.data.detail;
    if (
      !scope ||
      resource.tag !== "ready" ||
      resource.data.id !== transactionId ||
      resource.data.status !== "confirmed" ||
      model.data.itemAttempt.tag === "submitting" ||
      model.data.itemAttempt.tag === "uncertain" ||
      model.data.voidAttempt.tag === "submitting"
    )
      return;
    const previous = resource.data;
    if (!previous.items.some((item) => item.id === itemId)) return;
    const owner = model.operations.begin("item", scope);
    const intent = model.navigationRevision;
    model.data.detail = {
      tag: "ready",
      data: {
        ...previous,
        items: change
          ? previous.items.map((item) =>
              item.id === itemId
                ? { ...item, category_id: change.categoryId, user_confirmed: true }
                : item,
            )
          : previous.items.filter((item) => item.id !== itemId),
      },
    };
    model.data.itemAttempt = { tag: "submitting", action };
    publish();
    try {
      const signal = owner.controller.signal;
      const result = change
        ? await patchTransactionItem(
            session.request,
            scope.ledgerId,
            transactionId,
            itemId,
            change.categoryId,
            signal,
          )
        : await deleteTransactionItem(
            session.request,
            scope.ledgerId,
            transactionId,
            itemId,
            signal,
          );
      if (!current(owner, "item") || intent !== model.navigationRevision) return;
      model.data.detail = { tag: "ready", data: result };
      model.data.itemAttempt = { tag: "succeeded", action };
    } catch (error) {
      if (!current(owner, "item") || intent !== model.navigationRevision) return;
      model.data.detail = { tag: "ready", data: previous };
      const definite =
        error instanceof ApiFailure &&
        error.kind === "http" &&
        [400, 403, 404, 409, 422].includes(error.status ?? 0);
      model.data.itemAttempt = {
        tag: definite && error.status !== 409 ? "rejected" : "uncertain",
        action,
        error: definite
          ? change
            ? "Couldn’t save the item. Check its category and the latest saved version."
            : "Couldn’t remove the item. Check the latest saved version."
          : `We couldn’t confirm the item was ${change ? "saved" : "removed"}. Check the latest saved version before editing again.`,
      };
      if (resourceFailure(error)) return;
      if (error instanceof ApiFailure && error.status === 404)
        model.data.detail = {
          tag: "failed",
          error: "This transaction or item is unavailable.",
          retryAt: 0,
        };
    } finally {
      model.operations.finish("item", owner);
    }
    publish();
  }
  function updateItem(transactionId: string, itemId: string, categoryId: string | null) {
    return changeItem(transactionId, itemId, { categoryId });
  }
  function removeItem(transactionId: string, itemId: string) {
    return changeItem(transactionId, itemId, null);
  }
  return { closeDetail, loadDetail, voidDetail, readDetail, updateItem, removeItem };
}
