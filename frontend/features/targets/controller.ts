import { createExternalStore } from "../../lib/external-store";
import { createOperationTracker, type Operation } from "../../lib/operation-tracker";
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
  revision: number;
  targetId: string | null;
  kind: "read" | "write";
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
  const store = createExternalStore(closedTargetState);
  const { publish } = store;
  let connected = false;
  let navigation = "";
  let owner: ReadyScope | null = null;
  let revision = 0;
  const operations = createOperationTracker<"request", Attempt>();
  const cancel = () => operations.cancel("request");
  function purge() {
    cancel();
    revision += 1;
    owner = null;
    if (store.snapshot !== closedTargetState) publish(closedTargetState);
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
  function allowed(write = false): ReadyScope | null {
    const active = authorizedScope();
    if (!active || !owner || !sameOwner(active, owner)) {
      purge();
      return null;
    }
    return navigation === "/targets" && (!write || !store.snapshot.readOnly) ? owner : null;
  }
  function current(attempt: Operation<Attempt>): boolean {
    if (!allowed()) return false;
    // A write also belongs to its original draft revision and saved target.
    return (
      operations.current("request", attempt) &&
      sameKey(store.snapshot.applied, attempt.key) &&
      owner?.ledger.role === attempt.role &&
      (attempt.kind === "read" ||
        (attempt.revision === revision &&
          attempt.targetId === (store.snapshot.draft?.baseline?.id ?? null)))
    );
  }
  function begin(kind: Attempt["kind"], owner: ReadyScope): Operation<Attempt> | null {
    // Both callers pass the scope checked before any publication or await.
    if (!store.snapshot.applied) return null;
    return operations.begin("request", {
      epoch: owner.epoch,
      userId: owner.userId,
      ledgerId: owner.ledgerId,
      role: owner.ledger.role,
      key: { ...store.snapshot.applied },
      revision,
      targetId: store.snapshot.draft?.baseline?.id ?? null,
      kind,
    });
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
    // Honor bounded server backoff without automatically replaying a write.
    return error instanceof ApiFailure && error.status === 503
      ? Date.now() +
          Math.max(1, Math.min(30, Number.isFinite(error.retryAfter) ? error.retryAfter : 1)) * 1000
      : 0;
  }
  async function read(review = false): Promise<void> {
    const active = allowed();
    if (
      !active ||
      Date.now() < store.snapshot.retryAt ||
      store.snapshot.mutation.tag === "submitting"
    )
      return;
    const attempt = begin("read", active);
    if (!attempt) return;
    publish({ ...store.snapshot, resource: { tag: "loading" }, readbackReady: false });
    try {
      const result = await loadMonthlyTarget(
        auth.request,
        attempt.ledgerId,
        attempt.key,
        attempt.controller.signal,
      );
      if (!current(attempt)) return;
      const preserve =
        store.snapshot.dirty ||
        store.snapshot.submitted !== null ||
        store.snapshot.mutation.tag === "rejected";
      publish({
        ...store.snapshot,
        retryAt: 0,
        resource: { tag: "ready", data: result },
        draft: preserve ? store.snapshot.draft : draftFor(result.target),
        readbackReady: review && targetNeedsReview(store.snapshot),
      });
    } catch (error) {
      if (!current(attempt) || deny(error, attempt, true)) return;
      publish({
        ...store.snapshot,
        retryAt: cooldown(error),
        resource: { tag: "failed", error: targetError(error) },
        readbackReady: false,
      });
    } finally {
      attempt.controller.abort();
      operations.finish("request", attempt);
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
    if (navigation === "/targets" && store.snapshot.applied) void read();
  }
  async function applySelection(
    discardDraft = false,
  ): Promise<"applied" | "confirm_discard" | "invalid" | "blocked"> {
    if (
      !allowed() ||
      store.snapshot.mutation.tag === "submitting" ||
      Date.now() < store.snapshot.retryAt
    )
      return "blocked";
    const month = MonthStringSchema.safeParse(store.snapshot.selectionDraft.month);
    const currency = TargetCurrencySchema.safeParse(store.snapshot.selectionDraft.currency);
    const errors: TargetState["selectionErrors"] = {};
    if (!month.success) errors.month = "Enter a valid month using YYYY-MM (0001–9999).";
    if (!currency.success)
      errors.currency = "Enter a three-letter uppercase currency code (excluding XTS and XXX).";
    if (!month.success || !currency.success) {
      publish({ ...store.snapshot, selectionErrors: errors });
      return "invalid";
    }
    const key = { month: month.data, currency: currency.data };
    if (
      !sameKey(store.snapshot.applied, key) &&
      (store.snapshot.dirty || targetNeedsReview(store.snapshot)) &&
      !discardDraft
    )
      return "confirm_discard";
    if (
      sameKey(store.snapshot.applied, key) &&
      (store.snapshot.dirty || targetNeedsReview(store.snapshot))
    )
      return "applied";
    cancel();
    revision += 1;
    publish({
      ...store.snapshot,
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
    const active = allowed(true);
    if (
      !active ||
      store.snapshot.mutation.tag === "submitting" ||
      targetNeedsReview(store.snapshot) ||
      Date.now() < store.snapshot.retryAt ||
      !store.snapshot.draft ||
      store.snapshot.resource.tag !== "ready"
    )
      return;
    const draft = store.snapshot.draft;
    if (intent === "clear" && !draft.baseline) return;
    const amount = TargetAmountInputSchema.safeParse(draft.amount);
    const notes = TargetNotesSchema.safeParse(draft.notes);
    if (intent !== "clear" && (!amount.success || !notes.success)) {
      publish({
        ...store.snapshot,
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
      publish({ ...store.snapshot, draft: draftFor(draft.baseline), dirty: false, mutation: idle });
      return;
    }
    const attempt = begin("write", active);
    if (!attempt) return;
    publish({
      ...store.snapshot,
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
        ...store.snapshot,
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
        ...store.snapshot,
        submitted: needsReadback ? store.snapshot.submitted : null,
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
      operations.finish("request", attempt);
    }
  }
  function setNavigation(path: string) {
    if (path === navigation) return;
    navigation = path;
    if (path !== "/targets") {
      const mutation: TargetMutation =
        store.snapshot.mutation.tag === "submitting"
          ? {
              ...store.snapshot.mutation,
              tag: "uncertain",
              error:
                "The request may still finish. Check the saved reference before another action.",
            }
          : store.snapshot.mutation;
      cancel();
      if (store.snapshot.tag === "ready")
        publish({ ...store.snapshot, mutation, resource: { tag: "idle" }, readbackReady: false });
    } else if (connected) {
      reconcile();
      if (!operations.has("request") && !store.snapshot.dirty && !targetNeedsReview(store.snapshot))
        void read();
    }
  }
  return {
    getSnapshot: store.getSnapshot,
    subscribe: store.subscribe,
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
      if (allowed() && store.snapshot.mutation.tag !== "submitting")
        publish({
          ...store.snapshot,
          selectionDraft: { ...store.snapshot.selectionDraft, [key]: raw },
          selectionErrors: {},
        });
    },
    updateDraft: (field: "amount" | "notes", raw: string) => {
      if (
        !allowed(true) ||
        !store.snapshot.draft ||
        store.snapshot.mutation.tag === "submitting" ||
        store.snapshot.mutation.tag === "uncertain"
      )
        return;
      revision += 1;
      const draft = { ...store.snapshot.draft, [field]: raw };
      publish({ ...store.snapshot, draft, dirty: isDirty(draft) });
    },
    save: () => mutate(store.snapshot.draft?.baseline ? "update" : "create"),
    clear: () => mutate("clear"),
    refresh: () => read(),
    checkSaved: () => (targetNeedsReview(store.snapshot) ? read(true) : Promise.resolve()),
    resumeReviewedDraft: (): boolean => {
      if (
        !allowed(true) ||
        !targetNeedsReview(store.snapshot) ||
        !store.snapshot.readbackReady ||
        store.snapshot.resource.tag !== "ready" ||
        !store.snapshot.submitted
      )
        return false;
      revision += 1;
      const draft = {
        ...(store.snapshot.draft ?? store.snapshot.submitted),
        baseline: store.snapshot.resource.data.target,
      };
      publish({
        ...store.snapshot,
        draft,
        dirty: isDirty(draft),
        mutation: idle,
        readbackReady: false,
      });
      return true;
    },
    discardDraft: () => {
      if (!allowed() || store.snapshot.mutation.tag === "submitting") return;
      cancel();
      revision += 1;
      publish({
        ...store.snapshot,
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
