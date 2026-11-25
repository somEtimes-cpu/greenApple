"use client";

import { useEffect, useId, useRef, useState } from "react";

type Intent = "clear" | "discard_selection" | "resume_reviewed";
const copy = {
  clear: {
    title: "Clear this target?",
    body: "This removes the target for this month. Your transactions aren’t affected.",
    action: "Clear target",
  },
  discard_selection: {
    title: "Change selection and discard target draft?",
    body: "Your unsaved target will be lost. An earlier save may still finish.",
    action: "Discard and switch",
  },
  resume_reviewed: {
    title: "Use the latest saved target?",
    body: "Your earlier save may have gone through, or another tab may have changed this target. Your values will be kept on top of the latest saved version. Saving or clearing is a separate step.",
    action: "Use latest target",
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
      {failed && <p role="alert">Couldn’t finish that. Check the current target.</p>}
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
