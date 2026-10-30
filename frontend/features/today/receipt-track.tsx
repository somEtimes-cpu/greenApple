"use client";

import { useLayoutEffect, useRef } from "react";
import { springLinear, springSettle, springs } from "../../lib/motion";
import { useWorkspaceScope } from "../transactions/workspace";

const lastStages = new Map<string, number>();
const activeTracks = new Set<() => void>();
const timing = {
  duration: springSettle(springs.gentle) * 1000,
  easing: springLinear(springs.gentle),
};

export function purgeReceiptTracks() {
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
    <div className="today-track-bar" aria-hidden="true">
      <div className="today-track-fill" ref={fill} />
    </div>
  );
}
