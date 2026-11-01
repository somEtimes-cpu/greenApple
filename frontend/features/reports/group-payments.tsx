"use client";

import { useEffect, useId, useRef, useState } from "react";
import Link from "next/link";
import { Button } from "../../components/ui/button";
import { useAuth } from "../../app/auth-provider";
import { ApiFailure } from "../../lib/api";
import { useReadCooldown, useWorkspaceScope } from "../transactions/workspace";
import { getClaim } from "../reimbursements/api";
import type { GroupDetail } from "../reimbursements/contracts";

export function GroupPayments({ groupId }: { groupId: string }) {
  const { request } = useAuth();
  const scope = useWorkspaceScope();
  const panelId = useId();
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState<string>();
  const [retry, setRetry] = useState(0);
  const [result, setResult] = useState<GroupDetail>();
  const [failed, setFailed] = useState(false);
  const [retryAt, setRetryAt] = useState(0);
  const cooldown = useRef(0);
  const cooling = useReadCooldown(retryAt);
  useEffect(() => {
    if (!open || Date.now() < cooldown.current) return;
    const owner = scope.getSnapshot();
    if (owner.tag !== "ready") return;
    const controller = new AbortController();
    const unsubscribe = scope.subscribe(() => {
      controller.abort();
      setResult(undefined);
    });
    void getClaim(
      (options) => request({ ...options, signal: controller.signal }),
      owner.ledgerId,
      groupId,
      { payment_cursor: cursor },
    ).then(
      (data) => {
        if (!controller.signal.aborted) {
          setResult(data);
          setFailed(false);
          cooldown.current = 0;
          setRetryAt(0);
        }
      },
      (error: unknown) => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiFailure) {
          const reason =
            error.kind === "unauthenticated" || error.status === 401
              ? "authentication"
              : error.status === 403
                ? "permission"
                : null;
          if (reason) {
            scope.reject(owner, reason);
            return;
          }
          if (error.status === 503) {
            cooldown.current =
              Date.now() +
              Math.max(1, Math.min(30, Number.isFinite(error.retryAfter) ? error.retryAfter : 1)) *
                1000;
            setRetryAt(cooldown.current);
          }
        }
        setFailed(true);
      },
    );
    return () => {
      controller.abort();
      unsubscribe();
    };
  }, [request, scope, groupId, open, cursor, retry]);
  return (
    <div>
      <Button
        variant="quiet"
        className="report-disclosure"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((value) => !value)}
      >
        <span aria-hidden="true">{open ? "▾" : "▸"}</span>
        Payment transactions for reimbursement group
      </Button>
      <div id={panelId} hidden={!open}>
        {open && (
          <>
            <p>
              <Link href={`/reimbursements/${groupId}`}>
                {result?.name ?? "Reimbursement group"}
              </Link>
              . Payments are pooled across its expenses.
            </p>
            {failed ? (
              <div role="alert">
                Payments could not be loaded.{" "}
                <button
                  type="button"
                  aria-disabled={cooling}
                  onClick={() => {
                    if (!cooling) {
                      setFailed(false);
                      setRetry((n) => n + 1);
                    }
                  }}
                >
                  Retry payments
                </button>
              </div>
            ) : !result ? (
              <p>Loading payments…</p>
            ) : (
              <>
                <ul>
                  {result.payments
                    .filter((p) => p.active && p.counterpart.transaction_kind !== "transfer")
                    .map((p) => (
                      <li key={p.transaction_id}>
                        <Link href={`/transactions/${p.transaction_id}`}>
                          Payment transaction, {p.counterpart.occurred_on}
                        </Link>
                      </li>
                    ))}
                </ul>
                {result.next_payment_cursor && (
                  <button
                    type="button"
                    onClick={() => {
                      setCursor(result.next_payment_cursor!);
                      setResult(undefined);
                    }}
                  >
                    Next payments
                  </button>
                )}
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}
