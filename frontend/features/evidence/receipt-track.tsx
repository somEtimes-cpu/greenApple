"use client";

import { useLayoutEffect, useRef } from "react";
import { springLinear, springSettle, springs } from "../../lib/motion";
import type { EvidenceSummary } from "./contracts";
import { cancelReceiptMotion } from "./receipt-motion";
import { useWorkspaceScope } from "../transactions/workspace";

const lastStages = new Map<string, number>();
const activeTracks = new Set<() => void>();
const timing = {
  duration: springSettle(springs.gentle) * 1000,
  easing: springLinear(springs.gentle),
};

export function purgeReceiptTracks() {
  cancelReceiptMotion();
  lastStages.clear();
  for (const cancel of activeTracks) cancel();
}

export function ReceiptTrackScope() {
  const scope = useWorkspaceScope();
  useLayoutEffect(() => {
    purgeReceiptTracks();
    const unsubscribe = scope.subscribe(purgeReceiptTracks);
    return () => {
      unsubscribe();
      purgeReceiptTracks();
    };
  }, [scope]);
  return null;
}

export function ReceiptTrack({ bundleId, stage }: { bundleId: string; stage: number }) {
  const fill = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const previous = lastStages.get(bundleId);
    // Keep only the bounded first-page cards recently seen, never receipt content.
    lastStages.delete(bundleId);
    lastStages.set(bundleId, stage);
    if (lastStages.size > 20) lastStages.delete(lastStages.keys().next().value!);
    const preference = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    if (
      previous === undefined ||
      previous === stage ||
      preference?.matches ||
      !fill.current?.animate
    )
      return;
    const animation = fill.current.animate(
      [{ transform: `scaleX(${previous / 3})` }, { transform: `scaleX(${stage / 3})` }],
      timing,
    );
    const cancel = () => animation.cancel();
    const preferenceChanged = () => {
      if (preference?.matches) cancel();
    };
    activeTracks.add(cancel);
    preference?.addEventListener?.("change", preferenceChanged);
    return () => {
      cancel();
      activeTracks.delete(cancel);
      preference?.removeEventListener?.("change", preferenceChanged);
    };
  }, [bundleId, stage]);
  return (
    <div className="receipt-track-bar" aria-hidden="true">
      <div className="receipt-track-fill" ref={fill} />
    </div>
  );
}

export function receiptStage(bundle: Pick<EvidenceSummary, "status" | "pending_proposal_id">) {
  switch (bundle.status) {
    case "queued":
    case "preprocessing":
    case "extracting":
      return 1;
    case "interpreting":
      return 2;
    case "review_required":
      return bundle.pending_proposal_id ? 3 : null;
    default:
      return null;
  }
}

export function ReceiptStages({
  bundle,
}: {
  bundle: Pick<EvidenceSummary, "id" | "status" | "pending_proposal_id">;
}) {
  const stage = receiptStage(bundle);
  const stages = ["Reading", "Sorting", "Ready"];
  return (
    <div
      className="receipt-track"
      data-stage={stage ?? 0}
      role="img"
      aria-label={
        stage === null
          ? "Processing stage unavailable"
          : stage === 3
            ? "Ready to check"
            : `${stages[stage - 1]} the receipt`
      }
    >
      <ReceiptTrack bundleId={bundle.id} stage={stage ?? 0} />
      <ol className="mono-label" aria-hidden="true">
        {stages.map((label, index) => (
          <li key={label} data-complete={stage !== null && stage > index}>
            {label}
          </li>
        ))}
      </ol>
    </div>
  );
}
