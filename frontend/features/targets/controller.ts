import type { useAuth } from "../../app/auth-provider";
import { ApiFailure } from "../../lib/api";
import { MonthStringSchema, monthForLedger } from "../reports/contracts";
import type {
  WorkspaceScope,
  WorkspaceScopeOwner,
  WorkspaceScopeSource,
} from "../transactions/workspace";
import {
  clearMonthlyTarget,
  createMonthlyTarget,
  isDefiniteTargetRejection,
  loadMonthlyTarget,
  patchMonthlyTarget,
  targetError,
} from "./api";
import {
  TargetAmountInputSchema,
  TargetCurrencySchema,
  TargetNotesSchema,
  type MonthlyTarget,
  type TargetKey,
  type TargetSelection,
} from "./contracts";

export type TargetAuth = Pick<ReturnType<typeof useAuth>, "getSnapshot" | "request">;
export type TargetDraft = { baseline: MonthlyTarget | null; amount: string; notes: string };
export type TargetResource =
  | { tag: "idle" | "loading" }
  | { tag: "ready"; data: TargetSelection }
  | { tag: "failed"; error: string };
export type TargetMutation = {
  tag: "idle" | "submitting" | "rejected" | "uncertain";
  intent: "create" | "update" | "clear" | null;
  error: string | null;
};
export type TargetState = {
  tag: "closed" | "ready";
  selectionDraft: { month: string; currency: string };
  applied: TargetKey | null;
  selectionErrors: Partial<Record<"month" | "currency", string>>;
  resource: TargetResource;
  draft: TargetDraft | null;
  dirty: boolean;
  submitted: TargetDraft | null;
  mutation: TargetMutation;
  retryAt: number;
  readOnly: boolean;
  readbackReady: boolean;
};
const idle: TargetMutation = { tag: "idle", intent: null, error: null };
export const closedTargetState: TargetState = {
  tag: "closed",
  selectionDraft: { month: "", currency: "" },
  applied: null,
  selectionErrors: {},
  resource: { tag: "idle" },
  draft: null,
  dirty: false,
  submitted: null,
  mutation: idle,
  retryAt: 0,
  readOnly: true,
  readbackReady: false,
};
type ReadyScope = Extract<WorkspaceScope, { tag: "ready" }>;
type Attempt = WorkspaceScopeOwner & {
  role: ReadyScope["ledger"]["role"];
  key: TargetKey;
  sequence: number;
  revision: number;
  targetId: string | null;
  kind: "read" | "write";
  controller: AbortController;
};
const sameKey = (left: TargetKey | null, right: TargetKey | null) =>
  left !== null && right !== null && left.month === right.month && left.currency === right.currency;
const sameOwner = (left: ReadyScope, right: ReadyScope) =>
  left.epoch === right.epoch &&
  left.userId === right.userId &&
  left.ledgerId === right.ledgerId &&
  left.ledger.role === right.ledger.role;
const draftFor = (target: MonthlyTarget | null): TargetDraft => ({
  baseline: target,
  amount: target?.target_amount ?? "",
  notes: target?.notes ?? "",
});
const isDirty = (draft: TargetDraft) =>
  draft.amount !== (draft.baseline?.target_amount ?? "") ||
  draft.notes !== (draft.baseline?.notes ?? "");
export const targetNeedsReview = (state: TargetState) =>
  state.mutation.tag === "uncertain" ||
  (state.mutation.tag === "rejected" && state.submitted !== null);

