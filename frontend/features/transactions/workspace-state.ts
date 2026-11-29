import type { MerchantList } from "./api";
import type { useAuth } from "../../app/auth-provider";
import type { MeResponse } from "../../lib/me";
import { createOperationTracker } from "../../lib/operation-tracker";
import type { TransactionDetail, TransactionList } from "./contracts";
import type { Draft, DraftErrors, ReferenceState } from "./draft";
import type { HistoryFilters, HistoryFilterDraft, HistoryFilterErrors } from "./history-filters";

type Ledger = MeResponse["ledgers"][number];
export type WorkspaceScopeOwner = { epoch: number; userId: string; ledgerId: string };
export type ItemAction = "save" | "remove";
export type WorkspaceScope =
  { tag: "closed" } | (WorkspaceScopeOwner & { tag: "ready"; ledger: Ledger });
export type WorkspaceScopeSource = {
  getSnapshot(): WorkspaceScope;
  subscribe(listener: () => void): () => void;
  reject(owner: WorkspaceScopeOwner, reason: "authentication" | "missing" | "permission"): void;
};
export const closedScope: WorkspaceScope = Object.freeze({ tag: "closed" });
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
  historyMerchantLabels: Record<string, string>;
  historyMerchants: Resource<MerchantList>;
  voidAttempt: {
    tag: "idle" | "submitting" | "rejected" | "uncertain";
    transactionId?: string;
    error?: string;
  };
  itemAttempt: {
    tag: "idle" | "submitting" | "succeeded" | "rejected" | "uncertain";
    /** Which item change is in flight or finished; absent while idle. */
    action?: ItemAction;
    error?: string;
  };
};
export function empty(tag: WorkspaceState["tag"] = "neutral"): WorkspaceState {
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
    historyMerchantLabels: {},
    historyMerchants: { tag: "idle" },
    voidAttempt: { tag: "idle" },
    itemAttempt: { tag: "idle" },
  };
}
export const serverState = empty();
export type Channel =
  "categories" | "methods" | "merchants" | "history" | "detail" | "save" | "void" | "item";

export type WorkspaceAuth = Pick<
  ReturnType<typeof useAuth>,
  "getSnapshot" | "observeState" | "request" | "signOut"
>;
export function createWorkspaceModel() {
  const model = {
    data: empty(),
    draftRevision: 0,
    navigationRevision: 0,
    pageStarts: [undefined] as (string | undefined)[],
    operations: createOperationTracker<Channel, WorkspaceScopeOwner>(),
    resetHistory() {
      model.operations.cancel("history");
      model.pageStarts = [undefined];
      model.data.historyPage = 0;
      model.data.history = { tag: "idle" };
      model.data.historyMore = { tag: "idle" };
    },
  };
  return model;
}
export type WorkspaceModel = ReturnType<typeof createWorkspaceModel>;
