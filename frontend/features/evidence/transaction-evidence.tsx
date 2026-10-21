"use client";

import { useRef, useState } from "react";
import { Button } from "../../components/ui/button";
import { Dialog, Sheet } from "../../components/ui/dialog";
import { InlineNotice } from "../../components/ui/inline-notice";
import type { EvidenceSummary } from "./contracts";
import { EvidenceImage, ImageViewer } from "./evidence-view";
import { EvidenceProvider, useEvidence } from "./provider";

function BundleLabel({ bundle }: { bundle: EvidenceSummary }) {
  const { state } = useEvidence();
  return (
    <span className="evidence-tile-meta">
      <strong>{bundle.title || "Evidence bundle"}</strong>
      <span>
        {bundle.file_count} {bundle.file_count === 1 ? "file" : "files"} ·{" "}
        <time dateTime={bundle.created_at}>
          {new Intl.DateTimeFormat(undefined, {
            timeZone: state.timezone,
            dateStyle: "medium",
          }).format(new Date(bundle.created_at))}
        </time>
      </span>
    </span>
  );
}
function EvidenceSection({ editable }: { editable: boolean }) {
  const {
    state,
    refreshAttachments,
    refresh,
    attachBundle,
    detachBundle,
    openBundle,
    select,
    getSnapshot,
  } = useEvidence();
  const [picker, setPicker] = useState(false);
  const [detach, setDetach] = useState<EvidenceSummary | null>(null);
  const [fallbackFocus, setFallbackFocus] = useState<HTMLElement | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  if (state.tag !== "ready") return null;
  const writable = editable && !state.readOnly;
  const attachments = state.attachments.tag === "ready" ? state.attachments.data : null;
  return (
    <section className="transaction-evidence" aria-label="Transaction evidence">
      <div className="section-heading">
        <h2 ref={heading} tabIndex={-1}>
          Receipts
        </h2>
        {writable && (
          <Button
            variant="quiet"
            disabled={!attachments || state.linkPending}
            onClick={() => {
              setFallbackFocus(heading.current);
              setPicker(true);
              void refresh();
            }}
          >
            Attach evidence
          </Button>
        )}
      </div>
      {state.attachments.tag === "loading" && <p role="status">Loading attached evidence…</p>}
      {state.attachments.tag === "failed" && (
        <InlineNotice tone="error">
          {state.attachments.error}{" "}
          <Button
            variant="quiet"
            onClick={() => {
              void refreshAttachments();
            }}
          >
            Retry
          </Button>
        </InlineNotice>
      )}
      {!picker && state.error && <InlineNotice tone="error">{state.error}</InlineNotice>}
      {state.bundle.tag === "loading" && <p role="status">Loading evidence…</p>}
      {state.bundle.tag === "failed" && (
        <InlineNotice tone="error">{state.bundle.error}</InlineNotice>
      )}
      {attachments && (
        <>
          <ul className="attached-evidence-list" aria-label="Attached evidence">
            {attachments.items.map((bundle) => (
              <li key={bundle.id}>
                <button
                  type="button"
                  className="attached-evidence-open"
                  aria-label={`View ${bundle.title || "evidence bundle"}`}
                  aria-disabled={state.bundle.tag === "loading"}
                  onClick={async () => {
                    if (state.bundle.tag === "loading") return;
                    if (!(await openBundle(bundle.id))) return;
                    const result = getSnapshot().bundle;
                    if (
                      result.tag === "ready" &&
                      result.data.id === bundle.id &&
                      result.data.files.length
                    )
                      select(0);
                  }}
                >
                  {bundle.first_file ? (
                    <EvidenceImage file={bundle.first_file} />
                  ) : (
                    <span className="evidence-image">No files</span>
                  )}
                  <BundleLabel bundle={bundle} />
                </button>
                {writable && (
                  <Button
                    variant="quiet"
                    disabled={state.linkPending}
                    aria-label={`Detach ${bundle.title || "evidence bundle"}`}
                    onClick={() => {
                      setFallbackFocus(heading.current);
                      setDetach(bundle);
                    }}
                  >
                    Detach
                  </Button>
                )}
              </li>
            ))}
          </ul>
          {attachments.next_cursor && (
            <Button
              variant="quiet"
              disabled={state.attachmentMore || state.linkPending}
              onClick={() => {
                void refreshAttachments(true);
              }}
            >
              Load more attached evidence
            </Button>
          )}
          {state.error && !picker && (
            <Button
              variant="quiet"
              disabled={state.linkPending}
              onClick={() => {
                void refreshAttachments();
              }}
            >
              Refresh attached evidence
            </Button>
          )}
        </>
      )}
      {picker && writable && (
        <Sheet
          open
          title="Attach evidence"
          onClose={() => {
            if (!state.linkPending) setPicker(false);
          }}
          fallbackFocus={fallbackFocus}
        >
          {state.list.tag === "loading" && <p role="status">Loading evidence…</p>}
          {state.error && <InlineNotice tone="error">{state.error}</InlineNotice>}
          {state.list.tag === "failed" && (
            <InlineNotice tone="error">
              {state.list.error}{" "}
              <Button
                variant="quiet"
                onClick={() => {
                  void refresh();
                }}
              >
                Retry
              </Button>
            </InlineNotice>
          )}
          {state.list.tag === "ready" && (
            <>
              {state.list.data.items.length === 0 && <p>No evidence yet</p>}
              <ul className="evidence-picker-list">
                {state.list.data.items.map((bundle) => {
                  const attached =
                    state.attachedIds.includes(bundle.id) ||
                    !!attachments?.items.some((row) => row.id === bundle.id);
                  return (
                    <li key={bundle.id}>
                      <Button
                        variant="quiet"
                        className="evidence-picker-item"
                        disabled={attached || state.linkPending}
                        onClick={async () => {
                          if (await attachBundle(bundle)) setPicker(false);
                        }}
                      >
                        <BundleLabel bundle={bundle} />
                        {attached && <span>Attached</span>}
                      </Button>
                    </li>
                  );
                })}
              </ul>
              {state.list.data.next_cursor && (
                <Button
                  variant="quiet"
                  disabled={state.more || state.linkPending}
                  onClick={() => {
                    void refresh(true);
                  }}
                >
                  Load more
                </Button>
              )}
            </>
          )}
        </Sheet>
      )}
      {detach && writable && (
        <Dialog
          open
          title="Detach evidence?"
          fallbackFocus={fallbackFocus}
          onClose={() => {
            if (!state.linkPending) setDetach(null);
          }}
        >
          <div className="dialog-actions">
            <Button
              variant="secondary"
              disabled={state.linkPending}
              onClick={() => setDetach(null)}
            >
              Cancel
            </Button>
            <Button
              variant="danger"
              disabled={state.linkPending}
              onClick={async () => {
                const success = await detachBundle(detach);
                setDetach(null);
                if (success) heading.current?.focus();
              }}
            >
              Detach
            </Button>
          </div>
        </Dialog>
      )}
      <ImageViewer />
    </section>
  );
}
export function TransactionEvidenceSection({
  transactionId,
  editable,
}: {
  transactionId: string;
  editable: boolean;
}) {
  return (
    <EvidenceProvider transactionId={transactionId}>
      <EvidenceSection editable={editable} />
    </EvidenceProvider>
  );
}
