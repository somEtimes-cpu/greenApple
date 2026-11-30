"use client";
/* eslint-disable @next/next/no-img-element -- Private authenticated bytes use temporary blob URLs, without an image proxy. */

import { useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { useWorkspaceScope } from "../transactions/workspace";
import { ProposalReview } from "../proposals/proposal-review";
import { notifyEvidenceReviewSettled } from "./use-review-count";
import { Icon } from "../../components/icon";
import { Chip } from "../../components/ui/chip";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { Dialog } from "../../components/ui/dialog";
import { EmptyState } from "../../components/ui/empty-state";
import { Field, Input } from "../../components/ui/field";
import { InlineNotice } from "../../components/ui/inline-notice";
import { SegmentedControl } from "../../components/ui/segmented-control";
import { imageKey } from "./controller";
import {
  isReorderable,
  needsProcessingRecovery,
  EvidenceStateFilterSchema,
  type EvidenceStateFilter,
  type EvidenceBundle,
  type EvidenceFile,
  type EvidenceSummary,
  type EvidenceVariant,
} from "./contracts";
import { useEvidence } from "./provider";
import { withViewTransition } from "../../lib/navigation-transition";
import { ReceiptStages } from "./receipt-track";
import { ReceiptList } from "./receipt-list";
import { ReceiptItems } from "./receipt-items";
import { receiptCapture } from "./receipt-motion";

/** Still uploading or being read: it can be cancelled, which removes it. */
function inProgress(bundle: Pick<EvidenceBundle, "status">) {
  return ["uploaded", "queued", "preprocessing", "extracting", "interpreting"].includes(
    bundle.status,
  );
}

export function EvidenceImage({
  file,
  variant = "thumbnail",
  eager = false,
}: {
  file: EvidenceFile;
  variant?: EvidenceVariant;
  eager?: boolean;
}) {
  const { state, loadImage, releaseImage } = useEvidence();
  const ref = useRef<HTMLDivElement>(null);
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const image = state.images[imageKey(file.id, variant)];
  const { id, state: fileState } = file;
  useEffect(() => {
    if (fileState !== "processed") return;
    const release = () => releaseImage(id, variant);
    if (eager || typeof IntersectionObserver === "undefined") {
      void loadImage({ id, state: fileState }, variant);
      return release;
    }
    let observing = true;
    const observer = new IntersectionObserver((entries) => {
      if (!observing) return;
      if (entries.some((entry) => entry.isIntersecting))
        void loadImage({ id, state: fileState }, variant);
      else release();
    });
    if (ref.current) observer.observe(ref.current);
    return () => {
      observing = false;
      observer.disconnect();
      release();
    };
  }, [id, fileState, variant, eager, loadImage, releaseImage]);
  return (
    <div ref={ref} className={`evidence-image evidence-image-${variant}`}>
      {file.state === "document" ? (
        <span>PDF document</span>
      ) : file.state === "not_processed" ? (
        <span role="status">Processing…</span>
      ) : file.state !== "processed" ||
        image?.tag === "failed" ||
        (image?.tag === "ready" && image.url === failedUrl) ? (
        <span>Preview unavailable</span>
      ) : image?.tag === "ready" ? (
        <img
          src={image.url}
          alt={variant === "archival" ? `Receipt file ${file.file_order + 1}` : ""}
          loading={eager ? "eager" : "lazy"}
          onError={() => setFailedUrl(image.url)}
        />
      ) : (
        <span role="status">Loading preview…</span>
      )}
    </div>
  );
}
function DateLabel({ value }: { value: string }) {
  const { state } = useEvidence();
  return (
    <time dateTime={value}>
      {new Intl.DateTimeFormat(undefined, { timeZone: state.timezone, dateStyle: "medium" }).format(
        new Date(value),
      )}
    </time>
  );
}
const MAX_FILES = 20;
type Shot = { file: File; url: string };

function UploadCard({
  onUpload,
}: {
  onUpload: (files: File[], origin: HTMLElement | null) => Promise<boolean>;
}) {
  const { state, cancelUpload } = useEvidence();
  const pending = state.upload.tag === "pending";
  const camera = useRef<HTMLInputElement>(null);
  const captureControl = useRef<HTMLButtonElement>(null);
  const uploadControl = useRef<HTMLButtonElement>(null);
  const sendControl = useRef<HTMLButtonElement>(null);
  const filesInput = useRef<HTMLInputElement>(null);
  // Camera shots wait here so a long receipt can be photographed in parts.
  const [shots, setShots] = useState<Shot[]>([]);
  const latest = useRef(shots);
  const focusSend = useRef(false);
  useEffect(() => {
    latest.current = shots;
    if (focusSend.current) sendControl.current?.focus();
    focusSend.current = false;
  }, [shots]);
  useEffect(() => () => latest.current.forEach((shot) => URL.revokeObjectURL(shot.url)), []);
  const disabled =
    pending || state.reorder.pending || state.processing.pending || state.retryAll.pending;
  if (state.readOnly) return null;
  function discard(keep: (index: number) => boolean = () => false) {
    shots.forEach((shot, index) => keep(index) || URL.revokeObjectURL(shot.url));
    setShots(shots.filter((_, index) => keep(index)));
  }
  async function send() {
    if (
      await onUpload(
        shots.map((shot) => shot.file),
        captureControl.current,
      )
    )
      discard();
  }
  const count = shots.length;
  return (
    <Card className="evidence-upload">
      {count > 0 && (
        <>
          <ul className="capture-tray" aria-label="Photos for this receipt">
            {shots.map((shot, index) => (
              <li key={shot.url}>
                <img src={shot.url} alt={`Photo ${index + 1}`} />
                <Button
                  variant="secondary"
                  size="icon"
                  aria-label={`Remove photo ${index + 1}`}
                  disabled={disabled}
                  onClick={() => {
                    discard((other) => other !== index);
                    captureControl.current?.focus();
                  }}
                >
                  <Icon name="close" />
                </Button>
              </li>
            ))}
          </ul>
          <p className="field-help" role="status">
            {count === 1 ? "1 photo" : `${count} photos`} for this receipt. Long receipt? Take it in
            parts, top to bottom, overlapping a little.
          </p>
        </>
      )}
      <div className="receipt-capture-actions">
        {count > 0 && (
          <Button
            ref={sendControl}
            variant="capture"
            size="lg"
            disabled={disabled}
            onClick={() => void send()}
          >
            Upload receipt
          </Button>
        )}
        <Button
          ref={captureControl}
          variant={count ? "secondary" : "capture"}
          size="lg"
          disabled={disabled || count >= MAX_FILES}
          onClick={() => camera.current?.click()}
        >
          <Icon name="camera" />
          {count ? "Add another photo" : "Take a photo"}
        </Button>
        {count > 0 ? (
          <Button variant="quiet" size="lg" disabled={disabled} onClick={() => discard()}>
            Discard
          </Button>
        ) : (
          <Button
            ref={uploadControl}
            variant="secondary"
            size="lg"
            disabled={disabled}
            onClick={() => filesInput.current?.click()}
          >
            Upload files
          </Button>
        )}
      </div>
      <div hidden>
        {([true, false] as const).map((capture) => (
          <Field key={String(capture)} label={capture ? "Receipt photo" : "Upload files"}>
            <Input
              ref={capture ? camera : filesInput}
              type="file"
              tabIndex={-1}
              accept={
                capture
                  ? "image/jpeg,image/png,image/webp"
                  : "image/jpeg,image/png,image/webp,application/pdf"
              }
              multiple={!capture}
              capture={capture ? "environment" : undefined}
              disabled={disabled}
              onChange={(event) => {
                const files = Array.from(event.currentTarget.files ?? []);
                event.currentTarget.value = "";
                if (!files.length) return;
                if (!capture) {
                  void onUpload(files, uploadControl.current);
                  return;
                }
                focusSend.current = true;
                setShots([
                  ...shots,
                  ...files
                    .slice(0, MAX_FILES - shots.length)
                    .map((file) => ({ file, url: URL.createObjectURL(file) })),
                ]);
              }}
            />
          </Field>
        ))}
      </div>
      {count === 0 && <p className="field-help">JPEG, PNG, WEBP or PDF · up to 20 files</p>}
      {count === 0 && (
        <Link className="ui-button ui-button-quiet ui-button-lg" href="/transactions/new">
          <Icon name="plus" />
          Type it in instead
        </Link>
      )}
      {pending && (
        <>
          <div className="evidence-progress" role="status">
            <progress aria-label="Uploading files" />
            <span>Uploading files…</span>
          </div>
          <Button variant="quiet" onClick={cancelUpload}>
            Cancel upload
          </Button>
        </>
      )}
      {state.upload.error && (
        <InlineNotice tone={state.upload.tag === "uncertain" ? "warn" : "error"}>
          {state.upload.error}
        </InlineNotice>
      )}
      {state.upload.tag === "succeeded" && <InlineNotice>Files uploaded.</InlineNotice>}
    </Card>
  );
}
function ReorderControls({
  file,
  index,
  count,
}: {
  file: EvidenceFile;
  index: number;
  count: number;
}) {
  const { state, moveFile } = useEvidence();
  const restore = useRef<HTMLButtonElement | null>(null);
  const pending = state.reorder.pending;
  useLayoutEffect(() => {
    const button = restore.current;
    if (pending || !button) return;
    if (
      button.isConnected &&
      (document.activeElement === button || document.activeElement === document.body)
    )
      button.focus();
    restore.current = null;
  }, [pending]);
  const blocked =
    pending ||
    state.retryAll.pending ||
    state.processing.pending ||
    state.more ||
    state.upload.tag === "pending" ||
    (state.bundle.tag === "ready" && state.bundle.data.next_file_order !== null);
  return (
    <div className="evidence-reorder-controls">
      {([-1, 1] as const).map((direction) => {
        const disabled = blocked || (direction === -1 ? index === 0 : index === count - 1);
        return (
          <Button
            key={direction}
            variant="quiet"
            aria-label={`Move file ${index + 1} ${direction === -1 ? "earlier" : "later"}`}
            aria-disabled={disabled}
            onClick={(event) => {
              if (disabled) return;
              if (document.activeElement === event.currentTarget)
                restore.current = event.currentTarget;
              void moveFile(file.id, direction);
            }}
          >
            Move {direction === -1 ? "earlier" : "later"}
          </Button>
        );
      })}
    </div>
  );
}
export function ImageViewer() {
  const { state, select, openBundle } = useEvidence();
  if (state.bundle.tag !== "ready" || state.selected === null) return null;
  const { files } = state.bundle.data;
  const index = state.selected;
  return (
    <Dialog
      open
      title="Receipt image"
      onClose={() => select(null)}
      onKeyDown={(event) => {
        if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
          event.preventDefault();
          const next = index + (event.key === "ArrowLeft" ? -1 : 1);
          if (next >= 0 && next < files.length) select(next);
        }
      }}
    >
      <div className="evidence-viewer">
        <EvidenceImage key={files[index].id} file={files[index]} variant="archival" eager />
        <div className="evidence-viewer-controls">
          <Button
            aria-disabled={index === 0}
            onClick={() => {
              if (index > 0) select(index - 1);
            }}
          >
            Previous image
          </Button>
          <span role="status">
            File {index + 1} of {files.length}
          </span>
          <Button
            aria-disabled={index === files.length - 1}
            onClick={() => {
              if (index < files.length - 1) select(index + 1);
            }}
          >
            Next image
          </Button>
        </div>
        {state.bundle.data.next_file_order !== null && (
          <Button
            disabled={state.more}
            onClick={async () => {
              if (state.bundle.tag !== "ready") return;
              if (await openBundle(state.bundle.data.id, true)) select(index);
            }}
          >
            Load more files
          </Button>
        )}
        {state.error && <InlineNotice tone="error">{state.error}</InlineNotice>}
      </div>
    </Dialog>
  );
}
export function EvidenceView({
  reviewBundleId,
  initialFilter = "all",
}: { reviewBundleId?: string; initialFilter?: EvidenceStateFilter } = {}) {
  const { state } = useEvidence();
  const scope = useWorkspaceScope();
  const owner = useSyncExternalStore(scope.subscribe, scope.getSnapshot, scope.getSnapshot);
  if (state.tag !== "ready" || owner.tag !== "ready")
    return <p role="status">Choose a ledger to see receipts.</p>;
  return (
    <ReadyEvidenceView
      key={`${owner.userId}:${owner.ledgerId}:${owner.epoch}:${owner.ledger.role}:${reviewBundleId ?? ""}`}
      reviewBundleId={reviewBundleId}
      initialFilter={initialFilter}
    />
  );
}
const inboxFilters = [
  { value: "all", label: "All", empty: "No receipts yet. Take a photo or upload a file to start." },
  { value: "review", label: "To check", empty: "Nothing to check." },
  { value: "processing", label: "In progress", empty: "Nothing in progress." },
  { value: "failed", label: "Failed", empty: "No failed receipts." },
  { value: "saved", label: "Saved", empty: "No saved receipts yet." },
] as const;