export function createMonthlyTargetController(auth: TargetAuth, scope: WorkspaceScopeSource) {
  let state = closedTargetState;
  let connected = false;
  let navigation = "";
  let owner: ReadyScope | null = null;
  let sequence = 0;
  let revision = 0;
  let operation: Attempt | null = null;
  const listeners = new Set<() => void>();
  function publish(next: TargetState) {
    state = next;
    for (const listener of listeners) listener();
  }
  function cancel() {
    sequence += 1;
    operation?.controller.abort();
    operation = null;
  }
  function purge() {
    cancel();
    revision += 1;
    owner = null;
    if (state !== closedTargetState) publish(closedTargetState);
  }
  function authorizedScope(): ReadyScope | null {
    if (!connected) return null;
    const active = scope.getSnapshot();
    const identity = auth.getSnapshot();
    if (
      active.tag !== "ready" ||
      identity.tag !== "authenticated" ||
      identity.me.user.id !== active.userId
    )
      return null;
    const membership = identity.me.ledgers.find((ledger) => ledger.id === active.ledgerId);
    return membership?.role === active.ledger.role ? active : null;
  }
  function allowed(write = false): boolean {
    const active = authorizedScope();
    if (!active || !owner || !sameOwner(active, owner)) {
      purge();
      return false;
    }
    return navigation === "/targets" && (!write || !state.readOnly);
  }
  function current(attempt: Attempt): boolean {
    if (!allowed()) return false;
    return (
      operation === attempt &&
      sequence === attempt.sequence &&
      !attempt.controller.signal.aborted &&
      sameKey(state.applied, attempt.key) &&
      owner?.ledger.role === attempt.role &&
      (attempt.kind === "read" ||
        (attempt.revision === revision && attempt.targetId === (state.draft?.baseline?.id ?? null)))
    );
  }
  function begin(kind: Attempt["kind"]): Attempt | null {
    if (!allowed() || !owner || !state.applied) return null;
    cancel();
    const attempt: Attempt = {
      epoch: owner.epoch,
      userId: owner.userId,
      ledgerId: owner.ledgerId,
      role: owner.ledger.role,
      key: { ...state.applied },
      sequence,
      revision,
      targetId: state.draft?.baseline?.id ?? null,
      kind,
      controller: new AbortController(),
    };
    operation = attempt;
    return attempt;
  }
  function deny(error: unknown, attempt: Attempt, collection: boolean): boolean {
    if (!(error instanceof ApiFailure)) return false;
    const reason =
      error.kind === "unauthenticated" || error.status === 401
        ? "authentication"
        : error.status === 403
          ? "permission"
          : error.status === 404 && collection
            ? "missing"
            : null;
    if (!reason) return false;
    scope.reject(attempt, reason);
    purge();
    return true;
  }
  function cooldown(error: unknown): number {
    return error instanceof ApiFailure && error.status === 503
      ? Date.now() +
          Math.max(1, Math.min(30, Number.isFinite(error.retryAfter) ? error.retryAfter : 1)) * 1000
      : 0;
  }
  async function read(review = false): Promise<void> {
    if (!allowed() || Date.now() < state.retryAt || state.mutation.tag === "submitting") return;
    const attempt = begin("read");
    if (!attempt) return;
    publish({ ...state, resource: { tag: "loading" }, readbackReady: false });
    try {
      const result = await loadMonthlyTarget(
        auth.request,
        attempt.ledgerId,
        attempt.key,
        attempt.controller.signal,
      );
      if (!current(attempt)) return;
      const preserve = state.dirty || state.submitted !== null || state.mutation.tag === "rejected";
      publish({
        ...state,
        retryAt: 0,
        resource: { tag: "ready", data: result },
        draft: preserve ? state.draft : draftFor(result.target),
        readbackReady: review && targetNeedsReview(state),
      });
    } catch (error) {
      if (!current(attempt) || deny(error, attempt, true)) return;
      publish({
        ...state,
        retryAt: cooldown(error),
        resource: { tag: "failed", error: targetError(error) },
        readbackReady: false,
      });
    } finally {
      attempt.controller.abort();
      if (operation === attempt) operation = null;
    }
  }
  function reconcile() {
    const active = authorizedScope();
    if (!active) {
      purge();
      return;
    }
    if (owner && sameOwner(owner, active)) return;
    purge();
    owner = active;
    let month = "";
    try {
      month = monthForLedger(new Date(), active.ledger.timezone);
    } catch {
      /* Explicit selection remains available without a fallback. */
    }
    const currency = TargetCurrencySchema.safeParse(active.ledger.base_currency);
    const errors: TargetState["selectionErrors"] = {};
    if (!month) errors.month = "The ledger timezone is unavailable. Enter a month.";
    if (!currency.success)
      errors.currency = "The ledger currency is unavailable. Enter a currency.";
    publish({
      ...closedTargetState,
      tag: "ready",
      selectionDraft: { month, currency: currency.success ? currency.data : "" },
      applied: month && currency.success ? { month, currency: currency.data } : null,
      selectionErrors: errors,
      readOnly: active.ledger.role === "viewer",
    });
    if (navigation === "/targets" && state.applied) void read();
  }
  async function applySelection(
    discardDraft = false,
  ): Promise<"applied" | "confirm_discard" | "invalid" | "blocked"> {
    if (!allowed() || state.mutation.tag === "submitting" || Date.now() < state.retryAt)
      return "blocked";
    const month = MonthStringSchema.safeParse(state.selectionDraft.month);
    const currency = TargetCurrencySchema.safeParse(state.selectionDraft.currency);
    const errors: TargetState["selectionErrors"] = {};
    if (!month.success) errors.month = "Enter a valid month using YYYY-MM (0001–9999).";
    if (!currency.success)
      errors.currency = "Enter a three-letter uppercase currency code (excluding XTS and XXX).";
    if (!month.success || !currency.success) {
      publish({ ...state, selectionErrors: errors });
      return "invalid";
    }
    const key = { month: month.data, currency: currency.data };
    if (!sameKey(state.applied, key) && (state.dirty || targetNeedsReview(state)) && !discardDraft)
      return "confirm_discard";
    if (sameKey(state.applied, key) && (state.dirty || targetNeedsReview(state))) return "applied";
    cancel();
    revision += 1;
    publish({
      ...state,
      applied: key,
      selectionErrors: {},
      draft: null,
      submitted: null,
      dirty: false,
      mutation: idle,
      readbackReady: false,
      resource: { tag: "idle" },
    });
    await read();
    return "applied";
  }
  async function mutate(intent: "create" | "update" | "clear"): Promise<void> {
    if (
      !allowed(true) ||
      state.mutation.tag === "submitting" ||
      targetNeedsReview(state) ||
      Date.now() < state.retryAt ||
      !state.draft ||
      state.resource.tag !== "ready"
    )
      return;
    const draft = state.draft;
    if (intent === "clear" && !draft.baseline) return;
    const amount = TargetAmountInputSchema.safeParse(draft.amount);
    const notes = TargetNotesSchema.safeParse(draft.notes);
    if (intent !== "clear" && (!amount.success || !notes.success)) {
      publish({
        ...state,
        submitted: null,
        mutation: { tag: "rejected", intent, error: "Review the amount and note before saving." },
      });
      return;
    }
    const json: { target_amount?: string; notes?: string | null } = {};
    if (amount.success && draft.amount !== draft.baseline?.target_amount)
      json.target_amount = amount.data;
    if (notes.success && notes.data !== draft.baseline?.notes) json.notes = notes.data;
    if (intent === "update" && Object.keys(json).length === 0) {
      publish({ ...state, draft: draftFor(draft.baseline), dirty: false, mutation: idle });
      return;
    }
    const attempt = begin("write");
    if (!attempt) return;
    publish({
      ...state,
      submitted: { ...draft },
      readbackReady: false,
      mutation: { tag: "submitting", intent, error: null },
    });
    try {
      let target: MonthlyTarget | null;
      if (intent === "clear") {
        await clearMonthlyTarget(
          auth.request,
          attempt.ledgerId,
          draft.baseline!.id,
          attempt.controller.signal,
        );
        target = null;
      } else if (intent === "update") {
        target = await patchMonthlyTarget(
          auth.request,
          attempt.ledgerId,
          draft.baseline!,
          json,
          attempt.controller.signal,
        );
      } else {
        target = await createMonthlyTarget(
          auth.request,
          attempt.ledgerId,
          { ...attempt.key, target_amount: draft.amount, notes: notes.success ? notes.data : null },
          attempt.controller.signal,
        );
      }
      if (!current(attempt)) return;
      revision += 1;
      publish({
        ...state,
        resource: { tag: "ready", data: { ...attempt.key, target } },
        draft: draftFor(target),
        dirty: false,
        submitted: null,
        mutation: idle,
        retryAt: 0,
        readbackReady: false,
      });
    } catch (error) {
      if (!current(attempt) || deny(error, attempt, intent === "create")) return;
      const definite = isDefiniteTargetRejection(error);
      const needsReadback =
        !definite ||
        (error instanceof ApiFailure &&
          (error.status === 404 || error.code === "monthly_target_conflict"));
      publish({
        ...state,
        submitted: needsReadback ? state.submitted : null,
        retryAt: cooldown(error),
        readbackReady: false,
        mutation: {
          tag: definite ? "rejected" : "uncertain",
          intent,
          error: definite
            ? targetError(error)
            : "The save or clear outcome is unknown. Check the saved reference before deciding on another action.",
        },
      });
    } finally {
      attempt.controller.abort();
      if (operation === attempt) operation = null;
    }
  }
  function setNavigation(path: string) {
    if (path === navigation) return;
    navigation = path;
    if (path !== "/targets") {
      const mutation: TargetMutation =
        state.mutation.tag === "submitting"
          ? {
              ...state.mutation,
              tag: "uncertain",
              error:
                "The request may still finish. Check the saved reference before another action.",
            }
          : state.mutation;
      cancel();
      if (state.tag === "ready")
        publish({ ...state, mutation, resource: { tag: "idle" }, readbackReady: false });
    } else if (connected) {
      reconcile();
      if (!operation && !state.dirty && !targetNeedsReview(state)) void read();
    }
  }
  return {
    getSnapshot: () => state,
    subscribe: (listener: () => void) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    connect: () => {
      connected = true;
      const unsubscribe = scope.subscribe(reconcile);
      reconcile();
      return () => {
        connected = false;
        unsubscribe();
        purge();
      };
    },
    setNavigation,
    applySelection,
    updateSelectionDraft: (key: "month" | "currency", raw: string) => {
      if (allowed() && state.mutation.tag !== "submitting")
        publish({
          ...state,
          selectionDraft: { ...state.selectionDraft, [key]: raw },
          selectionErrors: {},
        });
    },
    updateDraft: (field: "amount" | "notes", raw: string) => {
      if (
        !allowed(true) ||
        !state.draft ||
        state.mutation.tag === "submitting" ||
        state.mutation.tag === "uncertain"
      )
        return;
      revision += 1;
      const draft = { ...state.draft, [field]: raw };
      publish({ ...state, draft, dirty: isDirty(draft) });
    },
    save: () => mutate(state.draft?.baseline ? "update" : "create"),
    clear: () => mutate("clear"),
    refresh: () => read(),
    checkSaved: () => (targetNeedsReview(state) ? read(true) : Promise.resolve()),
    resumeReviewedDraft: (): boolean => {
      if (
        !allowed(true) ||
        !targetNeedsReview(state) ||
        !state.readbackReady ||
        state.resource.tag !== "ready" ||
        !state.submitted
      )
        return false;
      revision += 1;
      const draft = { ...(state.draft ?? state.submitted), baseline: state.resource.data.target };
      publish({ ...state, draft, dirty: isDirty(draft), mutation: idle, readbackReady: false });
      return true;
    },
    discardDraft: () => {
      if (!allowed() || state.mutation.tag === "submitting") return;
      cancel();
      revision += 1;
      publish({
        ...state,
        draft: null,
        dirty: false,
        submitted: null,
        mutation: idle,
        readbackReady: false,
        resource: { tag: "idle" },
      });
      void read();
    },
  };
}
