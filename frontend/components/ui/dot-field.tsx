"use client";

import { useSyncExternalStore } from "react";

function subscribe(onChange: () => void) {
  document.addEventListener("visibilitychange", onChange);
  return () => document.removeEventListener("visibilitychange", onChange);
}

function isHidden() {
  return document.visibilityState === "hidden";
}

function serverHidden() {
  return false;
}

export function DotField() {
  const hidden = useSyncExternalStore(subscribe, isHidden, serverHidden);
  return (
    <div className="dot-field" aria-hidden="true" data-paused={hidden ? "" : undefined}>
      <div className="dot-field-glow" />
      <div className="dot-field-grid" />
      <svg viewBox="0 0 1440 900" preserveAspectRatio="xMidYMid slice" focusable="false">
        <path
          className="dot-field-trail"
          d="M-40 720C260 560 420 860 720 700S1180 520 1500 640"
          fill="none"
          stroke="#8C929C"
          strokeWidth="3"
          strokeLinecap="round"
          strokeDasharray="0 12"
          opacity="0.55"
        />
        <path
          className="dot-field-trail dot-field-trail-slow"
          d="M1480 140C1180 260 1060 40 780 160S300 300-60 180"
          fill="none"
          stroke="#8C929C"
          strokeWidth="3"
          strokeLinecap="round"
          strokeDasharray="0 12"
          opacity="0.4"
        />
      </svg>
    </div>
  );
}
