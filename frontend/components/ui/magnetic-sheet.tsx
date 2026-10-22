"use client";
import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type PointerEvent,
  type SyntheticEvent,
} from "react";
import { Sheet } from "./dialog";
import { springs, springSettle, springLinear } from "../../lib/motion";

export function reviewDetents(available: number) {
  const full = Math.max(0, available);
  // Peek keeps the header, size control and Accept/Reject footer visible.
  const peek = Math.min(264, full);
  return [...new Set([peek, Math.max(peek, 0.55 * full), full])];
}
export function nearestDetent(stops: number[], height: number, velocity: number) {
  const projected = height + velocity * springs.snappy.response;
  return stops.reduce(
    (best, h, i) => (Math.abs(h - projected) < Math.abs(stops[best] - projected) ? i : best),
    0,
  );
}
const motion = {
  // Duration and easing derived from spring, shared with D2 panel entry.
  "--panel-duration": `${springSettle(springs.snappy)}s`,
  "--panel-ease": springLinear(springs.snappy),
} as CSSProperties;
type Drag = {
  pointer: number;
  start: number;
  y: number;
  time: number;
  height: number;
  velocity: number;
};
export function MagneticSheet({
  children,
  className = "",
  style,
  ...props
}: Omit<Parameters<typeof Sheet>[0], "presentation">) {
  const sizing = useRef<HTMLDivElement>(null);
  const grip = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const [viewport, setViewport] = useState({
    height: typeof window === "undefined" ? 800 : window.innerHeight - 12,
    bottom: 0,
  });
  const [reduced, setReduced] = useState(false);
  const [desktop, setDesktop] = useState(false);
  const [stop, setStop] = useState(1);
  const [dragHeight, setDragHeight] = useState<number | null>(null);
  const stops = reviewDetents(viewport.height);
  const selected = Math.min(stop, stops.length - 1);
  useEffect(() => {
    const preference = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    const breakpoint = window.matchMedia?.("(min-width: 1024px)");
    function measure() {
      const vv = window.visualViewport;
      const safe = parseFloat(getComputedStyle(sizing.current!).paddingBottom) || 0;
      setViewport({
        height: Math.max(0, (vv?.height ?? window.innerHeight) - 12 - safe),
        bottom: Math.max(
          0,
          window.innerHeight - (vv ? vv.offsetTop + vv.height : window.innerHeight),
        ),
      });
    }
    function preferences() {
      setReduced(!!preference?.matches);
      setDesktop(!!breakpoint?.matches);
      if (drag.current) setStop(drag.current.start);
      drag.current = null;
      setDragHeight(null);
    }
    preferences();
    measure();
    preference?.addEventListener("change", preferences);
    breakpoint?.addEventListener("change", preferences);
    const target = window.visualViewport ?? window;
    target.addEventListener("resize", measure);
    return () => {
      preference?.removeEventListener("change", preferences);
      breakpoint?.removeEventListener("change", preferences);
      target.removeEventListener("resize", measure);
    };
  }, []);
  function finish(event: PointerEvent<HTMLDivElement>, cancelled = false) {
    const active = drag.current;
    if (!active || event.pointerId !== active.pointer) return;
    drag.current = null;
    setStop(cancelled ? active.start : nearestDetent(stops, active.height, active.velocity));
    setDragHeight(null);
    if (event.currentTarget.hasPointerCapture?.(active.pointer))
      event.currentTarget.releasePointerCapture(active.pointer);
  }
  return (
    <Sheet
      {...props}
      className={`magnetic-sheet glass glass-strong ${className}`}
      style={
        {
          ...motion,
          ...style,
          "--review-height": `${Math.max(stops[0], Math.min(stops.at(-1)!, dragHeight ?? stops[selected]))}px`,
          "--review-bottom": `${viewport.bottom}px`,
          ...(dragHeight !== null || reduced ? { transition: "none" } : {}),
        } as CSSProperties
      }
    >
      <div ref={sizing} className="review-sizing">
        <div
          ref={grip}
          className="review-grip"
          aria-hidden="true"
          data-disabled={reduced || desktop}
          data-dragging={dragHeight !== null}
          onPointerDown={(event) => {
            if (reduced || desktop || !event.isPrimary || event.button !== 0 || drag.current)
              return;
            const height =
              sizing.current?.closest("dialog")?.getBoundingClientRect().height || stops[selected];
            drag.current = {
              pointer: event.pointerId,
              start: selected,
              y: event.clientY,
              time: event.timeStamp,
              height,
              velocity: 0,
            };
            event.currentTarget.setPointerCapture(event.pointerId);
            setDragHeight(height);
          }}
          onPointerMove={(event) => {
            const active = drag.current;
            if (!active || event.pointerId !== active.pointer) return;
            const dy = active.y - event.clientY;
            const dt = event.timeStamp - active.time;
            active.velocity = dt > 0 ? (dy / dt) * 1000 : active.velocity;
            active.height = Math.max(stops[0], Math.min(stops.at(-1)!, active.height + dy));
            active.y = event.clientY;
            active.time = event.timeStamp;
            setDragHeight(active.height);
          }}
          onPointerUp={(event) => finish(event)}
          onPointerCancel={(event) => finish(event, true)}
          onLostPointerCapture={(event) => finish(event, true)}
        >
          <span />
        </div>
        <label>
          Review size{" "}
          <select
            value={selected}
            onChange={(event) => {
              drag.current = null;
              setDragHeight(null);
              setStop(Number(event.target.value));
            }}
          >
            {stops.map((_, i) => (
              <option key={i} value={i}>
                {stops.length === 1 ? "Full" : ["Peek", "Half", "Full"][i]}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div
        className="review-content"
        // React bubbles cancel synthetically, although its div typings omit the handler.
        {...{ onCancel: (event: SyntheticEvent) => event.stopPropagation() }}
        onFocusCapture={(event) => {
          if (desktop || !event.target.matches("input,textarea,select")) return;
          setStop(stops.length - 1);
          const control = event.target;
          requestAnimationFrame(() => {
            if (control.isConnected)
              control.scrollIntoView?.({ block: "nearest", behavior: "instant" });
          });
        }}
      >
        {children}
      </div>
    </Sheet>
  );
}
