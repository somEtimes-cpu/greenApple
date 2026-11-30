"use client";

import { useLayoutEffect, useState, useSyncExternalStore } from "react";
import { z } from "zod";
import { useAuth } from "../../app/auth-provider";
import { ApiFailure } from "../../lib/api";
import { BusinessDateSchema, UUIDSchema } from "../transactions/contracts";
import { useWorkspaceScope } from "../transactions/workspace";
import { type ReportRequest } from "./api";
import {
  AggregateMagnitudeSchema as magnitude,
  AggregateSignedMoneySchema as signed,
  CurrencyReportSchema,
  MonthStringSchema,
} from "./contracts";

// The phone Reports page. The backend owns every total and every period boundary:
// today, the Monday-to-Sunday week and the month, all in the ledger's timezone.
export const GlanceSchema = z.strictObject({
  today: BusinessDateSchema,
  week_from: BusinessDateSchema,
  week_to: BusinessDateSchema,
  month: MonthStringSchema,
  month_from: BusinessDateSchema,
  month_to: BusinessDateSchema,
  previous_month: MonthStringSchema,
  currencies: z
    .array(
      z.strictObject({
        currency: CurrencyReportSchema.shape.currency,
        today_outflows: magnitude,
        week_outflows: magnitude,
        month_inflows: magnitude,
        month_outflows: magnitude,
        month_net: signed,
        previous_month_outflows: magnitude,
        month_change: signed,
        top_categories: z
          .array(
            z.strictObject({
              category_id: UUIDSchema,
              name: z.string().min(1).max(100),
              is_unclassified: z.boolean(),
              outflows: magnitude,
            }),
          )
          .max(5),
      }),
    )
    .min(1),
});
export type Glance = z.infer<typeof GlanceSchema>;

export function loadGlance(request: ReportRequest, ledgerId: string, signal: AbortSignal) {
  if (!UUIDSchema.safeParse(ledgerId).success) throw new ApiFailure("contract");
  return request({
    path: `/api/v1/ledgers/${ledgerId}/reports/glance`,
    method: "GET",
    schema: GlanceSchema,
    signal,
    cache: "no-store",
  });
}

type GlanceState =
  | { key: string; tag: "loading" }
  | { key: string; tag: "ready"; data: Glance }
  | { key: string; tag: "failed"; error: string };

export function useGlance(retry: number): GlanceState {
  const { request } = useAuth();
  const scope = useWorkspaceScope();
  const owner = useSyncExternalStore(scope.subscribe, scope.getSnapshot, scope.getSnapshot);
  const key = `${owner.tag === "ready" ? `${owner.epoch}:${owner.userId}:${owner.ledgerId}` : "closed"}:${retry}`;
  const [state, setState] = useState<GlanceState>({ key: "", tag: "loading" });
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
    void loadGlance(request, owner.ledgerId, controller.signal).then(
      (data) => {
        if (current()) setState({ key, tag: "ready", data });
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
        setState({
          key,
          tag: "failed",
          error:
            error instanceof ApiFailure && error.code === "report_state_conflict"
              ? "Some saved transactions need fixing before this report can load."
              : "Couldn’t load your totals.",
        });
      },
    );
    return () => controller.abort();
  }, [request, scope, owner, key]);
  return state.key === key ? state : { key, tag: "loading" };
}
