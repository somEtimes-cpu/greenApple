import type { useAuth } from "../../app/auth-provider";
import { ApiFailure } from "../../lib/api";
import type {
  WorkspaceScope,
  WorkspaceScopeOwner,
  WorkspaceScopeSource,
} from "../transactions/workspace";
import { loadMonthlyReport, reportError } from "./api";
import {
  MonthStringSchema,
  monthForLedger,
  type MonthString,
  type MonthlyReport,
} from "./contracts";

export type ReportAuth = Pick<ReturnType<typeof useAuth>, "getSnapshot" | "request">;
export type ReportResource =
  | { tag: "idle" | "loading" }
  | { tag: "ready"; data: MonthlyReport }
  | { tag: "failed"; error: string };
export type ReportState = {
  tag: "closed" | "ready";
  draftMonth: string;
  appliedMonth: MonthString | null;
  monthError: string | null;
  retryAt: number;
  resource: ReportResource;
};
const closed: ReportState = {
  tag: "closed",
  draftMonth: "",
  appliedMonth: null,
  monthError: null,
  retryAt: 0,
  resource: { tag: "idle" },
};
type ReadyScope = Extract<WorkspaceScope, { tag: "ready" }>;
type ReadOwner = WorkspaceScopeOwner & {
  month: MonthString;
  sequence: number;
  controller: AbortController;
};
function sameScope(left: WorkspaceScopeOwner, right: WorkspaceScopeOwner) {
  return (
    left.epoch === right.epoch && left.userId === right.userId && left.ledgerId === right.ledgerId
  );
}

export function createMonthlyReportController(auth: ReportAuth, scope: WorkspaceScopeSource) {
  let state = closed;
  let connected = false;
  let navigation = "";
  let owner: ReadyScope | null = null;
  let sequence = 0;
  let operation: ReadOwner | null = null;
  const listeners = new Set<() => void>();
  function publish(next: ReportState) {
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
    owner = null;
    if (state !== closed) publish(closed);
  }
  function authorizedScope(): ReadyScope | null {
    if (!connected) return null;
    const current = scope.getSnapshot();
    const identity = auth.getSnapshot();
    return current.tag === "ready" &&
      identity.tag === "authenticated" &&
      identity.me.user.id === current.userId &&
      identity.me.ledgers.some((ledger) => ledger.id === current.ledgerId)
      ? current
      : null;
  }
  function current(read: ReadOwner) {
    const active = authorizedScope();
    return (
      active !== null &&
      owner !== null &&
      sameScope(read, active) &&
      sameScope(read, owner) &&
      read.sequence === sequence &&
      operation === read &&
      !read.controller.signal.aborted &&
      navigation === "/reports" &&
      state.appliedMonth === read.month
    );
  }
  function canRead() {
    const active = authorizedScope();
    if (!active || !owner || !sameScope(active, owner)) {
      purge();
      return false;
    }
    return navigation === "/reports" && Date.now() >= state.retryAt;
  }
  async function read(month: MonthString): Promise<void> {
    if (!canRead() || !owner) return;
    cancel();
    const attempt: ReadOwner = {
      epoch: owner.epoch,
      userId: owner.userId,
      ledgerId: owner.ledgerId,
      month,
      sequence,
      controller: new AbortController(),
    };
    operation = attempt;
    publish({ ...state, appliedMonth: month, retryAt: 0, resource: { tag: "loading" } });
    try {
      const result = await loadMonthlyReport(
        auth.request,
        attempt.ledgerId,
        month,
        attempt.controller.signal,
      );
      if (!current(attempt)) return;
      publish({ ...state, resource: { tag: "ready", data: result } });
    } catch (error) {
      if (!current(attempt)) return;
      if (error instanceof ApiFailure) {
        const reason =
          error.kind === "unauthenticated" || error.status === 401
            ? "authentication"
            : error.status === 403
              ? "permission"
              : error.status === 404
                ? "missing"
                : null;
        if (reason) {
          scope.reject(attempt, reason);
          return;
        }
        if (error.kind === "cancelled") {
          publish({ ...state, resource: { tag: "idle" } });
          return;
        }
      }
      const retryAt =
        error instanceof ApiFailure && error.status === 503
          ? Date.now() +
            Math.max(1, Math.min(30, Number.isFinite(error.retryAfter) ? error.retryAfter : 1)) *
              1000
          : 0;
      publish({ ...state, retryAt, resource: { tag: "failed", error: reportError(error) } });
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
    if (owner && sameScope(owner, active)) return;
    cancel();
    owner = active;
    let month: MonthString | null = null;
    try {
      month = monthForLedger(new Date(), active.ledger.timezone);
    } catch {
      /* An explicit month remains usable without a timezone fallback. */
    }
    publish({
      tag: "ready",
      draftMonth: month ?? "",
      appliedMonth: month,
      monthError:
        month === null ? "The ledger timezone could not be used. Enter a month to continue." : null,
      retryAt: 0,
      resource: { tag: "idle" },
    });
    if (navigation === "/reports" && month !== null) void read(month);
  }
  async function applyMonth(): Promise<boolean> {
    if (!canRead()) return false;
    const parsed = MonthStringSchema.safeParse(state.draftMonth);
    if (!parsed.success) {
      publish({ ...state, monthError: "Enter a valid month using YYYY-MM (0001–9999)." });
      return false;
    }
    state = { ...state, monthError: null };
    await read(parsed.data);
    return true;
  }
  async function refresh(): Promise<void> {
    if (canRead() && state.appliedMonth !== null) await read(state.appliedMonth);
  }
  function setNavigation(path: string) {
    if (path === navigation) return;
    navigation = path;
    if (path !== "/reports") {
      cancel();
      if (state.tag === "ready" && state.resource.tag !== "failed")
        publish({ ...state, resource: { tag: "idle" } });
    } else if (connected) {
      reconcile();
      if (operation === null) void refresh();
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
    updateDraftMonth: (raw: string) => {
      const active = authorizedScope();
      if (!owner || !active || !sameScope(owner, active)) {
        purge();
        return;
      }
      publish({ ...state, draftMonth: raw, monthError: null });
    },
    applyMonth,
    refresh,
    setNavigation,
  };
}
