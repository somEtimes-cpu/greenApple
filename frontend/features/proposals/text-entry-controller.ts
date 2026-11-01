import type { useAuth } from "../../app/auth-provider";
import { ApiFailure } from "../../lib/api";
import { createExternalStore } from "../../lib/external-store";
import { createOperationTracker } from "../../lib/operation-tracker";
import type { WorkspaceScope, WorkspaceScopeSource } from "../transactions/workspace";
import { createTextProposal } from "./api";
import { TextProposalInputSchema, type ProposalView } from "./contracts";

type ReadyScope = Extract<WorkspaceScope, { tag: "ready" }>;
type TextEntryState = {
  writable: boolean;
  text: string;
  busy: boolean;
  proposal: ProposalView | null;
  error: string | null;
  retryAt: number;
};
export const emptyTextEntry: TextEntryState = {
  writable: false,
  text: "",
  busy: false,
  proposal: null,
  error: null,
  retryAt: 0,
};

export function createTextEntryController(
  auth: Pick<ReturnType<typeof useAuth>, "getSnapshot" | "request">,
  scope: WorkspaceScopeSource,
) {
  const store = createExternalStore(emptyTextEntry);
  const operations = createOperationTracker<"create", { scope: ReadyScope }>();
  let connected = false;
  let owner: ReadyScope | null = null;
  function authorized() {
    const active = scope.getSnapshot();
    const identity = auth.getSnapshot();
    return connected &&
      active.tag === "ready" &&
      active.ledger.role !== "viewer" &&
      identity.tag === "authenticated" &&
      identity.me.user.id === active.userId &&
      identity.me.ledgers.some((l) => l.id === active.ledgerId && l.role !== "viewer")
      ? active
      : null;
  }
  function purge() {
    operations.cancelAll();
    owner = null;
    store.publish(emptyTextEntry);
  }
  function sync() {
    const active = authorized();
    if (active !== owner) {
      purge();
      owner = active;
      store.publish({ ...emptyTextEntry, writable: !!active });
    }
  }
  async function submit() {
    const active = authorized();
    const state = store.snapshot;
    if (!active || active !== owner || state.busy || state.proposal || Date.now() < state.retryAt)
      return;
    if (!TextProposalInputSchema.safeParse({ text: state.text }).success) {
      store.publish({ ...state, error: "Describe the transaction in 1 to 4,000 characters." });
      return;
    }
    const op = operations.begin("create", { scope: active });
    store.publish({ ...state, busy: true, error: null });
    try {
      const proposal = await createTextProposal(
        auth.request,
        active.ledgerId,
        state.text,
        op.controller.signal,
      );
      if (authorized() !== op.scope || owner !== op.scope || !operations.current("create", op))
        return;
      store.publish({ ...store.snapshot, busy: false, proposal, retryAt: 0 });
    } catch (error) {
      if (authorized() !== op.scope || owner !== op.scope || !operations.current("create", op))
        return;
      if (
        error instanceof ApiFailure &&
        (error.kind === "unauthenticated" || [401, 403, 404].includes(error.status ?? 0))
      ) {
        scope.reject(
          op.scope,
          error.status === 403 ? "permission" : error.status === 404 ? "missing" : "authentication",
        );
        purge();
        return;
      }
      const status = error instanceof ApiFailure ? error.status : undefined;
      store.publish({
        ...store.snapshot,
        busy: false,
        error:
          status === 429
            ? "Draft limit reached. Your description is still here. Please try again after the pause."
            : status === 503
              ? "Draft creation is temporarily unavailable. Try again after the pause."
              : status && [400, 413, 415, 422].includes(status)
                ? "Check the description and try again."
                : status === 502
                  ? "The description could not be interpreted. Edit it and try again."
                  : "The draft could not be confirmed. Check your connection before trying again. Retrying may create another draft; no transaction is saved until you accept.",
        retryAt:
          error instanceof ApiFailure ? Date.now() + Math.max(0, error.retryAfter) * 1000 : 0,
      });
    } finally {
      operations.finish("create", op);
    }
  }
  return {
    getSnapshot: store.getSnapshot,
    subscribe: store.subscribe,
    submit,
    updateText(text: string) {
      if (authorized() !== owner || !owner || store.snapshot.busy || store.snapshot.proposal)
        return;
      store.publish({ ...store.snapshot, text, error: null });
    },
    closeReview() {
      store.publish({ ...store.snapshot, proposal: null });
    },
    settled() {
      store.publish({ ...emptyTextEntry, writable: !!authorized() });
    },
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
