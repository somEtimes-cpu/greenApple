import type { useAuth } from "../../app/auth-provider";
import { ApiFailure } from "../../lib/api";
import type { WorkspaceScope, WorkspaceScopeSource } from "../transactions/workspace";
import { evidenceUploadError, getEvidenceBundle, getEvidenceImage, listEvidence, reorderEvidence, uploadEvidence, uploadSelectionError } from "./api";
import { isReorderable } from "./contracts";
import type { EvidenceBundle, EvidenceFile, EvidenceList, EvidenceVariant } from "./contracts";

type Resource<T> = { tag: "idle" | "loading" } | { tag: "ready"; data: T } | { tag: "failed"; error: string };
type ImageState = { tag: "loading" | "failed" } | { tag: "ready"; url: string };
export type EvidenceState = {
  tag: "closed" | "ready"; readOnly: boolean; timezone: string; list: Resource<EvidenceList>; bundle: Resource<EvidenceBundle>;
  images: Record<string, ImageState>; selected: number | null; more: boolean;
  upload: { tag: "idle" | "pending" | "succeeded" | "rejected" | "uncertain"; error?: string }; error: string | null;
  reorder: { pending: boolean; announcement: string };
};
export const closedEvidence: EvidenceState = { tag: "closed", readOnly: true, timezone: "UTC", list: { tag: "idle" }, bundle: { tag: "idle" }, images: {}, selected: null, more: false, upload: { tag: "idle" }, error: null, reorder: { pending: false, announcement: "" } };
type ReadyScope = Extract<WorkspaceScope, { tag: "ready" }>;
export function imageKey(fileId: string, variant: EvidenceVariant) { return `${fileId}/${variant}`; }

