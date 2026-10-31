import type { useAuth } from "../../app/auth-provider";
import { ApiFailure } from "../../lib/api";
import { createExternalStore } from "../../lib/external-store";
import { createOperationTracker } from "../../lib/operation-tracker";
import type { WorkspaceScope, WorkspaceScopeSource } from "../transactions/workspace";
import {
  serializeCreate,
  type Draft,
  type DraftErrors,
  type ReferenceState,
} from "../transactions/draft";
import type { Category } from "../transactions/references";
import {
  ItemConfirmationsSchema,
  type ItemConfirmation,
  type TransactionDetail,
} from "../transactions/contracts";
import { acceptProposal, getProposal, rejectProposal } from "./api";
import type { ProposalView } from "./contracts";
import { proposalDraft } from "./draft";

type ReadyScope = Extract<WorkspaceScope, { tag: "ready" }>;
type Submitted = Readonly<{ kind: "accept" | "reject"; proposalId: string; body: string | null }>;
export type ProposalReviewState = {
  tag: "closed" | "loading" | "ready" | "failed" | "unavailable";
  bundleId: string | null;
  proposalId: string | null;
  proposal: ProposalView | null;
  draft: Draft | null;
  initial: Draft | null;
  readOnly: boolean;
  action: "idle" | "submitting" | "uncertain" | "conflict" | "settled";
  submitted: Submitted | null;
  error: string | null;
  errors: DraftErrors;
  retryAt: number;
  result: TransactionDetail | null;
  confirmedItems: ItemConfirmation[];
};
export const closedReview: ProposalReviewState = {
  tag: "closed",
  bundleId: null,
  proposalId: null,
  proposal: null,
  draft: null,
  initial: null,
  readOnly: true,
  action: "idle",
  submitted: null,
  error: null,
  errors: {},
  retryAt: 0,
  result: null,
  confirmedItems: [],
};
export function createProposalReviewController(
  auth: Pick<ReturnType<typeof useAuth>, "getSnapshot" | "request">,
  scope: WorkspaceScopeSource,
) {
  const store = createExternalStore(closedReview);
  const { publish } = store;
  const operations = createOperationTracker<"read" | "write", { scope: ReadyScope }>();
  let connected = false;
  let owner: ReadyScope | null = null;
  function authorized() {
    const active = scope.getSnapshot();
    const identity = auth.getSnapshot();
    return connected &&
      active.tag === "ready" &&
      identity.tag === "authenticated" &&
      identity.me.user.id === active.userId &&
      identity.me.ledgers.some((l) => l.id === active.ledgerId)
      ? active
      : null;
  }
  function purge() {
    operations.cancelAll();
    owner = null;
    publish(closedReview);
  }
  function sync() {
    const active = authorized();
    if (active !== owner) {
      purge();
      owner = active;
    }
  }
  function writable() {
    const active = authorized();
    const identity = auth.getSnapshot();
    return (
      active === owner &&
      !!active &&
      active.ledger.role !== "viewer" &&
      identity.tag === "authenticated" &&
      identity.me.ledgers.some((l) => l.id === active.ledgerId && l.role !== "viewer")
    );
  }
  function begin(channel: "read" | "write") {
    const active = authorized();
    return active && active === owner ? operations.begin(channel, { scope: active }) : null;
  }
  type Operation = NonNullable<ReturnType<typeof begin>>;
  function current(channel: "read" | "write", op: Operation) {
    return authorized() === owner && owner === op.scope && operations.current(channel, op);
  }
  function denied(error: unknown, op: Operation) {
    if (
      error instanceof ApiFailure &&
      (error.kind === "unauthenticated" || error.status === 401 || error.status === 403)
    ) {
      scope.reject(op.scope, error.status === 403 ? "permission" : "authentication");
      purge();
      return true;
    }
    return false;
  }
  function unavailable() {
    operations.cancelAll();
    publish({ ...closedReview, tag: "unavailable", error: "This proposal is unavailable." });
  }
  function cooldown(error: unknown) {
    return error instanceof ApiFailure ? Date.now() + Math.max(0, error.retryAfter) * 1000 : 0;
  }
  async function open(bundleId: string | null, proposalId: string, initialProposal?: ProposalView) {
    const state = store.snapshot;
    if (state.action === "submitting" || state.action === "uncertain" || Date.now() < state.retryAt)
      return;
    if (state.proposalId && state.proposalId !== proposalId) return;
    const op = begin("read");
    if (!op) return;
    publish({ ...state, tag: "loading", bundleId, proposalId, readOnly: !writable(), error: null });
    try {
      const proposal =
        initialProposal ??
        (await getProposal(auth.request, op.scope.ledgerId, proposalId, op.controller.signal));
      if (!current("read", op)) return;
      if (proposal.id !== proposalId || proposal.evidence_bundle_id !== bundleId) {
        unavailable();
        return;
      }
      publish({
        ...store.snapshot,
        tag: "ready",
        proposal,
        readOnly: !writable(),
        action: "idle",
        error: null,
        retryAt: 0,
      });
    } catch (error) {
      if (!current("read", op) || denied(error, op)) return;
      if (error instanceof ApiFailure && error.status === 404) {
        unavailable();
        return;
      }
      publish({
        ...store.snapshot,
        tag: "failed",
        error: "The proposal could not be loaded.",
        retryAt: cooldown(error),
      });
    } finally {
      operations.finish("read", op);
    }
  }
  function initializeDraft(categories: Category[]) {
    const state = store.snapshot;
    if (state.tag !== "ready" || !state.proposal || state.draft) return;
    const draft = proposalDraft(state.proposal, categories);
    publish({ ...state, draft, initial: draft });
  }
  function updateDraft(draft: Draft) {
    const state = store.snapshot;
    if (
      !writable() ||
      state.action !== "idle" ||
      state.proposal?.status !== "pending" ||
      !state.draft ||
      draft.initialFields !== state.draft.initialFields
    )
      return;
    publish({ ...state, draft, errors: {} });
  }
  async function perform(submitted: Submitted): Promise<TransactionDetail | boolean | null> {
    if (!writable() || operations.has("write") || Date.now() < store.snapshot.retryAt) return null;
    const op = begin("write");
    if (!op) return null;
    operations.cancel("read");
    publish({ ...store.snapshot, action: "submitting", submitted, error: null, errors: {} });
    try {
      const response =
        submitted.kind === "accept"
          ? await acceptProposal(
              auth.request,
              op.scope.ledgerId,
              submitted.proposalId,
              JSON.parse(submitted.body!),
              op.controller.signal,
            )
          : await rejectProposal(
              auth.request,
              op.scope.ledgerId,
              submitted.proposalId,
              op.controller.signal,
            );
      if (!current("write", op)) return null;
      if (
        submitted.kind === "reject" &&
        "evidence_bundle_id" in response &&
        (response.evidence_bundle_id !== store.snapshot.bundleId || response.status !== "rejected")
      )
        throw new ApiFailure("contract");
      const result = submitted.kind === "accept" ? (response as TransactionDetail) : null;
      publish({
        ...store.snapshot,
        action: "settled",
        draft: null,
        initial: null,
        submitted: null,
        result,
        error: null,
        retryAt: 0,
        ...(submitted.kind === "reject" ? { proposal: response as ProposalView } : {}),
      });
      return result ?? true;
    } catch (error) {
      if (!current("write", op) || denied(error, op)) return null;
      if (error instanceof ApiFailure && error.status === 404) {
        unavailable();
        return null;
      }
      if (error instanceof ApiFailure && error.status === 409) {
        publish({
          ...store.snapshot,
          action: "conflict",
          submitted: null,
          error: "This proposal changed elsewhere. Reload its status before continuing.",
          retryAt: 0,
        });
        return null;
      }
      if (
        error instanceof ApiFailure &&
        error.kind === "http" &&
        [400, 413, 415, 422].includes(error.status ?? 0)
      ) {
        publish({
          ...store.snapshot,
          action: "idle",
          submitted: null,
          error: "Review the transaction before accepting this proposal.",
          retryAt: 0,
        });
        return null;
      }
      // A failed response is not proof that the server did not commit.
      publish({
        ...store.snapshot,
        action: "uncertain",
        error:
          submitted.kind === "accept"
            ? "Acceptance may have succeeded. Check acceptance before making changes."
            : "Rejection could not be confirmed. Retry rejection to check the outcome.",
        retryAt: cooldown(error),
      });
      return null;
    } finally {
      operations.finish("write", op);
    }
  }
  function canAct() {
    const s = store.snapshot;
    return (
      writable() && s.tag === "ready" && s.proposal?.status === "pending" && s.action === "idle"
    );
  }
  function confirmItems(items: ItemConfirmation[]) {
    const s = store.snapshot;
    if (
      !canAct() ||
      !s.proposal ||
      !ItemConfirmationsSchema.safeParse(items).success ||
      items.some((item) => !s.proposal!.candidate.items[item.item_order])
    )
      return;
    const confirmed = new Map(s.confirmedItems.map((item) => [item.item_order, item]));
    for (const item of items) confirmed.set(item.item_order, item);
    publish({
      ...s,
      confirmedItems: [...confirmed.values()].sort((a, b) => a.item_order - b.item_order),
    });
  }
  async function accept(refs: ReferenceState) {
    const s = store.snapshot;
    if (!canAct() || !s.draft || !s.proposalId) return null;
    const body = serializeCreate(s.draft, refs);
    if (body.tag !== "valid") {
      if (body.tag === "invalid") publish({ ...s, errors: body.errors });
      return null;
    }
    if (
      s.confirmedItems.some(
        (item) =>
          item.category_id !== null &&
          (refs.categories.tag !== "ready" ||
            !refs.categories.data.some(
              (category) => category.id === item.category_id && category.is_active,
            )),
      )
    ) {
      publish({ ...s, error: "Choose an active category for each confirmed item." });
      return null;
    }
    const json = s.confirmedItems.length ? { ...body.json, items: s.confirmedItems } : body.json;
    const result = await perform(
      Object.freeze({ kind: "accept", proposalId: s.proposalId, body: JSON.stringify(json) }),
    );
    return result && typeof result === "object" ? result : null;
  }
  async function reject() {
    const s = store.snapshot;
    return canAct() && s.proposalId
      ? perform(Object.freeze({ kind: "reject", proposalId: s.proposalId, body: null }))
      : null;
  }
  function retryAction() {
    const s = store.snapshot;
    return s.action === "uncertain" && s.submitted ? perform(s.submitted) : Promise.resolve(null);
  }
  function close() {
    if (store.snapshot.action === "submitting") return false;
    operations.cancelAll();
    publish(closedReview);
    return true;
  }
  return {
    getSnapshot: store.getSnapshot,
    subscribe: store.subscribe,
    open,
    initializeDraft,
    updateDraft,
    confirmItems,
    accept,
    reject,
    retryAction,
    close,
    connect() {
      connected = true;
      sync();
      const off = scope.subscribe(sync);
      return () => {
        connected = false;
        off();
        purge();
      };
    },
  };
}
