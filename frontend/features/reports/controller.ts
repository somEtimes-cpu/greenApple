import { createExternalStore } from "../../lib/external-store";
import { createOperationTracker, type Operation } from "../../lib/operation-tracker";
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
};
function sameScope(left: WorkspaceScopeOwner, right: WorkspaceScopeOwner) {
  return (
    left.epoch === right.epoch && left.userId === right.userId && left.ledgerId === right.ledgerId
  );
}

export function createMonthlyReportController(auth: ReportAuth, scope: WorkspaceScopeSource) {
  const store = createExternalStore(closed);
  const { publish } = store;
  let connected = false;
  let navigation = "";
  let owner: ReadyScope | null = null;
  const operations = createOperationTracker<"request", ReadOwner>();
  const cancel = () => operations.cancel("request");
  function purge() {
    cancel();
    owner = null;
    if (store.snapshot !== closed) publish(closed);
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
  function current(read: Operation<ReadOwner>) {
    const active = authorizedScope();
    // The epoch distinguishes a restored session from an older read of the same month.
    return (
      active !== null &&
      owner !== null &&
      sameScope(read, active) &&
      sameScope(read, owner) &&
      operations.current("request", read) &&
      navigation === "/reports" &&
      store.snapshot.appliedMonth === read.month
    );
  }
  function readableScope() {
    const active = authorizedScope();
    if (!active || !owner || !sameScope(active, owner)) {
      purge();
      return null;
    }
    // Respect the server cooldown without replaying a rejected read.
    return navigation === "/reports" && Date.now() >= store.snapshot.retryAt ? owner : null;
  }
  async function read(month: MonthString, owner: ReadyScope): Promise<void> {
    const attempt = operations.begin("request", {
      epoch: owner.epoch,
      userId: owner.userId,
      ledgerId: owner.ledgerId,
      month,
    });
    publish({ ...store.snapshot, appliedMonth: month, retryAt: 0, resource: { tag: "loading" } });
    try {
      const result = await loadMonthlyReport(
        auth.request,
        attempt.ledgerId,
        month,
        attempt.controller.signal,
      );
      if (!current(attempt)) return;
      publish({ ...store.snapshot, resource: { tag: "ready", data: result } });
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
          publish({ ...store.snapshot, resource: { tag: "idle" } });
          return;
        }
      }
      const retryAt =
        error instanceof ApiFailure && error.status === 503
          ? Date.now() +
            Math.max(1, Math.min(30, Number.isFinite(error.retryAfter) ? error.retryAfter : 1)) *
              1000
          : 0;
      publish({
        ...store.snapshot,
        retryAt,
        resource: { tag: "failed", error: reportError(error) },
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
    if (navigation === "/reports" && month !== null) {
      const active = readableScope();
      if (active) void read(month, active);
    }
  }
  async function applyMonth(): Promise<boolean> {
    const active = readableScope();
    if (!active) return false;
    const parsed = MonthStringSchema.safeParse(store.snapshot.draftMonth);
    if (!parsed.success) {
      publish({ ...store.snapshot, monthError: "Enter a valid month using YYYY-MM (0001–9999)." });
      return false;
    }
    store.snapshot = { ...store.snapshot, monthError: null };
    await read(parsed.data, active);
    return true;
  }
  async function refresh(): Promise<void> {
    const active = readableScope();
    if (active && store.snapshot.appliedMonth !== null)
      await read(store.snapshot.appliedMonth, active);
  }
  function setNavigation(path: string) {
    if (path === navigation) return;
    navigation = path;
    if (path !== "/reports") {
      cancel();
      if (store.snapshot.tag === "ready" && store.snapshot.resource.tag !== "failed")
        publish({ ...store.snapshot, resource: { tag: "idle" } });
    } else if (connected) {
      reconcile();
      if (!operations.has("request")) void refresh();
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
    updateDraftMonth: (raw: string) => {
      const active = authorizedScope();
      if (!owner || !active || !sameScope(owner, active)) {
        purge();
        return;
      }
      publish({ ...store.snapshot, draftMonth: raw, monthError: null });
    },
    applyMonth,
    refresh,
    setNavigation,
  };
}
