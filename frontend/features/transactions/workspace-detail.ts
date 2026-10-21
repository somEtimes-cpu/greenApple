import type { WorkspaceModel, WorkspaceScopeOwner } from "./workspace-state";
import type { WorkspaceSession } from "./workspace-session";
import { ApiFailure } from "../../lib/api";
import { getTransaction, voidTransaction, transactionError, isDefiniteRejection } from "./api";
import type { TransactionDetail } from "./contracts";

export function createWorkspaceDetail(model: WorkspaceModel, session: WorkspaceSession) {
  const { authorize, current, resourceFailure, retryAt, publish } = session;
  function closeDetail() {
    model.navigationRevision += 1;
    for (const channel of ["detail", "void"] as const) {
      model.operations.cancel(channel);
    }
    if (model.data.voidAttempt.tag === "submitting")
      model.data.voidAttempt = { ...model.data.voidAttempt, tag: "uncertain" };
    model.data.detail = { tag: "idle" };
    publish();
  }
  function loadDetail(id: string) {
    const scope = authorize();
    return scope ? readDetail(id, scope) : Promise.resolve();
  }
  async function readDetail(id: string, scope: WorkspaceScopeOwner) {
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
  return { closeDetail, loadDetail, voidDetail, readDetail };
}
