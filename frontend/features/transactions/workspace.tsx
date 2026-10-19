"use client";

import {
  createContext,
  useContext,
  useEffect,
  useLayoutEffect,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { useAuth } from "../../app/auth-provider";
import { ApiFailure } from "../../lib/api";
import type { AuthState } from "../../lib/auth/session";
import type { MeResponse } from "../../lib/me";
import {
  createTransaction,
  getTransaction,
  isDefiniteRejection,
  listCategories,
  listPaymentMethods,
  listTransactions,
  patchTransaction,
  transactionError,
  voidTransaction,
} from "./api";
import type { TransactionDetail, TransactionList } from "./contracts";
import {
  editDraft,
  isDirty,
  newDraft,
  serializeCreate,
  serializePatch,
  type Draft,
  type DraftErrors,
  type ReferenceState,
} from "./draft";
import { parseDraftMoney } from "./money";
import {
  validateHistoryFilters,
  type HistoryFilters,
  type HistoryFilterDraft,
  type HistoryFilterErrors,
} from "./history-filters";

type Ledger = MeResponse["ledgers"][number];
export type WorkspaceScopeOwner = { epoch: number; userId: string; ledgerId: string };
export type WorkspaceScope =
  { tag: "closed" } | (WorkspaceScopeOwner & { tag: "ready"; ledger: Ledger });
export type WorkspaceScopeSource = {
  getSnapshot(): WorkspaceScope;
  subscribe(listener: () => void): () => void;
  reject(owner: WorkspaceScopeOwner, reason: "authentication" | "missing" | "permission"): void;
};
const closedScope: WorkspaceScope = Object.freeze({ tag: "closed" });
type Resource<T> =
  | { tag: "idle" | "loading" }
  | { tag: "failed"; error: string; retryAt: number; retryable?: boolean }
  | { tag: "ready"; data: T };
type SaveState = {
  tag: "editing" | "submitting" | "succeeded" | "rejected" | "uncertain";
  error?: string;
  errors?: DraftErrors;
  submitted?: Draft;
  reviewed?: boolean;
  code?: string;
};
export type WorkspaceState = {
  tag: "neutral" | "locked" | "ready";
  memberships: Ledger[];
  ledger: Ledger | null;
  refs: ReferenceState;
  history: Resource<TransactionList>;
  detail: Resource<TransactionDetail>;
  historyMore: { tag: "idle" | "loading" } | { tag: "failed"; error: string; retryAt: number };
  draft: Draft | null;
  save: SaveState;
  readOnly: boolean;
  historyPage: number;
  historyFilterDraft: HistoryFilterDraft;
  historyFilters: HistoryFilters;
  historyFilterErrors: HistoryFilterErrors;
  historyCategoryLabels: Record<string, string>;
  voidAttempt: {
    tag: "idle" | "submitting" | "rejected" | "uncertain";
    transactionId?: string;
    error?: string;
  };
};
function empty(tag: WorkspaceState["tag"] = "neutral"): WorkspaceState {
  return {
    tag,
    memberships: [],
    ledger: null,
    refs: { categories: { tag: "loading" }, methods: { tag: "loading" } },
    history: { tag: "idle" },
    historyMore: { tag: "idle" },
    detail: { tag: "idle" },
    draft: null,
    save: { tag: "editing" },
    readOnly: true,
    historyPage: 0,
    historyFilterDraft: { date_from: "", date_to: "", direction: "", category_id: "" },
    historyFilters: Object.freeze({}),
    historyFilterErrors: {},
    historyCategoryLabels: {},
    voidAttempt: { tag: "idle" },
  };
}
const serverState = empty();
type Channel = "categories" | "methods" | "history" | "detail" | "save" | "void";

function createWorkspace(
  auth: Pick<ReturnType<typeof useAuth>, "getSnapshot" | "observeState" | "request" | "signOut">,
) {
  let alive = false;
  let active = false;
  let resourceLocked = false;
  let verificationSeen = false;
  let user: string | null = null;
  let epoch = 0;
  let sequence = 0;
  let draftRevision = 0;
  let navigation = "";
  let navigationRevision = 0;
  let pageStarts: (string | undefined)[] = [undefined];
  let data = empty();
  let snapshot = serverState;
  const listeners = new Set<() => void>();
  let scopeSnapshot: WorkspaceScope = closedScope;
  const scopeListeners = new Set<() => void>();
  const operations = new Map<Channel, { sequence: number; controller: AbortController }>();
  function publish() {
    snapshot =
      active && !resourceLocked
        ? { ...data, tag: "ready" }
        : empty(user || resourceLocked ? "locked" : "neutral");
    const nextScope: WorkspaceScope =
      authorized() && user && data.ledger
        ? { tag: "ready", epoch, userId: user, ledgerId: data.ledger.id, ledger: data.ledger }
        : closedScope;
    if (
      nextScope.tag !== scopeSnapshot.tag ||
      (nextScope.tag === "ready" &&
        scopeSnapshot.tag === "ready" &&
        (nextScope.epoch !== scopeSnapshot.epoch ||
          nextScope.userId !== scopeSnapshot.userId ||
          nextScope.ledger !== scopeSnapshot.ledger))
    ) {
      scopeSnapshot = nextScope;
      // Private consumers purge synchronously before React or other workspace observers.
      for (const listener of scopeListeners) listener();
    }
    for (const listener of listeners) listener();
  }
  function invalidate() {
    epoch += 1;
    for (const operation of operations.values()) operation.controller.abort();
    operations.clear();
  }
  function resetHistory() {
    operations.get("history")?.controller.abort();
    operations.delete("history");
    pageStarts = [undefined];
    data.historyPage = 0;
    data.history = { tag: "idle" };
    data.historyMore = { tag: "idle" };
  }
  function purge() {
    active = false;
    user = null;
    invalidate();
    draftRevision += 1;
    data = empty();
    pageStarts = [undefined];
    resourceLocked = false;
    verificationSeen = false;
    publish();
  }
  function lock(fromResource = false) {
    if (data.save.tag === "submitting") data.save = { ...data.save, tag: "uncertain" };
    if (data.voidAttempt.tag === "submitting")
      data.voidAttempt = { ...data.voidAttempt, tag: "uncertain" };
    active = false;
    resourceLocked ||= fromResource;
    invalidate();
    const cleared = empty();
    data = {
      ...data,
      refs: cleared.refs,
      historyFilterDraft: cleared.historyFilterDraft,
      historyFilters: cleared.historyFilters,
      historyFilterErrors: {},
      historyCategoryLabels: {},
      detail: { tag: "idle" },
    };
    resetHistory();
    publish();
  }
  function authorized() {
    const state = auth.getSnapshot();
    return (
      alive &&
      active &&
      !resourceLocked &&
      state.tag === "authenticated" &&
      state.me.user.id === user &&
      !!data.ledger &&
      state.me.ledgers.some((ledger) => ledger.id === data.ledger?.id)
    );
  }
  function begin(channel: Channel) {
    if (!authorized()) return null;
    operations.get(channel)?.controller.abort();
    const operation = { sequence: ++sequence, controller: new AbortController() };
    operations.set(channel, operation);
    return { ...operation, epoch, user, ledgerId: data.ledger!.id };
  }
  type Owner = NonNullable<ReturnType<typeof begin>>;
  function current(owner: Owner, channel: Channel) {
    return (
      authorized() &&
      owner.epoch === epoch &&
      owner.user === user &&
      owner.ledgerId === data.ledger?.id &&
      operations.get(channel)?.sequence === owner.sequence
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
    if (error instanceof ApiFailure && error.status === 403) data.readOnly = true;
    return false;
  }
  function missingCollection() {
    purge();
    resourceLocked = true;
    publish();
  }
  const scopeSource: WorkspaceScopeSource = {
    getSnapshot: () => scopeSnapshot,
    subscribe: (listener) => {
      scopeListeners.add(listener);
      return () => {
        scopeListeners.delete(listener);
      };
    },
    reject: (owner, reason) => {
      if (
        !authorized() ||
        owner.epoch !== epoch ||
        owner.userId !== user ||
        owner.ledgerId !== data.ledger?.id
      )
        return;
      if (reason === "missing") missingCollection();
      else lock(true);
    },
  };
  function retryAt(error: unknown) {
    return error instanceof ApiFailure && error.status === 503
      ? Date.now() +
          Math.max(1, Math.min(30, Number.isFinite(error.retryAfter) ? error.retryAfter : 1)) * 1000
      : 0;
  }
  function writable() {
    const state = auth.getSnapshot();
    return (
      authorized() &&
      !data.readOnly &&
      state.tag === "authenticated" &&
      state.me.ledgers.some((ledger) => ledger.id === data.ledger?.id && ledger.role !== "viewer")
    );
  }
  function draftVoided() {
    return (
      data.draft?.baseline &&
      data.detail.tag === "ready" &&
      data.detail.data.id === data.draft.baseline.id &&
      data.detail.data.status === "voided"
    );
  }
  async function refreshCategories() {
    if (data.refs.categories.tag === "failed" && Date.now() < (data.refs.categories.retryAt ?? 0))
      return;
    const owner = begin("categories");
    if (!owner) return;
    data.refs = { ...data.refs, categories: { tag: "loading" } };
    publish();
    try {
      const result = await listCategories(auth.request, owner.ledgerId, owner.controller.signal);
      if (!current(owner, "categories")) return;
      data.refs = { ...data.refs, categories: { tag: "ready", data: result.categories } };
      data.historyCategoryLabels = {
        ...data.historyCategoryLabels,
        ...Object.fromEntries(
          result.categories.map((category) => [
            category.id.toLowerCase(),
            `${category.name}${category.is_active ? "" : " — Inactive"}`,
          ]),
        ),
      };
    } catch (error) {
      if (!current(owner, "categories") || resourceFailure(error, true)) return;
      data.refs = { ...data.refs, categories: { tag: "failed", retryAt: retryAt(error) } };
    }
    publish();
  }
  async function refreshMethods() {
    if (data.refs.methods.tag === "failed" && Date.now() < (data.refs.methods.retryAt ?? 0)) return;
    const owner = begin("methods");
    if (!owner) return;
    data.refs = { ...data.refs, methods: { tag: "loading" } };
    publish();
    try {
      const result = await listPaymentMethods(
        auth.request,
        owner.ledgerId,
        owner.controller.signal,
      );
      if (!current(owner, "methods")) return;
      data.refs = { ...data.refs, methods: { tag: "ready", data: result.payment_methods } };
    } catch (error) {
      if (!current(owner, "methods") || resourceFailure(error, true)) return;
      data.refs = { ...data.refs, methods: { tag: "failed", retryAt: retryAt(error) } };
    }
    publish();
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
      data.ledger && state.me.ledgers.find((ledger) => ledger.id === data.ledger?.id);
    if (user && (user !== state.me.user.id || (data.ledger && !membership))) {
      purge();
      membership = null;
    }
    const restore = !active;
    user = state.me.user.id;
    active = true;
    resourceLocked = false;
    verificationSeen = false;
    data.memberships = state.me.ledgers;
    data.ledger = membership && user === state.me.user.id ? membership : data.ledger;
    if (!data.ledger && state.me.ledgers.length === 1) data.ledger = state.me.ledgers[0];
    data.readOnly = !data.ledger || data.ledger.role === "viewer";
    publish();
    if (restore && data.ledger) {
      void refreshCategories();
      void refreshMethods();
    }
  }
  function selectLedger(id: string, discard = false): boolean {
    const state = auth.getSnapshot();
    if (state.tag !== "authenticated" || !active || resourceLocked || state.me.user.id !== user)
      return false;
    const membership = state.me.ledgers.find((ledger) => ledger.id === id);
    if (!membership) return false;
    if (data.ledger?.id === id) return true;
    if (
      data.draft &&
      (isDirty(data.draft) || data.save.tag === "uncertain" || data.save.tag === "submitting") &&
      !discard
    )
      return false;
    invalidate();
    draftRevision += 1;
    data = {
      ...empty(),
      memberships: state.me.ledgers,
      ledger: membership,
      readOnly: membership.role === "viewer",
    };
    pageStarts = [undefined];
    publish();
    void refreshCategories();
    void refreshMethods();
    return true;
  }
  function beginCreate(discard = false): boolean {
    if (!writable()) return false;
    if (data.draft) {
      if (data.draft.baseline === null) return true;
      if (!discard) return false;
    }
    operations.get("save")?.controller.abort();
    operations.delete("save");
    draftRevision += 1;
    data.draft = newDraft(data.ledger!);
    data.save = { tag: "editing" };
    publish();
    return true;
  }
  function updateDraft(draft: Draft) {
    if (
      !writable() ||
      data.save.tag === "submitting" ||
      data.save.code === "transaction_voided" ||
      draftVoided() ||
      !data.draft
    )
      return;
    draftRevision += 1;
    data.draft = draft;
    if (data.save.tag !== "uncertain") data.save = { tag: "editing" };
    publish();
  }
  function discardDraft() {
    operations.get("save")?.controller.abort();
    operations.delete("save");
    draftRevision += 1;
    data.draft = null;
    data.save = { tag: "editing" };
    publish();
  }
  function setNavigation(path: string) {
    if (path !== navigation) {
      navigation = path;
      navigationRevision += 1;
      if (data.voidAttempt.tag === "submitting")
        data.voidAttempt = { ...data.voidAttempt, tag: "uncertain" };
      for (const channel of ["history", "detail", "void"] as const) {
        operations.get(channel)?.controller.abort();
        operations.delete(channel);
      }
      resetHistory();
      data.detail = { tag: "idle" };
      publish();
    }
  }
  function historyCooling() {
    return (
      (data.history.tag === "failed" && Date.now() < data.history.retryAt) ||
      (data.historyMore.tag === "failed" && Date.now() < data.historyMore.retryAt)
    );
  }
  async function readHistory(
    starts: (string | undefined)[],
    filters = data.historyFilters,
    append = false,
  ) {
    if (historyCooling()) return;
    if (append && data.historyMore.tag === "loading") return;
    const owner = begin("history");
    if (!owner) return;
    const prior = append && data.history.tag === "ready" ? data.history.data.transactions : [];
    data.historyMore = { tag: append ? "loading" : "idle" };
    if (!append) data.history = { tag: "loading" };
    publish();
    try {
      const result = await listTransactions(
        auth.request,
        owner.ledgerId,
        owner.controller.signal,
        starts.at(-1),
        filters,
      );
      if (!current(owner, "history") || filters !== data.historyFilters) return;
      pageStarts = starts;
      data.historyPage = starts.length - 1;
      const incoming = new Set(result.transactions.map((row) => row.id));
      data.history = {
        tag: "ready",
        data: {
          ...result,
          transactions: [...prior.filter((row) => !incoming.has(row.id)), ...result.transactions],
        },
      };
      data.historyMore = { tag: "idle" };
    } catch (error) {
      if (
        !current(owner, "history") ||
        filters !== data.historyFilters ||
        resourceFailure(error, true)
      )
        return;
      const failure = {
        tag: "failed" as const,
        error: transactionError(error),
        retryAt: retryAt(error),
      };
      if (append) data.historyMore = failure;
      else data.history = failure;
    }
    publish();
  }
  function loadHistory(cursor?: string) {
    if (!authorized() || historyCooling()) return Promise.resolve();
    resetHistory();
    return readHistory([cursor]);
  }
  function updateHistoryFilterDraft(draft: HistoryFilterDraft) {
    if (!authorized()) return;
    data.historyFilterDraft = { ...draft };
    data.historyFilterErrors = {};
    publish();
  }
  async function applyHistoryFilters(): Promise<boolean> {
    if (!authorized() || historyCooling()) return false;
    const result = validateHistoryFilters(data.historyFilterDraft);
    if (result.tag === "invalid") {
      data.historyFilterErrors = result.errors;
      publish();
      return false;
    }
    data.historyFilters = result.filters;
    data.historyFilterErrors = {};
    resetHistory();
    await readHistory([undefined]);
    return true;
  }
  async function clearHistoryFilters(): Promise<void> {
    if (!authorized() || historyCooling()) return;
    const cleared = empty();
    data.historyFilterDraft = cleared.historyFilterDraft;
    data.historyFilters = cleared.historyFilters;
    data.historyFilterErrors = {};
    resetHistory();
    await readHistory([undefined]);
  }
  function nextHistory() {
    if (data.history.tag === "ready" && data.history.data.next_cursor)
      return readHistory([...pageStarts, data.history.data.next_cursor]);
  }
  function loadMoreHistory() {
    if (data.history.tag === "ready" && data.history.data.next_cursor)
      return readHistory([...pageStarts, data.history.data.next_cursor], data.historyFilters, true);
  }
  function previousHistory() {
    if (data.history.tag === "ready" && pageStarts.length > 1)
      return readHistory(pageStarts.slice(0, -1));
  }
  function closeDetail() {
    navigationRevision += 1;
    for (const channel of ["detail", "void"] as const) {
      operations.get(channel)?.controller.abort();
      operations.delete(channel);
    }
    if (data.voidAttempt.tag === "submitting")
      data.voidAttempt = { ...data.voidAttempt, tag: "uncertain" };
    data.detail = { tag: "idle" };
    publish();
  }
  async function loadDetail(id: string) {
    if (data.detail.tag === "failed" && Date.now() < data.detail.retryAt) return;
    const owner = begin("detail");
    if (!owner) return;
    data.detail = { tag: "loading" };
    publish();
    try {
      const result = await getTransaction(
        auth.request,
        owner.ledgerId,
        id,
        owner.controller.signal,
      );
      if (!current(owner, "detail")) return;
      data.detail = { tag: "ready", data: result };
      if (data.voidAttempt.transactionId === id && data.voidAttempt.tag !== "submitting")
        data.voidAttempt = { tag: "idle" };
      if (data.save.tag === "uncertain" && data.draft?.baseline?.id === id)
        data.save = { ...data.save, reviewed: true };
    } catch (error) {
      if (!current(owner, "detail") || resourceFailure(error)) return;
      data.detail = {
        tag: "failed",
        error: transactionError(error),
        retryAt: retryAt(error),
        retryable: !(error instanceof ApiFailure && (error.status === 403 || error.status === 404)),
      };
    }
    publish();
  }
  async function voidDetail(id: string, expectedDetail?: TransactionDetail) {
    if (expectedDetail && (data.detail.tag !== "ready" || data.detail.data !== expectedDetail))
      return;
    if (
      !writable() ||
      data.detail.tag !== "ready" ||
      data.detail.data.id !== id ||
      data.detail.data.status !== "confirmed" ||
      data.voidAttempt.tag === "submitting" ||
      (data.voidAttempt.tag === "uncertain" && data.voidAttempt.transactionId === id)
    )
      return;
    const owner = begin("void");
    if (!owner) return;
    const intent = navigationRevision;
    data.voidAttempt = { tag: "submitting", transactionId: id };
    publish();
    try {
      const result = await voidTransaction(
        auth.request,
        owner.ledgerId,
        id,
        owner.controller.signal,
      );
      if (!current(owner, "void") || intent !== navigationRevision) return;
      if (data.detail.tag === "ready" && data.detail.data.id === id)
        data.detail = { tag: "ready", data: result };
      data.voidAttempt = { tag: "idle" };
      resetHistory();
    } catch (error) {
      if (!current(owner, "void") || intent !== navigationRevision) return;
      data.voidAttempt = {
        tag: isDefiniteRejection(error) ? "rejected" : "uncertain",
        transactionId: id,
        error: transactionError(error),
      };
      if (resourceFailure(error)) return;
    }
    publish();
  }
  async function beginEdit(id: string, discard = false): Promise<boolean> {
    if (!writable() || (data.draft && !discard)) return false;
    const version = draftRevision;
    const scope = epoch;
    const intent = navigationRevision;
    await loadDetail(id);
    if (
      version !== draftRevision ||
      scope !== epoch ||
      intent !== navigationRevision ||
      !writable() ||
      data.detail.tag !== "ready" ||
      data.detail.data.id !== id ||
      data.detail.data.status === "voided"
    )
      return false;
    const draft = editDraft(data.detail.data);
    const amount = parseDraftMoney(draft.fields.amount);
    const row = draft.rows[0];
    const category =
      data.refs.categories.tag === "ready" &&
      data.refs.categories.data.find((item) => item.id === row?.category_id);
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
    draftRevision += 1;
    data.draft = draft;
    data.save = { tag: "editing" };
    publish();
    return true;
  }
  async function saveDraft(
    confirmedResend = false,
    expectedDraft?: Draft,
  ): Promise<{ detail: TransactionDetail; navigate: boolean } | null> {
    if (expectedDraft && data.draft !== expectedDraft) return null;
    if (
      !writable() ||
      !data.draft ||
      data.save.tag === "submitting" ||
      data.save.code === "transaction_voided" ||
      draftVoided() ||
      (data.save.tag === "uncertain" &&
        (!confirmedResend || (data.draft.baseline && !data.save.reviewed)))
    )
      return null;
    const draft = data.draft;
    const result = draft.baseline
      ? serializePatch(draft, data.refs)
      : serializeCreate(draft, data.refs);
    if (result.tag !== "valid") {
      data.save =
        result.tag === "invalid"
          ? { tag: "editing", errors: result.errors }
          : { tag: "editing", error: "No changes to save." };
      publish();
      return null;
    }
    const owner = begin("save");
    if (!owner) return null;
    const version = draftRevision;
    const intent = navigationRevision;
    data.save = { tag: "submitting", submitted: draft };
    publish();
    try {
      const saved = draft.baseline
        ? await patchTransaction(
            auth.request,
            owner.ledgerId,
            draft.baseline.id,
            result.json,
            owner.controller.signal,
          )
        : await createTransaction(
            auth.request,
            owner.ledgerId,
            result.json,
            owner.controller.signal,
          );
      if (!current(owner, "save") || version !== draftRevision || data.draft !== draft) return null;
      const navigate = intent === navigationRevision;
      data.draft = null;
      draftRevision += 1;
      resetHistory();
      data.save = { tag: navigate ? "succeeded" : "editing" };
      if (navigate) data.detail = { tag: "ready", data: saved };
      publish();
      return {
        detail: saved,
        get navigate() {
          return current(owner, "save") && intent === navigationRevision;
        },
      };
    } catch (error) {
      if (!current(owner, "save") || version !== draftRevision || data.draft !== draft) return null;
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
      data.save = {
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
  return {
    getSnapshot: () => snapshot,
    scope: scopeSource,
    subscribe: (listener: () => void) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    connect: () => {
      alive = true;
      const off = auth.observeState(onAuth);
      const warn = (event: BeforeUnloadEvent) => {
        if (
          data.draft &&
          (isDirty(data.draft) || data.save.tag === "submitting" || data.save.tag === "uncertain")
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
    actions: {
      selectLedger,
      beginCreate,
      beginEdit,
      updateDraft,
      discardDraft,
      setNavigation,
      saveDraft,
      loadHistory,
      loadMoreHistory,
      nextHistory,
      previousHistory,
      updateHistoryFilterDraft,
      applyHistoryFilters,
      clearHistoryFilters,
      loadDetail,
      closeDetail,
      voidDetail,
      refreshCategories,
      refreshMethods,
      signOut: async () => {
        purge();
        await auth.signOut();
      },
    },
  };
}
const WorkspaceContext = createContext<ReturnType<typeof createWorkspace> | null>(null);
const subscribeSupport = () => () => {};
const exactSupport = () => typeof BigInt === "function";
const serverSupport = () => true;
export function TransactionWorkspaceProvider({ children }: { children: ReactNode }) {
  const auth = useAuth();
  const [store] = useState(() => createWorkspace(auth));
  const supported = useSyncExternalStore(subscribeSupport, exactSupport, serverSupport);
  useLayoutEffect(() => store.connect(), [store]);
  return (
    <WorkspaceContext.Provider value={store}>
      {supported ? (
        children
      ) : (
        <main>
          <p role="alert">
            This browser does not support exact money entry. Use a browser with BigInt support.
          </p>
          <button
            type="button"
            onClick={() => {
              void store.actions.signOut();
            }}
          >
            Sign out
          </button>
        </main>
      )}
    </WorkspaceContext.Provider>
  );
}
export function useTransactionWorkspace() {
  const store = useContext(WorkspaceContext);
  if (!store) throw new Error("workspace_unavailable");
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot, () => serverState);
  return { state, getSnapshot: store.getSnapshot, ...store.actions };
}
export function useWorkspaceScope(): WorkspaceScopeSource {
  const store = useContext(WorkspaceContext);
  if (!store) throw new Error("workspace_unavailable");
  return store.scope;
}
export function useReadCooldown(retryAt = 0) {
  const [clock, setClock] = useState(() => Date.now());
  useEffect(() => {
    const timer = setTimeout(() => setClock(Date.now()), Math.max(0, retryAt - Date.now()));
    return () => clearTimeout(timer);
  }, [retryAt]);
  return clock < retryAt;
}
