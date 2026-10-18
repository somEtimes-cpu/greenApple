"use client";

import { useEffect, useId, useRef, type ReactNode } from "react";
import { Button } from "./button";

export function Dialog({ open, title, children, onClose, fallbackFocus, presentation = "dialog", hideTitle = false }: {
  open: boolean; title: string; children: ReactNode; onClose: () => void; fallbackFocus?: HTMLElement | null; presentation?: "dialog" | "sheet"; hideTitle?: boolean;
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
    return () => { if (dialog.open) dialog.close(); (origin?.isConnected ? origin : fallbackFocus)?.focus(); };
  }, [open, fallbackFocus]);
  return <dialog ref={ref} className={`ui-dialog ui-${presentation}`} aria-label={hideTitle ? title : undefined} aria-labelledby={hideTitle ? undefined : titleId} onCancel={(event) => { event.preventDefault(); onClose(); }}>
    <div className="ui-dialog-heading">{!hideTitle && <h2 id={titleId}>{title}</h2>}<Button ref={closeButton} variant="quiet" aria-label="Close dialog" onClick={onClose}>Close</Button></div>
    {children}
  </dialog>;
}

export function Sheet(props: Omit<Parameters<typeof Dialog>[0], "presentation">) {
  return <Dialog {...props} presentation="sheet" />;
}
