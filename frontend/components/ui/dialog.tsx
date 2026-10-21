"use client";

import {
  useEffect,
  useId,
  useRef,
  type CSSProperties,
  type KeyboardEventHandler,
  type ReactNode,
} from "react";
import { Button } from "./button";

export function Dialog({
  open,
  title,
  children,
  onClose,
  fallbackFocus,
  presentation = "dialog",
  hideTitle = false,
  onKeyDown,
  className = "",
  style,
}: {
  open: boolean;
  title: string;
  children: ReactNode;
  onClose: () => void;
  fallbackFocus?: HTMLElement | null;
  presentation?: "dialog" | "sheet";
  hideTitle?: boolean;
  onKeyDown?: KeyboardEventHandler<HTMLDialogElement>;
  className?: string;
  style?: CSSProperties;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  useEffect(() => {
    if (!open) return;
    const dialog = ref.current!;
    const origin = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    dialog.showModal();
    closeButton.current?.focus();
    return () => {
      if (dialog.open) dialog.close();
      (origin?.isConnected ? origin : fallbackFocus)?.focus();
    };
  }, [open, fallbackFocus]);
  const handleKeyDown: KeyboardEventHandler<HTMLDialogElement> = (event) => {
    onKeyDown?.(event);
    const dialog = event.currentTarget;
    if (
      event.key !== "Tab" ||
      event.defaultPrevented ||
      !(event.target instanceof Element) ||
      event.target.closest("dialog") !== dialog
    )
      return;
    const controls = Array.from(
      dialog.querySelectorAll<HTMLElement>(
        "button, a[href], input, select, textarea, summary, [tabindex]",
      ),
    ).filter(
      (control) =>
        control.tabIndex >= 0 &&
        !control.matches(":disabled") &&
        !control.closest("[hidden], [inert]") &&
        control.getClientRects().length > 0 &&
        getComputedStyle(control).visibility === "visible",
    );
    const first = controls[0];
    const last = controls.at(-1);
    if (!first || !last) return;
    const boundary = event.shiftKey ? first : last;
    if (document.activeElement === boundary || document.activeElement === dialog) {
      // Native modal inertness still permits Tab to reach browser chrome at the edges.
      event.preventDefault();
      (event.shiftKey ? last : first).focus();
    }
  };
  return (
    <dialog
      ref={ref}
      className={`ui-dialog ui-${presentation} ${className}`}
      style={style}
      aria-label={hideTitle ? title : undefined}
      aria-labelledby={hideTitle ? undefined : titleId}
      onKeyDown={handleKeyDown}
      onCancel={(event) => {
        event.preventDefault();
        event.stopPropagation();
        onClose();
      }}
    >
      <div className="ui-dialog-heading">
        {!hideTitle && <h2 id={titleId}>{title}</h2>}
        <Button ref={closeButton} variant="quiet" aria-label="Close dialog" onClick={onClose}>
          Close
        </Button>
      </div>
      {children}
    </dialog>
  );
}

export function Sheet(props: Omit<Parameters<typeof Dialog>[0], "presentation">) {
  return <Dialog {...props} presentation="sheet" />;
}
