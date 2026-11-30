import { createExternalStore } from "../../lib/external-store";
import { createOperationTracker } from "../../lib/operation-tracker";
import type { useAuth } from "../../app/auth-provider";
import { ApiFailure } from "../../lib/api";
import type { WorkspaceScope, WorkspaceScopeSource } from "../transactions/workspace";
import {
  deleteEvidence,
  evidenceUploadError,
  getEvidenceBundle,
  getEvidenceCounts,
  getEvidenceImage,
  listEvidence,
  processEvidence,
  reorderEvidence,
  uploadEvidence,
  uploadSelectionError,
} from "./api";
import {
  attachTransactionEvidence,
  detachTransactionEvidence,
  listTransactionEvidence,
} from "./transaction-api";
import type { EvidenceCounts, EvidenceStateFilter, EvidenceSummary } from "./contracts";
import { isReorderable, matchesEvidenceState, needsProcessingRecovery } from "./contracts";
import type { EvidenceBundle, EvidenceFile, EvidenceList, EvidenceVariant } from "./contracts";

type Resource<T> =
  { tag: "idle" | "loading" } | { tag: "ready"; data: T } | { tag: "failed"; error: string };
type ImageState = { tag: "loading" | "failed" } | { tag: "ready"; url: string };
export type EvidenceState = {
  tag: "closed" | "ready";
  readOnly: boolean;
  timezone: string;
  list: Resource<EvidenceList>;
  filter: EvidenceStateFilter;
  counts: EvidenceCounts | null;
  retryAll: { pending: boolean; completed: number; message: string };
  bundle: Resource<EvidenceBundle>;
  images: Record<string, ImageState>;
  selected: number | null;
  more: boolean;
  upload: { tag: "idle" | "pending" | "succeeded" | "rejected" | "uncertain"; error?: string };
  error: string | null;
  attachments: Resource<EvidenceList>;
  attachmentMore: boolean;
  linkPending: boolean;
  attachedIds: string[];
  reorder: { pending: boolean; announcement: string };
  processing: { pending: boolean; stalled: boolean; version: number };
  /** The receipt being deleted or cancelled, if any. */
  deleting: string | null;
};
export const closedEvidence: EvidenceState = {
  tag: "closed",
  readOnly: true,
  timezone: "UTC",
  list: { tag: "idle" },
  filter: "all",
  counts: null,
  retryAll: { pending: false, completed: 0, message: "" },
  bundle: { tag: "idle" },
  images: {},
  selected: null,
  more: false,
  upload: { tag: "idle" },
  error: null,
  attachments: { tag: "idle" },
  attachmentMore: false,
  linkPending: false,
  attachedIds: [],
  reorder: { pending: false, announcement: "" },
  processing: { pending: false, stalled: false, version: 0 },
  deleting: null,
};
type ReadyScope = Extract<WorkspaceScope, { tag: "ready" }>;
// About two minutes of waiting for photo preparation to finish before giving up.
const CANCEL_ATTEMPTS = 60;
function pause(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => (clearTimeout(timer), resolve()), { once: true });
  });
}
export function imageKey(fileId: string, variant: EvidenceVariant) {
  return `${fileId}/${variant}`;
}

