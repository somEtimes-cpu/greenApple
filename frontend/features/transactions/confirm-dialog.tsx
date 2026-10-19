"use client";
import { useEffect, useId, useRef, useState } from "react";

const copy = {
  void: {
    title: "Void this transaction?",
    body: "This keeps the transaction in your history and marks it voided. You cannot restore it through this app.",
    action: "Void transaction",
  },
  discard: {
    title: "Discard this draft?",
    body: "Your unsaved changes will be lost.",
    action: "Discard draft",
  },
  resend: {
    title: "Save as another transaction?",
    body: "This may create a duplicate. Save this draft as another transaction?",
    action: "Save as another transaction",
  },
  patch: {
    title: "Save these changes again?",
    body: "The earlier save may have succeeded. Review the latest saved version. Saving again may overwrite changes from another tab.",
    action: "Save reviewed changes",
  },
};
export function ConfirmDialog({
  open,
  intent,
  onCancel,
  onConfirm,
  returnFocus,
  fallbackFocus,
  discardTarget = "draft",
}: {
  open: boolean;
  intent: keyof typeof copy;
  onCancel: () => void;
  onConfirm: () => void | Promise<void>;
  returnFocus?: HTMLElement | null;
  fallbackFocus?: HTMLElement | null;
  discardTarget?: "draft" | "allocations";
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const action = useRef<HTMLButtonElement>(null);
  const latch = useRef(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const id = useId();
  const text =
    intent === "discard" && discardTarget === "allocations"
      ? {
          title: "Discard these allocations?",
          body: "This removes the current allocation rows. The transaction total stays unchanged.",
          action: "Discard allocations",
        }
      : copy[intent];
  useEffect(() => {
    if (!open) return;
    const element = dialog.current!;
    const origin =
      returnFocus ??
      (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    element.showModal();
    cancel.current?.focus();
    return () => {
      if (element.open) element.close();
      const target = origin?.isConnected
        ? origin
        : fallbackFocus?.isConnected
          ? fallbackFocus
          : (document.querySelector<HTMLElement>("main h1[tabindex]") ??
            document.querySelector<HTMLElement>("main button, main a"));
      target?.focus();
    };
  }, [open, returnFocus, fallbackFocus]);
  async function confirm() {
    if (latch.current) return;
    latch.current = true;
    setBusy(true);
    setFailed(false);
    try {
      await onConfirm();
    } catch {
      setFailed(true);
    } finally {
      latch.current = false;
      setBusy(false);
    }
  }
  return (
    <dialog
      ref={dialog}
      aria-labelledby={`${id}-title`}
      aria-describedby={`${id}-body`}
      aria-busy={busy}
      onCancel={(event) => {
        event.preventDefault();
        if (!latch.current) onCancel();
      }}
      onKeyDown={(event) => {
        if (event.key !== "Tab") return;
        event.preventDefault();
        if (!latch.current)
          (document.activeElement === cancel.current ? action.current : cancel.current)?.focus();
      }}
    >
      <h2 id={`${id}-title`}>{text.title}</h2>
      <p id={`${id}-body`}>{text.body}</p>
      {failed && <p role="alert">Confirmation could not be completed. Review the current state.</p>}
      <button ref={cancel} type="button" disabled={busy} onClick={onCancel}>
        Cancel
      </button>
      <button
        ref={action}
        type="button"
        disabled={busy}
        onClick={() => {
          void confirm();
        }}
      >
        {text.action}
      </button>
    </dialog>
  );
}
