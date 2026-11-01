"use client";

import { Button } from "../../components/ui/button";
import { Dialog } from "../../components/ui/dialog";
import { InlineNotice } from "../../components/ui/inline-notice";

export function PageControls({
  label,
  cursor,
  next,
  disabled,
  read,
}: {
  label: string;
  cursor?: string;
  next?: string | null;
  disabled?: boolean;
  read: (cursor?: string) => void;
}) {
  return (
    <div className="learned-actions">
      <Button variant="quiet" disabled={disabled} onClick={() => read(cursor)}>
        Refresh {label}
      </Button>
      {cursor && (
        <Button variant="quiet" disabled={disabled} onClick={() => read()}>
          First {label}
        </Button>
      )}
      {next && (
        <Button disabled={disabled} onClick={() => read(next)}>
          Next {label}
        </Button>
      )}
    </div>
  );
}
export function DeleteConfirmation({
  kind,
  name,
  busy,
  disabled,
  error,
  fallbackFocus,
  onClose,
  onConfirm,
}: {
  kind: "rule" | "mapping";
  name: string;
  busy: boolean;
  disabled: boolean;
  error: string;
  fallbackFocus: HTMLElement | null;
  onClose: () => void;
  onConfirm: () => void;
}) {
  return (
    <Dialog
      open
      title={`Delete ${kind}?`}
      fallbackFocus={fallbackFocus}
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <p>Remove {name} from future suggestions? Past transactions are not changed.</p>
      <p className="field-help">New confirmations can teach this {kind} again.</p>
      {error && <InlineNotice tone="error">{error}</InlineNotice>}
      <div className="learned-actions">
        <Button disabled={busy} onClick={onClose}>
          Cancel
        </Button>
        <Button variant="danger" disabled={disabled} onClick={onConfirm}>
          {busy ? "Deleting…" : `Delete ${kind}`}
        </Button>
      </div>
    </Dialog>
  );
}