export function createEvidenceController(auth: Pick<ReturnType<typeof useAuth>, "getSnapshot" | "request">, scope: WorkspaceScopeSource) {
  let state = closedEvidence;
  let connected = false;
  let navigation = "";
  let owner: ReadyScope | null = null;
  const listeners = new Set<() => void>();
  const operations = new Map<string, { scope: ReadyScope; controller: AbortController }>();
  function publish(next: EvidenceState) { state = next; for (const listener of listeners) listener(); }
  function authorized() {
    const active = scope.getSnapshot(); const identity = auth.getSnapshot();
    return connected && navigation === "/evidence" && active.tag === "ready" && identity.tag === "authenticated" &&
      identity.me.user.id === active.userId && identity.me.ledgers.some((ledger) => ledger.id === active.ledgerId) ? active : null;
  }
  function cancel(key: string) { operations.get(key)?.controller.abort(); operations.delete(key); }
  function clearImages(variant?: EvidenceVariant) {
    const images = { ...state.images };
    for (const [key, image] of Object.entries(images)) {
      if (variant && !key.endsWith(`/${variant}`)) continue;
      cancel(key);
      if (image.tag === "ready") URL.revokeObjectURL(image.url);
      delete images[key];
    }
    state = { ...state, images };
  }
  function purge() {
    for (const operation of operations.values()) operation.controller.abort();
    operations.clear(); clearImages(); owner = null; publish(closedEvidence);
  }
  function begin(key: string) {
    const active = authorized();
    if (!active || active !== owner) return null;
    cancel(key); const operation = { scope: active, controller: new AbortController() }; operations.set(key, operation);
    return operation;
  }
  type Operation = NonNullable<ReturnType<typeof begin>>;
  function current(key: string, operation: Operation) {
    return authorized() === operation.scope && owner === operation.scope && operations.get(key) === operation && !operation.controller.signal.aborted;
  }
  function reject(error: unknown, operation: Operation, collection = false) {
    if (!(error instanceof ApiFailure)) return false;
    const reason = error.kind === "unauthenticated" || error.status === 401 ? "authentication" : error.status === 403 ? "permission" : collection && error.status === 404 ? "missing" : null;
    if (!reason) return false;
    scope.reject(operation.scope, reason); purge(); return true;
  }
  async function refresh(append = false) {
    if (state.more || state.upload.tag === "pending" || state.reorder.pending) return;
    const cursor = append && state.list.tag === "ready" ? state.list.data.next_cursor : undefined;
    if (append && !cursor) return;
    const operation = begin("list"); if (!operation) return;
    const previous = append && state.list.tag === "ready" ? state.list.data.items : [];
    if (!append) { cancel("bundle"); clearImages(); }
    publish({ ...state, list: append ? state.list : { tag: "loading" }, bundle: { tag: "idle" }, selected: null, more: append, error: null });
    try {
      const result = await listEvidence(auth.request, operation.scope.ledgerId, operation.controller.signal, cursor ?? undefined);
      if (!current("list", operation)) return;
      const incoming = new Set(result.items.map((item) => item.id));
      publish({ ...state, list: { tag: "ready", data: { ...result, items: [...previous.filter((item) => !incoming.has(item.id)), ...result.items] } }, more: false });
    } catch (error) {
      if (!current("list", operation) || reject(error, operation, true)) return;
      publish({ ...state, more: false, ...(append ? { error: "More evidence could not be loaded." } : { list: { tag: "failed", error: "Evidence could not be loaded." } as const }) });
    } finally { if (operations.get("list") === operation) operations.delete("list"); }
  }
  async function openBundle(bundleId: string, append = false) {
    if (state.reorder.pending) return;
    const previous = append && state.bundle.tag === "ready" ? state.bundle.data : null;
    if (append && (previous?.id !== bundleId || previous.next_file_order === null || state.more)) return;
    const operation = begin("bundle"); if (!operation) return;
    if (!append) { cancel("list"); clearImages(); }
    publish({ ...state, bundle: previous ? state.bundle : { tag: "loading" }, selected: null, more: append, error: null, reorder: closedEvidence.reorder });
    try {
      const bundle = await getEvidenceBundle(auth.request, operation.scope.ledgerId, bundleId, operation.controller.signal, previous?.next_file_order ?? -1);
      if (!current("bundle", operation)) return;
      if (previous && bundle.files.some((file) => previous.files.some((prior) => prior.id === file.id))) throw new ApiFailure("contract");
      publish({ ...state, bundle: { tag: "ready", data: { ...bundle, files: [...(previous?.files ?? []), ...bundle.files] } }, more: false });
    } catch (error) {
      if (!current("bundle", operation) || reject(error, operation)) return;
      publish({ ...state, more: false, ...(previous ? { error: "More files could not be loaded." } : { bundle: { tag: "failed", error: "This evidence bundle could not be loaded." } as const }) });
    } finally { if (operations.get("bundle") === operation) operations.delete("bundle"); }
  }
  async function loadImage(file: EvidenceFile, variant: EvidenceVariant) {
    const key = imageKey(file.id, variant);
    if (file.state !== "processed" || state.images[key]) return;
    const operation = begin(key); if (!operation) return;
    publish({ ...state, images: { ...state.images, [key]: { tag: "loading" } } });
    try {
      const blob = await getEvidenceImage(auth.request, operation.scope.ledgerId, file.id, variant, operation.controller.signal);
      if (!current(key, operation)) return;
      const url = URL.createObjectURL(blob);
      publish({ ...state, images: { ...state.images, [key]: { tag: "ready", url } } });
    } catch (error) {
      if (!current(key, operation) || reject(error, operation)) return;
      publish({ ...state, images: { ...state.images, [key]: { tag: "failed" } } });
    } finally { if (operations.get(key) === operation) operations.delete(key); }
  }
  function releaseImage(fileId: string, variant: EvidenceVariant) {
    const key = imageKey(fileId, variant); cancel(key);
    const image = state.images[key];
    if (!image) return;
    if (image.tag === "ready") URL.revokeObjectURL(image.url);
    const images = { ...state.images }; delete images[key]; publish({ ...state, images });
  }
  function select(index: number | null) {
    if (!authorized() || owner !== authorized() || state.bundle.tag !== "ready" ||
      (index !== null && (!Number.isSafeInteger(index) || index < 0 || index >= state.bundle.data.files.length))) return;
    clearImages("archival"); publish({ ...state, selected: index });
  }
  async function moveFile(fileId: string, direction: -1 | 1) {
    if (state.readOnly || state.reorder.pending || state.upload.tag === "pending" || state.more || state.bundle.tag !== "ready") return;
    const previous = state.bundle.data;
    if (!isReorderable(previous) || previous.next_file_order !== null) return;
    const index = previous.files.findIndex((file) => file.id === fileId);
    const target = index + direction;
    if (index < 0 || target < 0 || target >= previous.files.length) return;
    const operation = begin("reorder"); if (!operation) return;
    const ids = previous.files.map((file) => file.id);
    [ids[index], ids[target]] = [ids[target], ids[index]];
    publish({ ...state, reorder: { pending: true, announcement: "" }, error: null });
    try {
      const bundle = await reorderEvidence(auth.request, operation.scope.ledgerId, previous.id, ids, operation.controller.signal);
      if (!current("reorder", operation)) return;
      const selectedId = state.selected === null ? null : previous.files[state.selected].id;
      publish({ ...state, bundle: { tag: "ready", data: bundle }, selected: selectedId === null ? null : bundle.files.findIndex((file) => file.id === selectedId),
        reorder: { pending: false, announcement: `Moved to position ${target + 1} of ${bundle.files.length}` } });
    } catch (error) {
      if (!current("reorder", operation) || reject(error, operation)) return;
      const stopped = error instanceof ApiFailure && error.code === "evidence_bundle_not_reorderable";
      publish({ ...state, reorder: { pending: false, announcement: "" }, error: stopped ? "This bundle can no longer be reordered. Refresh evidence." : "The file order could not be saved. Refresh evidence before trying again." });
    } finally { if (operations.get("reorder") === operation) operations.delete("reorder"); }
  }
  async function upload(files: readonly File[]) {
    if (state.readOnly || state.upload.tag === "pending" || state.reorder.pending) return;
    const error = uploadSelectionError(files);
    if (error) { publish({ ...state, upload: { tag: "rejected", error } }); return; }
    const operation = begin("upload"); if (!operation) return;
    publish({ ...state, upload: { tag: "pending" } });
    try {
      const result = await uploadEvidence(auth.request, operation.scope.ledgerId, files, operation.controller.signal);
      if (!current("upload", operation)) return;
      publish({ ...state, upload: { tag: "succeeded" } });
      await refresh(); await openBundle(result.id);
    } catch (error) {
      if (!current("upload", operation) || reject(error, operation, true)) return;
      const definite = error instanceof ApiFailure && error.status !== undefined && error.status >= 400 && error.status < 500;
      publish({ ...state, upload: { tag: definite ? "rejected" : "uncertain", error: definite ? evidenceUploadError(error) : "Upload outcome is unknown. Refresh evidence before selecting these files again." } });
    } finally { if (operations.get("upload") === operation) operations.delete("upload"); }
  }
  function reconcile() {
    const active = authorized();
    if (!active) { purge(); return; }
    if (active === owner) return;
    purge(); owner = active;
    publish({ ...closedEvidence, tag: "ready", readOnly: active.ledger.role === "viewer", timezone: active.ledger.timezone });
    void refresh();
  }
  return {
    getSnapshot: () => state,
    subscribe: (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    connect: () => { connected = true; const off = scope.subscribe(reconcile); reconcile(); return () => { connected = false; off(); purge(); }; },
    setNavigation: (path: string) => { if (path !== navigation) { navigation = path; reconcile(); } },
    refresh, openBundle, loadImage, releaseImage, select, upload, moveFile,
    closeBundle: () => { cancel("bundle"); cancel("reorder"); clearImages(); publish({ ...state, bundle: { tag: "idle" }, selected: null, more: false, error: null, reorder: closedEvidence.reorder }); },
  };
}
