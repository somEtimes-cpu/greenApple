"use client";

import { useEffect, useId, useRef, useState } from "react";

type Intent = "clear" | "discard_selection" | "resume_reviewed";
const copy = {
  clear: {
    title: "Clear this reference?",
    body: "This removes only the selected reference target. Your transactions stay unchanged.",
    action: "Clear reference",
  },
  discard_selection: {
    title: "Change selection and discard target draft?",
    body: "The local target draft will be lost. An earlier request may still finish. Your transaction draft stays unchanged.",
    action: "Discard target draft and change selection",
  },
  resume_reviewed: {
    title: "Use the reviewed saved reference?",
    body: "The earlier request may have succeeded, and another tab may have changed this reference. Keep your desired values with the latest saved identity. A separate Save or Clear is a new action.",
    action: "Use reviewed reference",
  },
};
export function TargetConfirmation({
  open,
  intent,
  onCancel,
  onConfirm,
  returnFocus,
  fallbackFocus,
}: {
  open: boolean;
  intent: Intent;
  onCancel: () => void;
  onConfirm: () => void | Promise<void>;
  returnFocus?: HTMLElement | null;
  fallbackFocus?: HTMLElement | null;
}) {
  const id = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const confirm = useRef<HTMLButtonElement>(null);
  const latch = useRef(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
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
      (origin?.isConnected ? origin : fallbackFocus)?.focus();
    };
  }, [open, returnFocus, fallbackFocus]);
  async function accept() {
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
  const text = copy[intent];
  return (
    <dialog
      className="target-confirmation"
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
          (document.activeElement === cancel.current ? confirm.current : cancel.current)?.focus();
      }}
    >
      <h2 id={`${id}-title`}>{text.title}</h2>
      <p id={`${id}-body`}>{text.body}</p>
      {failed && (
        <p role="alert">The confirmation could not be completed. Review the current reference.</p>
      )}
      <div className="target-actions">
        <button ref={cancel} type="button" disabled={busy} onClick={onCancel}>
          {intent === "discard_selection" ? "Keep editing" : "Cancel"}
        </button>
        <button
          ref={confirm}
          type="button"
          disabled={busy}
          onClick={() => {
            void accept();
          }}
        >
          {text.action}
        </button>
      </div>
    </dialog>
  );
}
