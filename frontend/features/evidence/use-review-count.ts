"use client";

import { useEffect, useState } from "react";
import { useAuth } from "../../app/auth-provider";
import { createExternalStore } from "../../lib/external-store";
import { useWorkspaceScope } from "../transactions/workspace";
import { getEvidenceReviewCount } from "./api";

// A notification only: no count, identity or ledger is retained outside the hook.
const reviewSettled = createExternalStore(null);
export const notifyEvidenceReviewSettled = () => reviewSettled.publish();

export function useEvidenceReviewCount(activePath: string): number | null {
  const { request } = useAuth();
  const scope = useWorkspaceScope();
  const [count, setCount] = useState<number | null>(null);
  const receipts = activePath === "/evidence" || activePath.startsWith("/evidence/");
  const today = activePath === "/";
  useEffect(() => {
    // Today reads the bounded bundle list; do not add a separate decorative count request.
    if (today) return;
    let controller: AbortController | undefined;
    function refresh() {
      controller?.abort();
      setCount(null);
      const snapshot = scope.getSnapshot();
      if (snapshot.tag !== "ready") return;
      const owner = snapshot;
      const attempt = new AbortController();
      controller = attempt;
      function current() {
        const active = scope.getSnapshot();
        return (
          !attempt.signal.aborted &&
          active.tag === "ready" &&
          active.epoch === owner.epoch &&
          active.userId === owner.userId &&
          active.ledgerId === owner.ledgerId
        );
      }
      async function read() {
        try {
          const result = await getEvidenceReviewCount(request, owner.ledgerId, attempt.signal);
          if (current()) setCount(result.count);
        } catch {
          // A decorative count never changes workspace access; failure only hides the chip.
        }
      }
      void read();
    }
    const unsubscribe = scope.subscribe(refresh);
    const unsubscribeReview = reviewSettled.subscribe(refresh);
    refresh();
    return () => {
      controller?.abort();
      unsubscribe();
      unsubscribeReview();
    };
  }, [request, scope, receipts, today]);
  return today ? null : count;
}