export function createEvidenceController(
  auth: Pick<ReturnType<typeof useAuth>, "getSnapshot" | "request">,
  scope: WorkspaceScopeSource,
  transactionId?: string,
) {
  const store = createExternalStore(closedEvidence);
  const { publish } = store;
  let connected = false;
  let navigation = "";
  let filter: EvidenceStateFilter = "all";
  let owner: ReadyScope | null = null;
  const addedLinks = new Set<string>();
  const operations = createOperationTracker<string, { scope: ReadyScope }>();
  const { cancel } = operations;
  function authorized() {
    const active = scope.getSnapshot();
    const identity = auth.getSnapshot();
    return connected &&
      navigation === "/evidence" &&
      active.tag === "ready" &&
      identity.tag === "authenticated" &&
      identity.me.user.id === active.userId &&
      identity.me.ledgers.some((ledger) => ledger.id === active.ledgerId)
      ? active
      : null;
  }
  function clearImages(variant?: EvidenceVariant) {
    const images = { ...store.snapshot.images };
    for (const [key, image] of Object.entries(images)) {
      if (variant && !key.endsWith(`/${variant}`)) continue;
      cancel(key);
      if (image.tag === "ready") URL.revokeObjectURL(image.url);
      delete images[key];
    }
    store.snapshot = { ...store.snapshot, images };
  }
  function purge() {
    operations.cancelAll();
    clearImages();
    addedLinks.clear();
    owner = null;
    publish(closedEvidence);
  }
  function begin(key: string) {
    const active = authorized();
    if (!active || active !== owner) return null;
    return operations.begin(key, { scope: active });
  }
  type Operation = NonNullable<ReturnType<typeof begin>>;
  function current(key: string, operation: Operation) {
    // A replaced scope object invalidates private previews, even for the same ledger.
    return (
      authorized() === operation.scope &&
      owner === operation.scope &&
      operations.current(key, operation)
    );
  }
  function reject(error: unknown, operation: Operation, collection = false) {
    if (!(error instanceof ApiFailure)) return false;
    const reason =
      error.kind === "unauthenticated" || error.status === 401
        ? "authentication"
        : error.status === 403
          ? "permission"
          : collection && error.status === 404
            ? "missing"
            : null;
    if (!reason) return false;
    scope.reject(operation.scope, reason);
    purge();
    return true;
  }
  async function refresh(append = false) {
    if (
      store.snapshot.more ||
      store.snapshot.upload.tag === "pending" ||
      store.snapshot.reorder.pending ||
      store.snapshot.processing.pending
    )
      return;
    const cursor =
      append && store.snapshot.list.tag === "ready"
        ? store.snapshot.list.data.next_cursor
        : undefined;
    if (append && !cursor) return;
    const operation = begin("list");
    if (!operation) return;
    const previous =
      append && store.snapshot.list.tag === "ready" ? store.snapshot.list.data.items : [];
    if (!append) {
      cancel("poll");
      cancel("bundle");
      // Mounted thumbnail owners release their bytes; capture may retain the list.
    }
    publish({
      ...store.snapshot,
      list: append ? store.snapshot.list : { tag: "loading" },
      bundle: { tag: "idle" },
      selected: null,
      more: append,
      error: null,
    });
    try {
      const result = await listEvidence(
        auth.request,
        operation.scope.ledgerId,
        operation.controller.signal,
        cursor ?? undefined,
        transactionId ? "all" : filter,
      );
      if (!current("list", operation)) return;
      const attached =
        transactionId && result.items.length
          ? await listTransactionEvidence(
              auth.request,
              operation.scope.ledgerId,
              transactionId,
              operation.controller.signal,
              { bundleIds: result.items.map((row) => row.id) },
            )
          : null;
      if (!current("list", operation)) return;
      const attachedIds = append ? store.snapshot.attachedIds : [];
      const incoming = new Set(result.items.map((item) => item.id));
      publish({
        ...store.snapshot,
        attachedIds: [
          ...new Set([...attachedIds, ...(attached?.items.map((row) => row.id) ?? [])]),
        ],
        list: {
          tag: "ready",
          data: {
            ...result,
            items: [...previous.filter((item) => !incoming.has(item.id)), ...result.items],
          },
        },
        more: false,
      });
    } catch (error) {
      if (!current("list", operation) || reject(error, operation, true)) return;
      publish({
        ...store.snapshot,
        more: false,
        ...(append
          ? { error: "Couldn’t load more receipts." }
          : { list: { tag: "failed", error: "Couldn’t load receipts." } as const }),
      });
    } finally {
      operations.finish("list", operation);
    }
  }
  async function refreshCounts() {
    if (transactionId) return;
    const operation = begin("counts");
    if (!operation) return;
    try {
      const counts = await getEvidenceCounts(
        auth.request,
        operation.scope.ledgerId,
        operation.controller.signal,
      );
      if (current("counts", operation)) publish({ ...store.snapshot, counts });
    } catch {
      if (current("counts", operation)) publish({ ...store.snapshot, counts: null });
    } finally {
      operations.finish("counts", operation);
    }
  }
  async function retryAllFailed() {
    if (
      transactionId ||
      store.snapshot.readOnly ||
      store.snapshot.retryAll.pending ||
      store.snapshot.upload.tag === "pending" ||
      store.snapshot.processing.pending ||
      store.snapshot.reorder.pending
    )
      return;
    const operation = begin("retry-all");
    if (!operation) return;
    let completed = 0;
    let cursor: string | undefined;
    publish({
      ...store.snapshot,
      retryAll: { pending: true, completed, message: "Finding failed receipts…" },
    });
    try {
      do {
        const page = await listEvidence(
          auth.request,
          operation.scope.ledgerId,
          operation.controller.signal,
          cursor,
          "failed",
        );
        if (!current("retry-all", operation)) return;
        for (const bundle of page.items) {
          if (bundle.status !== "failed") throw new ApiFailure("contract");
          await processEvidence(
            auth.request,
            operation.scope.ledgerId,
            bundle.id,
            operation.controller.signal,
          );
          if (!current("retry-all", operation)) return;
          completed++;
          publish({
            ...store.snapshot,
            retryAll: {
              pending: true,
              completed,
              message: `${completed} receipts queued for retry…`,
            },
          });
        }
        if (page.next_cursor === cursor) throw new ApiFailure("contract");
        cursor = page.next_cursor ?? undefined;
      } while (cursor);
      publish({
        ...store.snapshot,
        retryAll: { pending: false, completed, message: `${completed} receipts queued for retry.` },
      });
    } catch (error) {
      if (!current("retry-all", operation) || reject(error, operation, true)) return;
      publish({
        ...store.snapshot,
        retryAll: {
          pending: false,
          completed,
          message:
            `${completed} receipts queued. ` +
            (error instanceof ApiFailure && error.status === 429
              ? "Too many receipts are being read right now. Try again later."
              : "Retry stopped. Refresh before trying again."),
        },
      });
    } finally {
      if (current("retry-all", operation)) {
        operations.finish("retry-all", operation);
        await refresh();
      }
    }
  }
  function loadedBundle(data: EvidenceBundle): Pick<EvidenceState, "bundle" | "list"> {
    const list = store.snapshot.list;
    return {
      bundle: { tag: "ready", data },
      list:
        list.tag === "ready"
          ? {
              ...list,
              data: {
                ...list.data,
                items: list.data.items
                  .filter((row) => row.id !== data.id || matchesEvidenceState(data, filter))
                  .map((row) =>
                    row.id === data.id
                      ? {
                          ...row,
                          status: data.status,
                          pending_proposal_id: data.pending_proposal_id,
                          first_file: data.files[0] ?? null,
                        }
                      : row,
                  ),
              },
            }
          : list,
    };
  }
  async function openBundle(bundleId: string, append = false): Promise<boolean> {
    if (store.snapshot.reorder.pending || store.snapshot.processing.pending) return false;
    const previous =
      append && store.snapshot.bundle.tag === "ready" ? store.snapshot.bundle.data : null;
    if (
      append &&
      (previous?.id !== bundleId || previous.next_file_order === null || store.snapshot.more)
    )
      return false;
    const operation = begin("bundle");
    if (!operation) return false;
    cancel("poll");
    if (!append) {
      cancel("list");
      clearImages("archival");
    }
    publish({
      ...store.snapshot,
      bundle: previous ? store.snapshot.bundle : { tag: "loading" },
      selected: null,
      more: append,
      error: null,
      reorder: closedEvidence.reorder,
      processing: previous ? store.snapshot.processing : closedEvidence.processing,
    });
    try {
      const bundle = await getEvidenceBundle(
        auth.request,
        operation.scope.ledgerId,
        bundleId,
        operation.controller.signal,
        previous?.next_file_order ?? -1,
      );
      if (!current("bundle", operation)) return false;
      if (
        previous &&
        bundle.files.some((file) => previous.files.some((prior) => prior.id === file.id))
      )
        throw new ApiFailure("contract");
      publish({
        ...store.snapshot,
        ...loadedBundle({ ...bundle, files: [...(previous?.files ?? []), ...bundle.files] }),
        more: false,
      });
      return true;
    } catch (error) {
      if (!current("bundle", operation) || reject(error, operation)) return false;
      publish({
        ...store.snapshot,
        more: false,
        ...(previous
          ? { error: "Couldn’t load more files." }
          : {
              bundle: {
                tag: "failed",
                error: "Couldn’t load this receipt.",
              } as const,
            }),
      });
      return false;
    } finally {
      operations.finish("bundle", operation);
    }
  }
  async function pollBundle(bundleId: string) {
    if (
      operations.has("poll") ||
      operations.has("bundle") ||
      store.snapshot.reorder.pending ||
      store.snapshot.processing.pending ||
      store.snapshot.more ||
      store.snapshot.bundle.tag !== "ready" ||
      store.snapshot.bundle.data.id !== bundleId
    )
      return;
    const previous = store.snapshot.bundle.data;
    const operation = begin("poll");
    if (!operation) return;
    try {
      let bundle = await getEvidenceBundle(
        auth.request,
        operation.scope.ledgerId,
        bundleId,
        operation.controller.signal,
      );
      const files = [...bundle.files];
      // Refresh only the prefix already loaded by the user, at most 100 files per request.
      for (
        let page = 1;
        page < Math.ceil(previous.files.length / 100) && bundle.next_file_order !== null;
        page += 1
      ) {
        bundle = await getEvidenceBundle(
          auth.request,
          operation.scope.ledgerId,
          bundleId,
          operation.controller.signal,
          bundle.next_file_order,
        );
        files.push(...bundle.files);
      }
      if (
        !current("poll", operation) ||
        store.snapshot.bundle.tag !== "ready" ||
        store.snapshot.bundle.data.id !== bundleId
      )
        return;
      if (new Set(files.map((file) => file.id)).size !== files.length)
        throw new ApiFailure("contract");
      const prior = new Map(store.snapshot.bundle.data.files.map((file) => [file.id, file]));
      const selectedId =
        store.snapshot.selected === null
          ? null
          : store.snapshot.bundle.data.files[store.snapshot.selected]?.id;
      const merged = files.map((file) => {
        const old = prior.get(file.id);
        return old &&
          old.state === file.state &&
          old.file_order === file.file_order &&
          old.media_type === file.media_type
          ? old
          : file;
      });
      const index = selectedId ? merged.findIndex((file) => file.id === selectedId) : -1;
      publish({
        ...store.snapshot,
        ...loadedBundle({ ...bundle, files: merged }),
        selected: index < 0 ? null : index,
      });
    } catch (error) {
      if (!current("poll", operation) || reject(error, operation)) return;
      // A temporary polling failure keeps the durable upload and current preview visible.
    } finally {
      operations.finish("poll", operation);
    }
  }
  async function loadImage(file: Pick<EvidenceFile, "id" | "state">, variant: EvidenceVariant) {
    const key = imageKey(file.id, variant);
    if (file.state !== "processed" || store.snapshot.images[key]) return;
    const operation = begin(key);
    if (!operation) return;
    publish({ ...store.snapshot, images: { ...store.snapshot.images, [key]: { tag: "loading" } } });
    try {
      const blob = await getEvidenceImage(
        auth.request,
        operation.scope.ledgerId,
        file.id,
        variant,
        operation.controller.signal,
      );
      if (!current(key, operation)) return;
      const url = URL.createObjectURL(blob);
      publish({
        ...store.snapshot,
        images: { ...store.snapshot.images, [key]: { tag: "ready", url } },
      });
    } catch (error) {
      if (!current(key, operation) || reject(error, operation)) return;
      publish({
        ...store.snapshot,
        images: { ...store.snapshot.images, [key]: { tag: "failed" } },
      });
    } finally {
      operations.finish(key, operation);
    }
  }
  async function retryProcessing() {
    if (
      store.snapshot.retryAll.pending ||
      store.snapshot.readOnly ||
      store.snapshot.processing.pending ||
      store.snapshot.reorder.pending ||
      store.snapshot.more ||
      store.snapshot.upload.tag === "pending" ||
      store.snapshot.bundle.tag !== "ready" ||
      !needsProcessingRecovery(store.snapshot.bundle.data, store.snapshot.processing.stalled)
    )
      return;
    const bundleId = store.snapshot.bundle.data.id;
    const operation = begin("process");
    if (!operation) return;
    cancel("poll");
    publish({
      ...store.snapshot,
      processing: { ...store.snapshot.processing, pending: true },
      error: null,
    });
    try {
      const result = await processEvidence(
        auth.request,
        operation.scope.ledgerId,
        bundleId,
        operation.controller.signal,
      );
      if (
        !current("process", operation) ||
        store.snapshot.bundle.tag !== "ready" ||
        store.snapshot.bundle.data.id !== bundleId
      )
        return;
      publish({
        ...store.snapshot,
        ...loadedBundle({ ...store.snapshot.bundle.data, status: result.status }),
        processing: {
          pending: false,
          stalled: false,
          version: store.snapshot.processing.version + 1,
        },
      });
      await pollBundle(bundleId);
    } catch (error) {
      if (!current("process", operation) || reject(error, operation)) return;
      publish({
        ...store.snapshot,
        processing: { ...store.snapshot.processing, pending: false },
        error:
          error instanceof ApiFailure && error.status === 429
            ? "Too many receipts are being read right now. Try again later."
            : "Couldn’t start reading this receipt. Try again.",
      });
    } finally {
      operations.finish("process", operation);
    }
  }
  function deleteBundle() {
    return store.snapshot.bundle.tag === "ready"
      ? removeBundle(store.snapshot.bundle.data.id, false)
      : Promise.resolve(false);
  }
  /** Stop a receipt that is still uploading or being read, and remove it. */
  function cancelReceipt(bundleId: string) {
    return removeBundle(bundleId, true);
  }
  async function removeBundle(bundleId: string, cancelling: boolean) {
    if (
      store.snapshot.readOnly ||
      store.snapshot.deleting ||
      store.snapshot.retryAll.pending ||
      store.snapshot.processing.pending ||
      store.snapshot.reorder.pending ||
      store.snapshot.upload.tag === "pending"
    )
      return false;
    const operation = begin("delete");
    if (!operation) return false;
    const opened = () =>
      store.snapshot.bundle.tag === "ready" && store.snapshot.bundle.data.id === bundleId;
    if (opened()) cancel("poll");
    publish({ ...store.snapshot, deleting: bundleId, error: null });
    try {
      // Preparing photos takes seconds and cannot be interrupted: wait it out.
      for (let attempt = 1; ; attempt += 1) {
        try {
          await deleteEvidence(
            auth.request,
            operation.scope.ledgerId,
            bundleId,
            operation.controller.signal,
          );
          break;
        } catch (error) {
          if (!(error instanceof ApiFailure)) throw error;
          if (cancelling && error.status === 404) break;
          if (!cancelling || error.code !== "evidence_bundle_busy" || attempt >= CANCEL_ATTEMPTS)
            throw error;
          await pause(2000, operation.controller.signal);
          if (!current("delete", operation)) return false;
        }
      }
      if (!current("delete", operation)) return false;
      if (opened()) closeBundle();
      publish({ ...store.snapshot, deleting: null });
      await refresh();
      return true;
    } catch (error) {
      if (!current("delete", operation) || reject(error, operation)) return false;
      publish({
        ...store.snapshot,
        deleting: null,
        error:
          error instanceof ApiFailure && error.code === "evidence_bundle_busy"
            ? cancelling
              ? "This receipt is still being prepared. Try cancelling again in a moment."
              : "This receipt is being read. Delete it when reading finishes."
            : error instanceof ApiFailure && error.status === 404
              ? "This receipt was already deleted. Refresh the page."
              : cancelling
                ? "Couldn’t cancel this receipt. Try again."
                : "Couldn’t delete this receipt. Try again.",
      });
      return false;
    } finally {
      operations.finish("delete", operation);
    }
  }
  /** Stop sending files. The server may already have saved them, so look again. */
  function cancelUpload() {
    if (store.snapshot.upload.tag !== "pending") return;
    cancel("upload");
    publish({
      ...store.snapshot,
      upload: {
        tag: "uncertain",
        error: "Upload cancelled. If the receipt still appears below, cancel it there.",
      },
    });
    void refresh();
  }
  function closeBundle() {
    cancel("poll");
    cancel("bundle");
    cancel("reorder");
    cancel("process");
    clearImages(transactionId ? "archival" : undefined);
    publish({
      ...store.snapshot,
      bundle: { tag: "idle" },
      selected: null,
      more: false,
      error: null,
      reorder: closedEvidence.reorder,
      processing: closedEvidence.processing,
    });
  }
  function processingStalled(bundleId: string) {
    if (store.snapshot.bundle.tag !== "ready" || store.snapshot.bundle.data.id !== bundleId) return;
    cancel("poll");
    publish({ ...store.snapshot, processing: { ...store.snapshot.processing, stalled: true } });
  }
  function releaseImage(fileId: string, variant: EvidenceVariant) {
    const key = imageKey(fileId, variant);
    cancel(key);
    const image = store.snapshot.images[key];
    if (!image) return;
    if (image.tag === "ready") URL.revokeObjectURL(image.url);
    const images = { ...store.snapshot.images };
    delete images[key];
    publish({ ...store.snapshot, images });
  }
  function select(index: number | null) {
    const active = authorized();
    if (
      !active ||
      owner !== active ||
      store.snapshot.bundle.tag !== "ready" ||
      (index !== null &&
        (!Number.isSafeInteger(index) ||
          index < 0 ||
          index >= store.snapshot.bundle.data.files.length))
    )
      return;
    clearImages("archival");
    publish({ ...store.snapshot, selected: index });
  }
  async function moveFile(fileId: string, direction: -1 | 1) {
    if (
      store.snapshot.retryAll.pending ||
      store.snapshot.readOnly ||
      store.snapshot.reorder.pending ||
      store.snapshot.processing.pending ||
      store.snapshot.upload.tag === "pending" ||
      store.snapshot.more ||
      store.snapshot.bundle.tag !== "ready"
    )
      return;
    const previous = store.snapshot.bundle.data;
    if (!isReorderable(previous) || previous.next_file_order !== null) return;
    const index = previous.files.findIndex((file) => file.id === fileId);
    const target = index + direction;
    if (index < 0 || target < 0 || target >= previous.files.length) return;
    const operation = begin("reorder");
    if (!operation) return;
    const ids = previous.files.map((file) => file.id);
    [ids[index], ids[target]] = [ids[target], ids[index]];
    cancel("poll");
    publish({ ...store.snapshot, reorder: { pending: true, announcement: "" }, error: null });
    try {
      const bundle = await reorderEvidence(
        auth.request,
        operation.scope.ledgerId,
        previous.id,
        ids,
        operation.controller.signal,
      );
      if (!current("reorder", operation)) return;
      const selectedId =
        store.snapshot.selected === null ? null : previous.files[store.snapshot.selected].id;
      publish({
        ...store.snapshot,
        ...loadedBundle(bundle),
        selected:
          selectedId === null ? null : bundle.files.findIndex((file) => file.id === selectedId),
        reorder: {
          pending: false,
          announcement: `Moved to position ${target + 1} of ${bundle.files.length}`,
        },
      });
    } catch (error) {
      if (!current("reorder", operation) || reject(error, operation)) return;
      const stopped =
        error instanceof ApiFailure && error.code === "evidence_bundle_not_reorderable";
      publish({
        ...store.snapshot,
        reorder: { pending: false, announcement: "" },
        error: stopped
          ? "This receipt can’t be reordered anymore. Refresh the page."
          : "Couldn’t save the file order. Refresh before trying again.",
      });
    } finally {
      operations.finish("reorder", operation);
    }
  }
  async function upload(files: readonly File[]) {
    if (
      store.snapshot.retryAll.pending ||
      store.snapshot.readOnly ||
      store.snapshot.upload.tag === "pending" ||
      store.snapshot.reorder.pending ||
      store.snapshot.processing.pending
    )
      return;
    const error = uploadSelectionError(files);
    if (error) {
      publish({ ...store.snapshot, upload: { tag: "rejected", error } });
      return;
    }
    const operation = begin("upload");
    if (!operation) return;
    publish({ ...store.snapshot, upload: { tag: "pending" } });
    try {
      const result = await uploadEvidence(
        auth.request,
        operation.scope.ledgerId,
        files,
        operation.controller.signal,
      );
      if (!current("upload", operation)) return;
      publish({ ...store.snapshot, upload: { tag: "succeeded" } });
      await refresh();
      await openBundle(result.id);
      if (current("upload", operation)) return result.id;
    } catch (error) {
      if (!current("upload", operation) || reject(error, operation, true)) return;
      const definite =
        error instanceof ApiFailure &&
        error.status !== undefined &&
        error.status >= 400 &&
        error.status < 500;
      publish({
        ...store.snapshot,
        upload: {
          tag: definite ? "rejected" : "uncertain",
          error: definite
            ? evidenceUploadError(error)
            : "We couldn’t confirm the upload. Refresh before choosing these files again.",
        },
      });
    } finally {
      operations.finish("upload", operation);
    }
  }
  async function refreshAttachments(append = false) {
    if (!transactionId || store.snapshot.attachmentMore || store.snapshot.linkPending) return;
    const cursor =
      append && store.snapshot.attachments.tag === "ready"
        ? store.snapshot.attachments.data.next_cursor
        : undefined;
    if (append && !cursor) return;
    const operation = begin("attachments");
    if (!operation) return;
    const previous =
      append && store.snapshot.attachments.tag === "ready"
        ? store.snapshot.attachments.data.items
        : [];
    publish({
      ...store.snapshot,
      attachments: append ? store.snapshot.attachments : { tag: "loading" },
      attachmentMore: append,
      error: null,
    });
    try {
      const page = await listTransactionEvidence(
        auth.request,
        operation.scope.ledgerId,
        transactionId,
        operation.controller.signal,
        { cursor: cursor ?? undefined },
      );
      if (!current("attachments", operation)) return;
      const incoming = new Set(page.items.map((row) => row.id));
      const tail = previous.filter((row) => addedLinks.has(row.id) && !incoming.has(row.id));
      const items = [
        ...previous.filter((row) => !addedLinks.has(row.id) && !incoming.has(row.id)),
        ...page.items,
        ...tail,
      ];
      for (const id of incoming) addedLinks.delete(id);
      publish({
        ...store.snapshot,
        attachments: { tag: "ready", data: { ...page, items } },
        attachmentMore: false,
      });
    } catch (error) {
      if (!current("attachments", operation) || reject(error, operation)) return;
      publish({
        ...store.snapshot,
        attachmentMore: false,
        ...(append
          ? { error: "Couldn’t load more attached receipts." }
          : {
              attachments: {
                tag: "failed",
                error: "Couldn’t load attached receipts.",
              } as const,
            }),
      });
    } finally {
      operations.finish("attachments", operation);
    }
  }
  async function changeLink(bundle: EvidenceSummary, attach: boolean): Promise<boolean> {
    if (
      !transactionId ||
      store.snapshot.readOnly ||
      store.snapshot.linkPending ||
      store.snapshot.attachments.tag !== "ready"
    )
      return false;
    const operation = begin("link");
    if (!operation) return false;
    cancel("attachments");
    cancel("list");
    publish({
      ...store.snapshot,
      linkPending: true,
      attachmentMore: false,
      more: false,
      error: null,
    });
    try {
      const change = attach ? attachTransactionEvidence : detachTransactionEvidence;
      await change(
        auth.request,
        operation.scope.ledgerId,
        transactionId,
        bundle.id,
        operation.controller.signal,
      );
      if (!current("link", operation)) return false;
      const prior =
        store.snapshot.attachments.tag === "ready"
          ? store.snapshot.attachments.data
          : { items: [], next_cursor: null };
      let items = prior.items;
      if (attach && !items.some((row) => row.id === bundle.id)) {
        items = [...items, bundle];
        addedLinks.add(bundle.id);
      }
      if (!attach) {
        items = items.filter((row) => row.id !== bundle.id);
        addedLinks.delete(bundle.id);
      }
      publish({
        ...store.snapshot,
        linkPending: false,
        attachments: { tag: "ready", data: { ...prior, items } },
        attachedIds: attach
          ? [...new Set([...store.snapshot.attachedIds, bundle.id])]
          : store.snapshot.attachedIds.filter((id) => id !== bundle.id),
      });
      if (!attach && prior.next_cursor === bundle.id) await refreshAttachments();
      return true;
    } catch (error) {
      if (!current("link", operation) || reject(error, operation)) return false;
      const voided = error instanceof ApiFailure && error.code === "transaction_voided";
      publish({
        ...store.snapshot,
        linkPending: false,
        error: voided
          ? "A voided transaction can’t be changed."
          : "Couldn’t save the link. Refresh attached receipts before trying again.",
      });
      return false;
    } finally {
      operations.finish("link", operation);
    }
  }
  function attachBundle(bundle: EvidenceSummary) {
    return changeLink(bundle, true);
  }
  function detachBundle(bundle: EvidenceSummary) {
    return changeLink(bundle, false);
  }
  function reconcile() {
    const active = authorized();
    if (!active) {
      purge();
      return;
    }
    if (active === owner) return;
    purge();
    owner = active;
    publish({
      ...closedEvidence,
      tag: "ready",
      filter,
      readOnly: active.ledger.role === "viewer",
      timezone: active.ledger.timezone,
    });
    if (transactionId) void refreshAttachments();
    else void refresh();
  }
  return {
    getSnapshot: store.getSnapshot,
    subscribe: store.subscribe,
    connect: () => {
      connected = true;
      const off = scope.subscribe(reconcile);
      reconcile();
      return () => {
        connected = false;
        off();
        purge();
      };
    },
    setNavigation: (path: string) => {
      if (path !== navigation) {
        navigation = path;
        reconcile();
      }
    },
    refreshAttachments,
    attachBundle,
    detachBundle,
    pollBundle,
    stopPolling: () => cancel("poll"),
    refresh,
    refreshCounts,
    retryAllFailed,
    setFilter: (value: EvidenceStateFilter) => {
      if (transactionId || value === filter) return;
      filter = value;
      cancel("list");
      publish({ ...store.snapshot, filter, more: false });
      void refresh();
    },
    openBundle,
    loadImage,
    releaseImage,
    select,
    upload,
    moveFile,
    retryProcessing,
    processingStalled,
    closeBundle,
    deleteBundle,
    cancelReceipt,
    cancelUpload,
  };
}
