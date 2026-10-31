import type { WorkspaceModel, WorkspaceScopeOwner } from "./workspace-state";
import type { WorkspaceSession } from "./workspace-session";
import { ApiFailure } from "../../lib/api";
import { createTransaction, patchTransaction, transactionError, isDefiniteRejection } from "./api";
import type { TransactionDetail } from "./contracts";
import {
  editDraft,
  newDraft,
  serializeCreate,
  serializePatch,
  type Draft,
  type DraftErrors,
} from "./draft";
import { parseDraftMoney } from "./money";

export function createWorkspaceDraft(
  model: WorkspaceModel,
  session: WorkspaceSession,
  readDetail: (id: string, scope: WorkspaceScopeOwner) => Promise<void>,
) {
  const { authorize, current, resourceFailure, publish } = session;
  function draftVoided() {
    return (
      model.data.draft?.baseline &&
      model.data.detail.tag === "ready" &&
      model.data.detail.data.id === model.data.draft.baseline.id &&
      model.data.detail.data.status === "voided"
    );
  }
  function beginCreate(discard = false): boolean {
    if (!authorize(true)) return false;
    if (model.data.draft) {
      if (model.data.draft.baseline === null) return true;
      if (!discard) return false;
    }
    model.operations.cancel("save");
    model.draftRevision += 1;
    model.data.draft = newDraft(model.data.ledger!);
    model.data.save = { tag: "editing" };
    publish();
    return true;
  }
  function updateDraft(draft: Draft) {
    if (
      !authorize(true) ||
      model.data.save.tag === "submitting" ||
      model.data.save.code === "transaction_voided" ||
      draftVoided() ||
      !model.data.draft
    )
      return;
    model.draftRevision += 1;
    model.data.draft = draft;
    if (model.data.save.tag !== "uncertain") model.data.save = { tag: "editing" };
    publish();
  }
  function discardDraft() {
    model.operations.cancel("save");
    model.draftRevision += 1;
    model.data.draft = null;
    model.data.save = { tag: "editing" };
    publish();
  }
  async function beginEdit(id: string, discard = false): Promise<boolean> {
    const scope = authorize(true);
    if (!scope || (model.data.draft && !discard) || model.data.itemAttempt.tag === "submitting")
      return false;
    const version = model.draftRevision;
    const intent = model.navigationRevision;
    await readDetail(id, scope);
    if (
      version !== model.draftRevision ||
      scope.epoch !== session.epoch ||
      intent !== model.navigationRevision ||
      !authorize(true) ||
      model.data.detail.tag !== "ready" ||
      model.data.detail.data.id !== id ||
      model.data.detail.data.status === "voided"
    )
      return false;
    const draft = editDraft(model.data.detail.data);
    const amount = parseDraftMoney(draft.fields.amount);
    const row = draft.rows[0];
    const category =
      model.data.refs.categories.tag === "ready" &&
      model.data.refs.categories.data.find((item) => item.id === row?.category_id);
    if (
      draft.rows.length === 1 &&
      category &&
      category.is_active &&
      (category.direction_scope === "both" ||
        category.direction_scope === draft.fields.direction) &&
      amount.tag === "valid" &&
      amount.units > BigInt("0") &&
      row.amount === amount.canonical
    )
      draft.mode = "single";
    model.draftRevision += 1;
    model.data.draft = draft;
    model.data.save = { tag: "editing" };
    publish();
    return true;
  }
  async function saveDraft(
    confirmedResend = false,
    expectedDraft?: Draft,
  ): Promise<{ detail: TransactionDetail; navigate: boolean } | null> {
    if (expectedDraft && model.data.draft !== expectedDraft) return null;
    const scope = authorize(true);
    if (
      !scope ||
      !model.data.draft ||
      model.data.save.tag === "submitting" ||
      model.data.save.code === "transaction_voided" ||
      draftVoided() ||
      (model.data.save.tag === "uncertain" &&
        (!confirmedResend || (model.data.draft.baseline && !model.data.save.reviewed)))
    )
      return null;
    const draft = model.data.draft;
    const result = draft.baseline
      ? serializePatch(draft, model.data.refs)
      : serializeCreate(draft, model.data.refs);
    if (result.tag !== "valid") {
      model.data.save =
        result.tag === "invalid"
          ? { tag: "editing", errors: result.errors }
          : { tag: "editing", error: "No changes to save." };
      publish();
      return null;
    }
    const owner = model.operations.begin("save", scope);
    const version = model.draftRevision;
    const intent = model.navigationRevision;
    model.data.save = { tag: "submitting", submitted: draft };
    publish();
    try {
      const saved = draft.baseline
        ? await patchTransaction(
            session.request,
            owner.ledgerId,
            draft.baseline.id,
            result.json,
            owner.controller.signal,
          )
        : await createTransaction(
            session.request,
            owner.ledgerId,
            result.json,
            owner.controller.signal,
          );
      if (!current(owner, "save") || version !== model.draftRevision || model.data.draft !== draft)
        return null;
      const navigate = intent === model.navigationRevision;
      model.data.draft = null;
      model.draftRevision += 1;
      model.resetHistory();
      model.data.save = { tag: navigate ? "succeeded" : "editing" };
      if (navigate) model.data.detail = { tag: "ready", data: saved };
      publish();
      return {
        detail: saved,
        // Navigation can change after save resolves but before its caller resumes.
        get navigate() {
          return current(owner, "save") && intent === model.navigationRevision;
        },
      };
    } catch (error) {
      if (!current(owner, "save") || version !== model.draftRevision || model.data.draft !== draft)
        return null;
      const definite = isDefiniteRejection(error);
      const code = error instanceof ApiFailure ? error.code : undefined;
      const errors: DraftErrors | undefined =
        code === "allocation_total_mismatch"
          ? { allocations: "balance" }
          : code === "allocation_category_ineligible" || code === "allocation_state_conflict"
            ? { allocations: "category" }
            : code === "payment_method_ineligible"
              ? { payment_method_id: "method" }
              : undefined;
      model.data.save = {
        tag: definite ? "rejected" : "uncertain",
        error: transactionError(error),
        submitted: draft,
        errors,
        code,
      };
      if (resourceFailure(error)) return null;
      publish();
      return null;
    }
  }
  return { beginCreate, beginEdit, updateDraft, discardDraft, saveDraft };
}
