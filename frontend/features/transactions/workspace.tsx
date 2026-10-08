"use client";

import { createContext, useContext, useLayoutEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import { useAuth } from "../../app/auth-provider";
import { ApiFailure } from "../../lib/api";
import type { AuthState } from "../../lib/auth/session";
import type { MeResponse } from "../../lib/me";
import { createTransaction, getTransaction, isDefiniteRejection, listCategories, listPaymentMethods, listTransactions, patchTransaction, transactionError, voidTransaction } from "./api";
import type { TransactionDetail, TransactionList } from "./contracts";
import { editDraft, isDirty, newDraft, serializeCreate, serializePatch, type Draft, type DraftErrors, type ReferenceState } from "./draft";
import { parseDraftMoney } from "./money";

type Ledger = MeResponse["ledgers"][number];
type Resource<T> = { tag: "idle" | "loading" } | { tag: "failed"; error: string; retryAt: number } | { tag: "ready"; data: T };
type SaveState = { tag: "editing" | "submitting" | "succeeded" | "rejected" | "uncertain"; error?: string; errors?: DraftErrors; submitted?: Draft };
export type WorkspaceState = {
  tag: "neutral" | "locked" | "ready"; memberships: Ledger[]; ledger: Ledger | null;
  refs: ReferenceState; history: Resource<TransactionList>; detail: Resource<TransactionDetail>;
  draft: Draft | null; save: SaveState; readOnly: boolean; historyPage: number;
  voidAttempt: { tag: "idle" | "submitting" | "rejected" | "uncertain"; transactionId?: string; error?: string };
};
function empty(tag: WorkspaceState["tag"] = "neutral"): WorkspaceState {
  return { tag, memberships: [], ledger: null, refs: { categories: { tag: "loading" }, methods: { tag: "loading" } }, history: { tag: "idle" }, detail: { tag: "idle" }, draft: null, save: { tag: "editing" }, readOnly: true, historyPage: 0, voidAttempt: { tag: "idle" } };
}
const serverState = empty();
type Channel = "categories" | "methods" | "history" | "detail" | "save" | "void";

function createWorkspace(auth: Pick<ReturnType<typeof useAuth>, "getSnapshot" | "observeState" | "request" | "signOut">) {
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
  const operations = new Map<Channel, { sequence: number; controller: AbortController }>();
  function publish() {
    snapshot = active && !resourceLocked ? { ...data, tag: "ready" } : empty(user ? "locked" : "neutral");
    for (const listener of listeners) listener();
  }
  function invalidate() {
    epoch += 1;
    for (const operation of operations.values()) operation.controller.abort();
    operations.clear();
  }
  function purge() {
    active = false; user = null; invalidate(); draftRevision += 1;
    data = empty(); pageStarts = [undefined]; resourceLocked = false; verificationSeen = false; publish();
  }
  function lock(fromResource = false) {
    if (data.save.tag === "submitting") data.save = { ...data.save, tag: "uncertain" };
    if (data.voidAttempt.tag === "submitting") data.voidAttempt = { ...data.voidAttempt, tag: "uncertain" };
    active = false; resourceLocked ||= fromResource; invalidate();
    data = { ...data, refs: empty().refs, history: { tag: "idle" }, detail: { tag: "idle" } };
    publish();
  }
  function authorized() {
    const state = auth.getSnapshot();
    return alive && active && !resourceLocked && state.tag === "authenticated" && state.me.user.id === user && !!data.ledger && state.me.ledgers.some((ledger) => ledger.id === data.ledger?.id);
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
    return authorized() && owner.epoch === epoch && owner.user === user && owner.ledgerId === data.ledger?.id && operations.get(channel)?.sequence === owner.sequence;
  }
  function resourceFailure(error: unknown, collection = false) {
    if (error instanceof ApiFailure && (error.status === 401 || error.kind === "unauthenticated")) { lock(true); return true; }
    if (collection && error instanceof ApiFailure && error.status === 404) { purge(); resourceLocked = true; publish(); return true; }
    if (error instanceof ApiFailure && error.status === 403) data.readOnly = true;
    return false;
  }
  async function refreshCategories() {
    const owner = begin("categories"); if (!owner) return;
    data.refs = { ...data.refs, categories: { tag: "loading" } }; publish();
    try {
      const result = await listCategories(auth.request, owner.ledgerId, owner.controller.signal);
      if (!current(owner, "categories")) return;
      data.refs = { ...data.refs, categories: { tag: "ready", data: result.categories } };
    } catch (error) {
      if (!current(owner, "categories") || resourceFailure(error, true)) return;
      data.refs = { ...data.refs, categories: { tag: "failed" } };
    }
    publish();
  }
  async function refreshMethods() {
    const owner = begin("methods"); if (!owner) return;
    data.refs = { ...data.refs, methods: { tag: "loading" } }; publish();
    try {
      const result = await listPaymentMethods(auth.request, owner.ledgerId, owner.controller.signal);
      if (!current(owner, "methods")) return;
      data.refs = { ...data.refs, methods: { tag: "ready", data: result.payment_methods } };
    } catch (error) {
      if (!current(owner, "methods") || resourceFailure(error, true)) return;
      data.refs = { ...data.refs, methods: { tag: "failed" } };
    }
    publish();
  }
  function onAuth(state: AuthState) {
    if (state.tag !== "authenticated") {
      if (["initializing", "bootstrapping", "temporarily_unavailable"].includes(state.tag)) { verificationSeen = true; if (user) lock(); }
      else purge();
      return;
    }
    if (resourceLocked && !verificationSeen) return;
    let membership = data.ledger && state.me.ledgers.find((ledger) => ledger.id === data.ledger?.id);
    if (user && (user !== state.me.user.id || (data.ledger && !membership))) { purge(); membership = null; }
    const restore = !active;
    user = state.me.user.id;
    active = true; resourceLocked = false; verificationSeen = false;
    data.memberships = state.me.ledgers;
    data.ledger = membership && user === state.me.user.id ? membership : data.ledger;
    if (!data.ledger && state.me.ledgers.length === 1) data.ledger = state.me.ledgers[0];
    data.readOnly = !data.ledger || data.ledger.role === "viewer";
    publish();
    if (restore && data.ledger) { void refreshCategories(); void refreshMethods(); }
  }
  function selectLedger(id: string, discard = false): boolean {
    const state = auth.getSnapshot();
    if (state.tag !== "authenticated" || !active || resourceLocked || state.me.user.id !== user) return false;
    const membership = state.me.ledgers.find((ledger) => ledger.id === id);
    if (!membership) return false;
    if (data.ledger?.id === id) return true;
    if (data.draft && (isDirty(data.draft) || data.save.tag === "uncertain" || data.save.tag === "submitting") && !discard) return false;
    invalidate(); draftRevision += 1; data = { ...empty(), memberships: state.me.ledgers, ledger: membership, readOnly: membership.role === "viewer" };
    pageStarts = [undefined];
    publish(); void refreshCategories(); void refreshMethods(); return true;
  }
  function beginCreate(discard = false): boolean {
    if (!authorized() || data.readOnly) return false;
    if (data.draft) {
      if (data.draft.baseline === null) return true;
      if (!discard) return false;
    }
    operations.get("save")?.controller.abort(); operations.delete("save"); draftRevision += 1;
    data.draft = newDraft(data.ledger!); data.save = { tag: "editing" }; publish(); return true;
  }
  function updateDraft(draft: Draft) {
    if (!authorized() || data.readOnly || data.save.tag === "submitting" || !data.draft) return;
    draftRevision += 1; data.draft = draft;
    if (data.save.tag !== "uncertain") data.save = { tag: "editing" };
    publish();
  }
  function discardDraft() {
    operations.get("save")?.controller.abort(); operations.delete("save"); draftRevision += 1;
    data.draft = null; data.save = { tag: "editing" }; publish();
  }
  function setNavigation(path: string) {
    if (path !== navigation) {
      navigation = path; navigationRevision += 1;
      if (data.voidAttempt.tag === "submitting") data.voidAttempt = { ...data.voidAttempt, tag: "uncertain" };
      for (const channel of ["history", "detail", "void"] as const) { operations.get(channel)?.controller.abort(); operations.delete(channel); }
      data.history = { tag: "idle" }; data.detail = { tag: "idle" }; publish();
    }
  }
  async function readHistory(starts: (string | undefined)[]) {
    const owner = begin("history"); if (!owner) return;
    data.history = { tag: "loading" }; publish();
    try {
      const result = await listTransactions(auth.request, owner.ledgerId, owner.controller.signal, starts.at(-1));
      if (!current(owner, "history")) return;
      pageStarts = starts; data.historyPage = starts.length - 1;
      data.history = { tag: "ready", data: result };
    } catch (error) {
      if (!current(owner, "history") || resourceFailure(error, true)) return;
      data.history = { tag: "failed", error: transactionError(error), retryAt: Date.now() + (error instanceof ApiFailure && error.status === 503 ? error.retryAfter * 1000 : 0) };
    }
    publish();
  }
  function loadHistory(cursor?: string) { return readHistory([cursor]); }
  function nextHistory() {
    if (data.history.tag === "ready" && data.history.data.next_cursor) return readHistory([...pageStarts, data.history.data.next_cursor]);
  }
  function previousHistory() {
    if (data.history.tag === "ready" && pageStarts.length > 1) return readHistory(pageStarts.slice(0, -1));
  }
  async function loadDetail(id: string) {
    const owner = begin("detail"); if (!owner) return;
    data.detail = { tag: "loading" }; publish();
    try {
      const result = await getTransaction(auth.request, owner.ledgerId, id, owner.controller.signal);
      if (!current(owner, "detail")) return;
      data.detail = { tag: "ready", data: result };
      if (data.voidAttempt.transactionId === id && data.voidAttempt.tag !== "submitting") data.voidAttempt = { tag: "idle" };
    } catch (error) {
      if (!current(owner, "detail") || resourceFailure(error)) return;
      data.detail = { tag: "failed", error: transactionError(error), retryAt: Date.now() + (error instanceof ApiFailure && error.status === 503 ? error.retryAfter * 1000 : 0) };
    }
    publish();
  }
  async function voidDetail(id: string) {
    if (!authorized() || data.readOnly || data.detail.tag !== "ready" || data.detail.data.id !== id || data.detail.data.status !== "confirmed" || data.voidAttempt.tag === "submitting" || (data.voidAttempt.tag === "uncertain" && data.voidAttempt.transactionId === id)) return;
    const owner = begin("void"); if (!owner) return;
    const intent = navigationRevision;
    data.voidAttempt = { tag: "submitting", transactionId: id }; publish();
    try {
      const result = await voidTransaction(auth.request, owner.ledgerId, id, owner.controller.signal);
      if (!current(owner, "void") || intent !== navigationRevision || data.detail.tag !== "ready" || data.detail.data.id !== id) return;
      data.detail = { tag: "ready", data: result }; data.voidAttempt = { tag: "idle" };
      pageStarts = [undefined]; data.historyPage = 0; data.history = { tag: "idle" };
    } catch (error) {
      if (!current(owner, "void") || intent !== navigationRevision) return;
      data.voidAttempt = { tag: isDefiniteRejection(error) ? "rejected" : "uncertain", transactionId: id, error: transactionError(error) };
      if (resourceFailure(error)) return;
    }
    publish();
  }
  async function beginEdit(id: string, discard = false): Promise<boolean> {
    if (!authorized() || data.readOnly || (data.draft && !discard)) return false;
    const version = draftRevision; const scope = epoch; const intent = navigationRevision;
    await loadDetail(id);
    if (version !== draftRevision || scope !== epoch || intent !== navigationRevision || !authorized() || data.readOnly || data.detail.tag !== "ready" || data.detail.data.id !== id || data.detail.data.status === "voided") return false;
    const draft = editDraft(data.detail.data);
    const amount = parseDraftMoney(draft.fields.amount);
    const row = draft.rows[0];
    const category = data.refs.categories.tag === "ready" && data.refs.categories.data.find((item) => item.id === row?.category_id);
    if (draft.rows.length === 1 && category && category.is_active && (category.direction_scope === "both" || category.direction_scope === draft.fields.direction) && amount.tag === "valid" && amount.units > BigInt("0") && row.amount === amount.canonical) draft.mode = "single";
    draftRevision += 1; data.draft = draft; data.save = { tag: "editing" }; publish(); return true;
  }
  async function saveDraft(confirmedResend = false): Promise<{ detail: TransactionDetail; navigate: boolean } | null> {
    if (!authorized() || data.readOnly || !data.draft || data.save.tag === "submitting" || (data.save.tag === "uncertain" && !confirmedResend)) return null;
    const draft = data.draft;
    const result = draft.baseline ? serializePatch(draft, data.refs) : serializeCreate(draft, data.refs);
    if (result.tag !== "valid") {
      data.save = result.tag === "invalid" ? { tag: "editing", errors: result.errors } : { tag: "editing", error: "No changes to save." };
      publish(); return null;
    }
    const owner = begin("save"); if (!owner) return null;
    const version = draftRevision; const intent = navigationRevision;
    data.save = { tag: "submitting", submitted: draft }; publish();
    try {
      const saved = draft.baseline ? await patchTransaction(auth.request, owner.ledgerId, draft.baseline.id, result.json, owner.controller.signal) : await createTransaction(auth.request, owner.ledgerId, result.json, owner.controller.signal);
      if (!current(owner, "save") || version !== draftRevision || data.draft !== draft) return null;
      const navigate = intent === navigationRevision;
      data.draft = null; draftRevision += 1; data.history = { tag: "idle" };
      pageStarts = [undefined]; data.historyPage = 0;
      data.save = { tag: navigate ? "succeeded" : "editing" };
      if (navigate) data.detail = { tag: "ready", data: saved };
      publish(); return { detail: saved, navigate };
    } catch (error) {
      if (!current(owner, "save") || version !== draftRevision || data.draft !== draft) return null;
      const definite = isDefiniteRejection(error);
      data.save = { tag: definite ? "rejected" : "uncertain", error: transactionError(error), submitted: draft };
      if (resourceFailure(error)) return null;
      publish(); return null;
    }
  }
  return {
    getSnapshot: () => snapshot,
    subscribe: (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    connect: () => { alive = true; const off = auth.observeState(onAuth); return () => { off(); purge(); alive = false; }; },
    actions: { selectLedger, beginCreate, beginEdit, updateDraft, discardDraft, setNavigation, saveDraft, loadHistory, nextHistory, previousHistory, loadDetail, voidDetail, refreshCategories, refreshMethods,
      signOut: async () => { purge(); await auth.signOut(); },
    },
  };
}
const WorkspaceContext = createContext<ReturnType<typeof createWorkspace> | null>(null);
export function TransactionWorkspaceProvider({ children }: { children: ReactNode }) {
  const auth = useAuth();
  const [store] = useState(() => createWorkspace(auth));
  useLayoutEffect(() => store.connect(), [store]);
  return <WorkspaceContext.Provider value={store}>{children}</WorkspaceContext.Provider>;
}
export function useTransactionWorkspace() {
  const store = useContext(WorkspaceContext);
  if (!store) throw new Error("workspace_unavailable");
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot, () => serverState);
  return { state, ...store.actions };
}
