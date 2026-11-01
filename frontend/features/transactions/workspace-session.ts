import { ApiFailure } from "../../lib/api";
import type { AuthState } from "../../lib/auth/session";
import { createExternalStore } from "../../lib/external-store";
import type { Operation } from "../../lib/operation-tracker";
import { isDirty } from "./draft";
import {
  closedScope,
  empty,
  serverState,
  type Channel,
  type WorkspaceAuth,
  type WorkspaceModel,
  type WorkspaceScope,
  type WorkspaceScopeOwner,
  type WorkspaceScopeSource,
} from "./workspace-state";

export function createWorkspaceSession(
  auth: WorkspaceAuth,
  model: WorkspaceModel,
  refreshReferences: () => void,
) {
  let alive = false;
  let active = false;
  let resourceLocked = false;
  let verificationSeen = false;
  let user: string | null = null;
  let epoch = 0;
  const store = createExternalStore(serverState);
  const scope = createExternalStore(closedScope);
  function publish() {
    store.snapshot =
      active && !resourceLocked
        ? { ...model.data, tag: "ready" }
        : empty(user || resourceLocked ? "locked" : "neutral");
    const owner = authorize();
    const nextScope: WorkspaceScope = owner
      ? { ...owner, tag: "ready", ledger: model.data.ledger! }
      : closedScope;
    if (
      nextScope.tag !== scope.snapshot.tag ||
      (nextScope.tag === "ready" &&
        scope.snapshot.tag === "ready" &&
        (nextScope.epoch !== scope.snapshot.epoch ||
          nextScope.userId !== scope.snapshot.userId ||
          nextScope.ledger !== scope.snapshot.ledger))
    ) {
      // Private consumers purge synchronously before React or other workspace observers.
      scope.publish(nextScope);
    }
    store.publish();
  }
  function invalidate() {
    // A new epoch rejects old session work even if the same user and ledger return.
    epoch += 1;
    model.operations.cancelAll();
  }
  function purge() {
    active = false;
    user = null;
    invalidate();
    model.draftRevision += 1;
    model.data = empty();
    model.pageStarts = [undefined];
    resourceLocked = false;
    verificationSeen = false;
    publish();
  }
  function lock(fromResource = false) {
    if (model.data.save.tag === "submitting")
      model.data.save = { ...model.data.save, tag: "uncertain" };
    if (model.data.voidAttempt.tag === "submitting")
      model.data.voidAttempt = { ...model.data.voidAttempt, tag: "uncertain" };
    active = false;
    resourceLocked ||= fromResource;
    invalidate();
    const cleared = empty();
    model.data = {
      ...model.data,
      refs: cleared.refs,
      historyFilterDraft: cleared.historyFilterDraft,
      historyFilters: cleared.historyFilters,
      historyFilterErrors: {},
      historyCategoryLabels: {},
      historyMerchantLabels: {},
      historyMerchants: { tag: "idle" },
      detail: { tag: "idle" },
      itemAttempt: { tag: "idle" },
    };
    model.resetHistory();
    publish();
  }
  function authorize(write = false): WorkspaceScopeOwner | null {
    const state = auth.getSnapshot();
    if (
      !alive ||
      !active ||
      resourceLocked ||
      state.tag !== "authenticated" ||
      state.me.user.id !== user ||
      !model.data.ledger
    )
      return null;
    const membership = state.me.ledgers.find((ledger) => ledger.id === model.data.ledger?.id);
    if (!membership || (write && (model.data.readOnly || membership.role === "viewer")))
      return null;
    return { epoch, userId: user, ledgerId: model.data.ledger.id };
  }
  function begin(channel: Channel) {
    const owner = authorize();
    return owner ? model.operations.begin(channel, owner) : null;
  }
  function current(owner: Operation<WorkspaceScopeOwner>, channel: Channel) {
    const active = authorize();
    // Recheck ownership after awaits; abort alone cannot prevent a late response.
    return (
      active !== null &&
      owner.epoch === active.epoch &&
      owner.userId === active.userId &&
      owner.ledgerId === active.ledgerId &&
      model.operations.current(channel, owner)
    );
  }
  function resourceFailure(error: unknown, collection = false) {
    if (error instanceof ApiFailure && (error.status === 401 || error.kind === "unauthenticated")) {
      lock(true);
      return true;
    }
    if (collection && error instanceof ApiFailure && error.status === 404) {
      missingCollection();
      return true;
    }
    if (error instanceof ApiFailure && error.status === 403) model.data.readOnly = true;
    return false;
  }
  function missingCollection() {
    purge();
    resourceLocked = true;
    publish();
  }
  const scopeSource: WorkspaceScopeSource = {
    getSnapshot: scope.getSnapshot,
    subscribe: scope.subscribe,
    reject: (owner, reason) => {
      if (
        !authorize() ||
        owner.epoch !== epoch ||
        owner.userId !== user ||
        owner.ledgerId !== model.data.ledger?.id
      )
        return;
      if (reason === "missing") missingCollection();
      else lock(true);
    },
  };
  function retryAt(error: unknown) {
    // A bounded server cooldown gates explicit retries; requests are never replayed here.
    return error instanceof ApiFailure && error.status === 503
      ? Date.now() +
          Math.max(1, Math.min(30, Number.isFinite(error.retryAfter) ? error.retryAfter : 1)) * 1000
      : 0;
  }
  function onAuth(state: AuthState) {
    if (state.tag !== "authenticated") {
      if (["initializing", "bootstrapping", "temporarily_unavailable"].includes(state.tag)) {
        verificationSeen = true;
        if (user) lock();
      } else purge();
      return;
    }
    if (resourceLocked && !verificationSeen) return;
    let membership =
      model.data.ledger && state.me.ledgers.find((ledger) => ledger.id === model.data.ledger?.id);
    if (user && (user !== state.me.user.id || (model.data.ledger && !membership))) {
      purge();
      membership = null;
    }
    const restore = !active;
    user = state.me.user.id;
    active = true;
    resourceLocked = false;
    verificationSeen = false;
    model.data.memberships = state.me.ledgers;
    model.data.ledger = membership || model.data.ledger;
    if (!model.data.ledger && state.me.ledgers.length === 1)
      model.data.ledger = state.me.ledgers[0];
    model.data.readOnly = !model.data.ledger || model.data.ledger.role === "viewer";
    publish();
    if (restore && model.data.ledger) {
      refreshReferences();
    }
  }
  function selectLedger(id: string, discard = false): boolean {
    const state = auth.getSnapshot();
    if (state.tag !== "authenticated" || !active || resourceLocked || state.me.user.id !== user)
      return false;
    const membership = state.me.ledgers.find((ledger) => ledger.id === id);
    if (!membership) return false;
    if (model.data.ledger?.id === id) return true;
    if (
      model.data.draft &&
      (isDirty(model.data.draft) ||
        model.data.save.tag === "uncertain" ||
        model.data.save.tag === "submitting") &&
      !discard
    )
      return false;
    invalidate();
    model.draftRevision += 1;
    model.data = {
      ...empty(),
      memberships: state.me.ledgers,
      ledger: membership,
      readOnly: membership.role === "viewer",
    };
    model.pageStarts = [undefined];
    publish();
    refreshReferences();
    return true;
  }
  return {
    getSnapshot: store.getSnapshot,
    subscribe: store.subscribe,
    scope: scopeSource,
    get epoch() {
      return epoch;
    },
    request: auth.request,
    publish,
    authorize,
    begin,
    current,
    resourceFailure,
    retryAt,
    selectLedger,
    connect: () => {
      alive = true;
      const off = auth.observeState(onAuth);
      const warn = (event: BeforeUnloadEvent) => {
        if (
          model.data.draft &&
          (isDirty(model.data.draft) ||
            model.data.save.tag === "submitting" ||
            model.data.save.tag === "uncertain")
        ) {
          event.preventDefault();
          event.returnValue = "";
        }
      };
      window.addEventListener("beforeunload", warn);
      return () => {
        window.removeEventListener("beforeunload", warn);
        off();
        purge();
        alive = false;
      };
    },
    signOut: async () => {
      purge();
      await auth.signOut();
    },
  };
}
export type WorkspaceSession = ReturnType<typeof createWorkspaceSession>;