function ReadyEvidenceView({
  reviewBundleId,
  initialFilter,
}: {
  reviewBundleId?: string;
  initialFilter: EvidenceStateFilter;
}) {
  const {
    state,
    refresh,
    refreshCounts,
    setFilter,
    retryAllFailed,
    openBundle,
    closeBundle,
    select,
    retryProcessing,
    upload,
    deleteBundle,
    cancelReceipt,
  } = useEvidence();
  useLayoutEffect(() => {
    setFilter(initialFilter);
    const restore = () => {
      const parsed = EvidenceStateFilterSchema.safeParse(
        new URLSearchParams(window.location.search).get("state"),
      );
      setFilter(parsed.success ? parsed.data : "all");
    };
    window.addEventListener("popstate", restore);
    return () => window.removeEventListener("popstate", restore);
  }, [initialFilter, setFilter]);
  useEffect(() => {
    if (state.list.tag === "ready") void refreshCounts();
  }, [state.list, refreshCounts]);
  const [detailOpen, setDetailOpen] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadedReceipt, setUploadedReceipt] = useState<{
    id: string;
    origin: HTMLElement | null;
    bundle?: EvidenceBundle;
  } | null>(null);
  const [dismissed, setDismissed] = useState<string[]>([]);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const [selectedReview, setReview] = useState<
    Pick<EvidenceSummary, "id" | "pending_proposal_id"> | null | undefined
  >(undefined);
  // A URL selects only a pending proposal returned by this ledger's authorized list.
  const review =
    selectedReview === undefined
      ? state.list.tag === "ready"
        ? (state.list.data.items.find(
            (row) => row.id === reviewBundleId && row.pending_proposal_id,
          ) ?? null)
        : null
      : selectedReview;
  const [reprocess, setReprocess] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [confirmCancel, setConfirmCancel] = useState<string | null>(null);
  const [removed, setRemoved] = useState("");
  const [notice, setNotice] = useState("");
  function selectFilter(filter: EvidenceStateFilter) {
    const params = new URLSearchParams(window.location.search);
    params.delete("review");
    if (filter === "all") params.delete("state");
    else params.set("state", filter);
    const query = params.toString();
    window.history.pushState(null, "", `/evidence${query ? `?${query}` : ""}`);
    setDetailOpen(false);
    setDismissed([]);
    setReview(null);
    setFilter(filter);
  }
  function reviewBundle(row: Pick<EvidenceSummary, "id" | "pending_proposal_id">) {
    if (review || !row.pending_proposal_id) return;
    select(null);
    withViewTransition(
      () => setReview({ id: row.id, pending_proposal_id: row.pending_proposal_id }),
      receiptCapture({ id: row.id, destination: "review" }),
    );
  }
  const bundle = state.bundle.tag === "ready" ? state.bundle.data : null;
  // Keep the last accepted upload reachable even if the accompanying list read failed.
  if (bundle && uploadedReceipt?.id === bundle.id && uploadedReceipt.bundle !== bundle)
    setUploadedReceipt({ ...uploadedReceipt, bundle });
  const rows = useMemo(() => {
    if (uploading) return null;
    const items = state.list.tag === "ready" ? state.list.data.items : [];
    const uploadedBundle = uploadedReceipt?.bundle;
    const available =
      state.filter === "all" && uploadedBundle && !items.some((row) => row.id === uploadedBundle.id)
        ? [
            {
              ...uploadedBundle,
              file_count: uploadedBundle.files.length,
              first_file: uploadedBundle.files[0] ?? null,
            },
            ...items,
          ]
        : items;
    return available.filter((row) => !dismissed.includes(row.id));
  }, [state.list, state.filter, uploading, uploadedReceipt, dismissed]);
  if (state.tag !== "ready") return <p role="status">Choose a ledger to see receipts.</p>;
  const showingBundle = detailOpen && state.bundle.tag !== "idle";
  const removing =
    !!state.deleting ||
    state.processing.pending ||
    state.reorder.pending ||
    state.retryAll.pending ||
    state.upload.tag === "pending";
  return (
    <div className="evidence-workspace">
      <div className="section-heading page-band">
        <h1 id="receipts-heading" tabIndex={-1}>
          Receipts
        </h1>
        <Button
          variant="quiet"
          disabled={
            state.upload.tag === "pending" ||
            state.reorder.pending ||
            state.list.tag === "loading" ||
            state.more
          }
          onClick={() => {
            setDetailOpen(false);
            setDismissed([]);
            void refresh();
          }}
        >
          Refresh
        </Button>
      </div>
      <div className="inbox-filters">
        <SegmentedControl
          label="Show"
          value={state.filter}
          disabled={
            state.upload.tag === "pending" || state.reorder.pending || state.processing.pending
          }
          options={inboxFilters.map(({ value, label }) => ({
            value,
            label: `${label} (${state.counts?.[value] ?? "–"})`,
          }))}
          onChange={selectFilter}
        />
        {!state.readOnly &&
        (state.counts?.failed ||
          state.retryAll.pending ||
          (state.filter === "failed" &&
            state.list.tag === "ready" &&
            state.list.data.items.length > 0)) ? (
          <Button
            variant="quiet"
            disabled={
              state.retryAll.pending ||
              state.upload.tag === "pending" ||
              state.reorder.pending ||
              state.processing.pending
            }
            onClick={() => void retryAllFailed()}
          >
            Retry failed receipts
          </Button>
        ) : null}
        {state.retryAll.message && <p role="status">{state.retryAll.message}</p>}
      </div>
      <UploadCard
        onUpload={async (files, origin) => {
          if (state.filter !== "all") selectFilter("all");
          setDetailOpen(false);
          setUploading(true);
          const id = await upload(files);
          if (!alive.current) return false;
          if (id) setUploadedReceipt({ id, origin });
          setUploading(false);
          return !!id;
        }}
      />
      {notice && (
        <InlineNotice>
          <span>{notice}</span>{" "}
          <Button
            variant="quiet"
            onClick={() => {
              const id = dismissed.at(-1);
              if (!id) return;
              setDetailOpen(true);
              if (state.bundle.tag !== "ready" || state.bundle.data.id !== id) void openBundle(id);
            }}
          >
            View files
          </Button>
        </InlineNotice>
      )}
      {state.error && <InlineNotice tone="error">{state.error}</InlineNotice>}
      <p className="sr-only" role="status">
        {showingBundle ? "" : removed}
      </p>
      {!showingBundle && !review && state.bundle.tag === "failed" && (
        <InlineNotice tone="error">{state.bundle.error}</InlineNotice>
      )}
      <p className="sr-only" aria-live="polite" aria-atomic="true">
        {state.reorder.announcement}
      </p>
      {showingBundle ? (
        <section
          aria-label="Untitled receipt"
          className="evidence-section"
          data-receipt-id={bundle?.id}
        >
          <Button
            variant="quiet"
            onClick={() => {
              setDetailOpen(false);
              closeBundle();
            }}
          >
            Back to receipts
          </Button>
          {state.bundle.tag === "loading" && <p role="status">Loading files…</p>}
          {state.bundle.tag === "failed" && (
            <InlineNotice tone="error">{state.bundle.error}</InlineNotice>
          )}
          {bundle && (
            <>
              <div className="section-heading">
                <h2>{bundle.title || "Untitled receipt"}</h2>
                <DateLabel value={bundle.created_at} />
              </div>
              <ReceiptStatus bundle={bundle} />
              <ReceiptStages bundle={bundle} />
              {bundle.status === "failed" && (
                <InlineNotice tone="warn">
                  We couldn’t read this receipt. Try again, or enter the transaction yourself.
                </InlineNotice>
              )}
              {bundle.pending_proposal_id && (
                <Button
                  variant="primary"
                  aria-label={`Check ${bundle.title || "Untitled receipt"}`}
                  onClick={() => reviewBundle(bundle)}
                >
                  Check it
                </Button>
              )}
              {!state.readOnly &&
                (state.processing.pending ||
                  needsProcessingRecovery(bundle, state.processing.stalled)) && (
                  <div className="flex flex-wrap gap-2">
                    <Button
                      variant="quiet"
                      disabled={
                        !!review ||
                        state.retryAll.pending ||
                        state.processing.pending ||
                        state.reorder.pending ||
                        state.more ||
                        state.upload.tag === "pending"
                      }
                      aria-busy={state.processing.pending}
                      onClick={() => {
                        if (bundle.pending_proposal_id) setReprocess(true);
                        else void retryProcessing();
                      }}
                    >
                      Try again
                    </Button>
                    <Link
                      className="ui-button ui-button-quiet ui-button-md"
                      href="/transactions/new"
                    >
                      Enter it manually
                    </Link>
                  </div>
                )}
              {bundle.files.length === 0 ? (
                <p>No files in this receipt.</p>
              ) : (
                <ol className="evidence-grid" aria-label="Receipt files">
                  {bundle.files.map((file, index) => (
                    <li key={file.id}>
                      <Card>
                        <button
                          className="evidence-tile"
                          aria-label={`Open file ${index + 1}`}
                          onClick={() => select(index)}
                        >
                          <EvidenceImage file={file} />
                          <span className="evidence-tile-meta">File {index + 1}</span>
                        </button>
                        {!state.readOnly && isReorderable(bundle) && (
                          <ReorderControls file={file} index={index} count={bundle.files.length} />
                        )}
                      </Card>
                    </li>
                  ))}
                </ol>
              )}
              {bundle.next_file_order !== null && (
                <Button
                  disabled={state.more}
                  onClick={() => {
                    if (state.bundle.tag === "ready") void openBundle(bundle.id, true);
                  }}
                >
                  {state.more ? "Loading…" : "Load more files"}
                </Button>
              )}
              <ReceiptItems bundle={bundle} />
              {!state.readOnly && (
                <div className="receipt-delete">
                  {inProgress(bundle) ? (
                    <Button
                      variant="danger"
                      disabled={removing}
                      onClick={() => setConfirmCancel(bundle.id)}
                    >
                      {state.deleting === bundle.id ? "Cancelling…" : "Cancel receipt"}
                    </Button>
                  ) : (
                    <Button
                      variant="danger"
                      disabled={removing}
                      onClick={() => setConfirmDelete(true)}
                    >
                      {state.deleting ? "Deleting…" : "Delete receipt"}
                    </Button>
                  )}
                </div>
              )}
            </>
          )}
        </section>
      ) : (
        <section className="evidence-section" aria-label="Receipts library">
          {state.list.tag === "loading" && <p role="status">Loading receipts…</p>}
          {state.list.tag === "failed" && (
            <InlineNotice tone="error">
              {state.list.error}{" "}
              <Button
                onClick={() => {
                  void refresh();
                }}
              >
                Retry
              </Button>
            </InlineNotice>
          )}
          {state.list.tag === "ready" && rows?.length === 0 && (
            <EmptyState action={null}>
              {inboxFilters.find(({ value }) => value === state.filter)?.empty}
            </EmptyState>
          )}
          <ReceiptList rows={rows} upload={uploadedReceipt}>
            {(bundle) => (
              <Card className="receipt-card" data-receipt-id={bundle.id}>
                <button
                  className="evidence-tile"
                  aria-label={`Open ${bundle.title || "untitled receipt"}`}
                  onClick={() => {
                    setDetailOpen(true);
                    if (state.bundle.tag !== "ready" || state.bundle.data.id !== bundle.id)
                      void openBundle(bundle.id);
                  }}
                >
                  {bundle.first_file ? (
                    <EvidenceImage file={bundle.first_file} />
                  ) : (
                    <div className="evidence-image">No files</div>
                  )}
                  <span className="evidence-tile-meta">
                    <strong>{bundle.title || "Untitled receipt"}</strong>
                    <ReceiptStatus bundle={bundle} />
                    <span>
                      {bundle.file_count} {bundle.file_count === 1 ? "file" : "files"},{" "}
                      <DateLabel value={bundle.created_at} />
                    </span>
                  </span>
                </button>
                <ReceiptStages bundle={bundle} />
                {!state.readOnly && inProgress(bundle) && (
                  <Button
                    variant="quiet"
                    aria-label={`${state.deleting === bundle.id ? "Cancelling" : "Cancel"} ${bundle.title || "untitled receipt"}`}
                    disabled={removing}
                    onClick={() => setConfirmCancel(bundle.id)}
                  >
                    {state.deleting === bundle.id ? "Cancelling…" : "Cancel"}
                  </Button>
                )}
                {bundle.pending_proposal_id && (
                  <Button
                    variant="primary"
                    aria-label={`Check ${bundle.title || "Untitled receipt"}`}
                    onClick={() => reviewBundle(bundle)}
                  >
                    Check it
                  </Button>
                )}
              </Card>
            )}
          </ReceiptList>
          {state.list.tag === "ready" && (
            <>
              {state.list.data.next_cursor && (
                <Button
                  disabled={state.more}
                  onClick={() => {
                    void refresh(true);
                  }}
                >
                  {state.more ? "Loading…" : "Load more receipts"}
                </Button>
              )}
            </>
          )}
        </section>
      )}
      {!review && <ImageViewer />}
      {confirmDelete && (
        <Dialog open title="Delete this receipt?" onClose={() => setConfirmDelete(false)}>
          <p>
            This deletes its photos and everything read from them. A transaction saved from this
            receipt is voided: it leaves your totals and History but stays on record. A payment you
            only attached it to stays, without the receipt. You can’t undo this.
          </p>
          <Button onClick={() => setConfirmDelete(false)}>Cancel</Button>
          <Button
            variant="danger"
            onClick={async () => {
              setConfirmDelete(false);
              if (!(await deleteBundle()) || !alive.current) return;
              setDetailOpen(false);
              setUploadedReceipt(null);
              setRemoved("Receipt deleted.");
              document.getElementById("receipts-heading")?.focus();
            }}
          >
            Delete receipt
          </Button>
        </Dialog>
      )}
      {confirmCancel && (
        <Dialog open title="Cancel this receipt?" onClose={() => setConfirmCancel(null)}>
          <p>Reading stops, and the receipt and its photos are removed. You can’t undo this.</p>
          <Button onClick={() => setConfirmCancel(null)}>Keep it</Button>
          <Button
            variant="danger"
            onClick={async () => {
              const id = confirmCancel;
              setConfirmCancel(null);
              if (!(await cancelReceipt(id)) || !alive.current) return;
              setDetailOpen(false);
              setDismissed((ids) => [...ids, id]);
              if (uploadedReceipt?.id === id) setUploadedReceipt(null);
              setRemoved("Receipt cancelled.");
              document.getElementById("receipts-heading")?.focus();
            }}
          >
            Cancel receipt
          </Button>
        </Dialog>
      )}
      {reprocess && (
        <Dialog open title="Read this receipt again?" onClose={() => setReprocess(false)}>
          <p>A new draft will replace the current one. Your files stay as they are.</p>
          <Button onClick={() => setReprocess(false)}>Cancel</Button>
          <Button
            onClick={() => {
              setReprocess(false);
              void retryProcessing();
            }}
          >
            Try again
          </Button>
        </Dialog>
      )}
      {review && (
        <ProposalReview
          bundle={review}
          onClose={() => setReview(null)}
          onSettled={(outcome) => {
            notifyEvidenceReviewSettled();
            if (outcome === "rejected") {
              setNotice("Draft rejected.");
              setDetailOpen(false);
              setDismissed((ids) => [...ids, review.id]);
            }
            void openBundle(review.id);
          }}
          renderImage={(file) => (
            <EvidenceImage key={file.id} file={file} variant="archival" eager />
          )}
        />
      )}
    </div>
  );
}

function ReceiptStatus({
  bundle,
}: {
  bundle: Pick<EvidenceSummary, "status" | "pending_proposal_id">;
}) {
  const labels = {
    uploaded: "Uploaded",
    queued: "In progress",
    preprocessing: "In progress",
    extracting: "In progress",
    interpreting: "In progress",
    review_required: bundle.pending_proposal_id ? "To check" : "Can’t be checked",
    ready: "Ready",
    saved: "Saved",
    failed: "Failed",
  };
  return (
    <Chip
      tone={bundle.status === "review_required" && bundle.pending_proposal_id ? "leaf" : "neutral"}
      className={bundle.status === "failed" ? "receipt-status-failed" : ""}
    >
      {labels[bundle.status]}
    </Chip>
  );
}
