"use client";

import { useLayoutEffect, useState, useSyncExternalStore } from "react";
import { useAuth } from "../../app/auth-provider";
import { ApiFailure } from "../../lib/api";
import { useWorkspaceScope } from "../transactions/workspace";
import { loadRangeReport } from "./range-api";
import { type ReportSelection } from "./range-contracts";

type Result = Awaited<ReturnType<typeof loadRangeReport>>;
type ReadState = { key: string; retryAt: number } & (
  { tag: "loading" } | { tag: "ready"; data: Result } | { tag: "failed"; error: string }
);
export function useRangeReport(selection: ReportSelection, retry: number) {
  const { request } = useAuth();
  const scope = useWorkspaceScope();
  const owner = useSyncExternalStore(scope.subscribe, scope.getSnapshot, scope.getSnapshot);
  const { view, period, month } = selection;
  const key = `${owner.tag === "ready" ? `${owner.epoch}:${owner.userId}:${owner.ledgerId}` : "closed"}:${view}:${period}:${month}:${retry}`;
  const [state, setState] = useState<ReadState>({ key: "", tag: "loading", retryAt: 0 });
  useLayoutEffect(() => {
    if (owner.tag !== "ready") return;
    const controller = new AbortController();
    const current = () => {
      const active = scope.getSnapshot();
      return (
        !controller.signal.aborted &&
        active.tag === "ready" &&
        active.epoch === owner.epoch &&
        active.userId === owner.userId &&
        active.ledgerId === owner.ledgerId
      );
    };
    void loadRangeReport(request, owner.ledgerId, { view, period, month }, controller.signal).then(
      (data) => {
        if (current()) setState({ key, tag: "ready", data, retryAt: 0 });
      },
      (error: unknown) => {
        if (!current()) return;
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
            scope.reject(owner, reason);
            return;
          }
        }
        const retryAt =
          error instanceof ApiFailure && error.status === 503
            ? Date.now() +
              Math.max(1, Math.min(30, Number.isFinite(error.retryAfter) ? error.retryAfter : 1)) *
                1000
            : 0;
        setState({
          key,
          tag: "failed",
          retryAt,
          error:
            error instanceof ApiFailure && error.code === "report_state_conflict"
              ? "Some saved transactions need fixing before this report can load."
              : "Couldn’t load the report.",
        });
      },
    );
    return () => controller.abort();
  }, [request, scope, owner, view, period, month, key]);
  return state.key === key ? state : { key, tag: "loading" as const, retryAt: 0 };
}
