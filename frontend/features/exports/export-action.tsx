"use client";

import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { useAuth } from "../../app/auth-provider";
import { Button } from "../../components/ui/button";
import { Dialog } from "../../components/ui/dialog";
import { Field, Input, Select } from "../../components/ui/field";
import { ApiFailure } from "../../lib/api";
import { useWorkspaceScope, type WorkspaceScope } from "../transactions/workspace";
import { exportFilename, ExportOptionsSchema, exportTransactions } from "./api";

export function ExportAction() {
  const scope = useWorkspaceScope();
  const owner = useSyncExternalStore(scope.subscribe, scope.getSnapshot, scope.getSnapshot);
  const [opened, setOpened] = useState<WorkspaceScope | null>(null);
  if (owner.tag !== "ready") return null;
  return (
    <>
      <Button
        variant="quiet"
        onClick={(event) => {
          const menu = event.currentTarget.closest("details");
          if (menu) {
            menu.open = false;
            menu.querySelector("summary")?.focus();
          }
          setOpened(owner);
        }}
      >
        Export
      </Button>
      {opened === owner &&
        createPortal(<ExportDialog owner={owner} onClose={() => setOpened(null)} />, document.body)}
    </>
  );
}

function ExportDialog({
  owner,
  onClose,
}: {
  owner: Extract<WorkspaceScope, { tag: "ready" }>;
  onClose: () => void;
}) {
  const { request } = useAuth();
  const scope = useWorkspaceScope();
  const attempt = useRef<AbortController | null>(null);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  useEffect(() => () => attempt.current?.abort(), []);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (attempt.current || scope.getSnapshot() !== owner) return;
    const fields = new FormData(event.currentTarget);
    const options = ExportOptionsSchema.safeParse(Object.fromEntries(fields));
    if (!options.success) {
      setError("Choose a format and a valid date range, with the start on or before the end.");
      return;
    }
    const controller = new AbortController();
    attempt.current = controller;
    setPending(true);
    setError("");
    setMessage("Preparing export…");
    const current = () => !controller.signal.aborted && scope.getSnapshot() === owner;
    try {
      const blob = await exportTransactions(
        request,
        owner.ledgerId,
        options.data,
        controller.signal,
      );
      if (!current()) return;
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = exportFilename(options.data);
      try {
        document.body.append(link);
        link.click();
      } finally {
        link.remove();
        // Let the browser claim the download before releasing its private bytes.
        setTimeout(() => URL.revokeObjectURL(url), 0);
      }
      setMessage(`Download started: ${link.download}`);
    } catch (failure) {
      if (!current()) return;
      if (failure instanceof ApiFailure) {
        const reason =
          failure.kind === "unauthenticated" || failure.status === 401
            ? "authentication"
            : failure.status === 403
              ? "permission"
              : failure.status === 404
                ? "missing"
                : null;
        if (reason) {
          scope.reject(owner, reason);
          return;
        }
      }
      setMessage("");
      setError(
        failure instanceof ApiFailure && failure.status === 422
          ? "Export is too large or the date range is invalid. Choose a smaller range of up to five years."
          : failure instanceof ApiFailure && failure.status === 429
            ? "Export limit reached. Please try again later."
            : "Export could not be downloaded. Please try again.",
      );
    } finally {
      if (current()) {
        attempt.current = null;
        setPending(false);
      }
    }
  }
  return (
    <Dialog open title="Export transactions" onClose={onClose}>
      <form
        aria-label="Export transactions"
        onSubmit={(event) => void submit(event)}
        aria-busy={pending}
        className="space-y-4"
      >
        <p>
          Download transactions from {owner.ledger.name}. Choose up to five years. Voided
          transactions are excluded.
        </p>
        <Field label="Format" required>
          <Select name="format" defaultValue="csv" disabled={pending}>
            <option value="csv">CSV</option>
            <option value="json">JSON</option>
          </Select>
        </Field>
        <Field label="From date" required>
          <Input name="date_from" type="date" disabled={pending} />
        </Field>
        <Field label="To date" required>
          <Input name="date_to" type="date" disabled={pending} />
        </Field>
        <p className="field-hint">
          CSV has one row per allocation. Sum allocation amounts; transaction amounts repeat. JSON
          includes allocations, items, relations and reimbursement memberships.
        </p>
        {error && <p role="alert">{error}</p>}
        <p role="status">{message}</p>
        <Button type="submit" variant="primary" disabled={pending}>
          {pending ? "Preparing…" : "Download export"}
        </Button>
      </form>
    </Dialog>
  );
}
