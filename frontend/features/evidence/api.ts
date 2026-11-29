import { z } from "zod";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import { UUIDSchema } from "../transactions/contracts";
import {
  EvidenceBundleSchema,
  EvidenceCountsSchema,
  EvidenceImageSchema,
  EvidenceItemsSchema,
  EvidenceListSchema,
  EvidenceProcessingSchema,
  EvidenceReorderSchema,
  EvidenceReviewCountSchema,
  EvidenceUploadSchema,
  EvidenceStateFilterSchema,
  type EvidenceStateFilter,
  type EvidenceVariant,
} from "./contracts";

export type EvidenceRequest = <T>(options: ApiRequest<T>) => Promise<T>;

export function getEvidenceCounts(request: EvidenceRequest, ledgerId: string, signal: AbortSignal) {
  return request({
    path: `${root(ledgerId)}/bundles/counts`,
    schema: EvidenceCountsSchema,
    signal,
    cache: "no-store",
  });
}

export function getEvidenceReviewCount(
  request: EvidenceRequest,
  ledgerId: string,
  signal: AbortSignal,
) {
  return request({
    path: `${root(ledgerId)}/review-count`,
    schema: EvidenceReviewCountSchema,
    signal,
    cache: "no-store",
  });
}

function root(ledgerId: string) {
  if (!UUIDSchema.safeParse(ledgerId).success) throw new ApiFailure("contract");
  return `/api/v1/ledgers/${ledgerId}/evidence`;
}
function id(value: string) {
  if (!UUIDSchema.safeParse(value).success) throw new ApiFailure("contract");
  return value;
}
export function listEvidence(
  request: EvidenceRequest,
  ledgerId: string,
  signal: AbortSignal,
  cursor?: string,
  state: EvidenceStateFilter = "all",
) {
  if (!EvidenceStateFilterSchema.safeParse(state).success) throw new ApiFailure("contract");
  return request({
    path: `${root(ledgerId)}/bundles?limit=20${cursor ? `&cursor=${id(cursor)}` : ""}${state === "all" ? "" : `&state=${state}`}`,
    schema: EvidenceListSchema,
    signal,
    cache: "no-store",
  });
}
export function getEvidenceItems(
  request: EvidenceRequest,
  ledgerId: string,
  bundleId: string,
  signal: AbortSignal,
) {
  return request({
    path: `${root(ledgerId)}/bundles/${id(bundleId)}/items`,
    schema: EvidenceItemsSchema,
    signal,
    cache: "no-store",
  });
}
export async function getEvidenceBundle(
  request: EvidenceRequest,
  ledgerId: string,
  bundleId: string,
  signal: AbortSignal,
  after = -1,
) {
  if (!Number.isSafeInteger(after) || after < -1 || after > 2_147_483_647)
    throw new ApiFailure("contract");
  const bundle = await request({
    path: `${root(ledgerId)}/bundles/${id(bundleId)}?after_file_order=${after}`,
    schema: EvidenceBundleSchema,
    signal,
    cache: "no-store",
  });
  if (bundle.id !== bundleId || bundle.files.some((file) => file.file_order <= after))
    throw new ApiFailure("contract");
  return bundle;
}
export function getEvidenceImage(
  request: EvidenceRequest,
  ledgerId: string,
  fileId: string,
  variant: EvidenceVariant,
  signal: AbortSignal,
) {
  if (variant !== "thumbnail" && variant !== "archival") throw new ApiFailure("contract");
  return request({
    path: `${root(ledgerId)}/files/${id(fileId)}/download?variant=${variant}`,
    responseType: "image",
    schema: EvidenceImageSchema,
    signal,
    cache: "no-store",
  });
}
export async function processEvidence(
  request: EvidenceRequest,
  ledgerId: string,
  bundleId: string,
  signal: AbortSignal,
) {
  const result = await request({
    path: `${root(ledgerId)}/bundles/${id(bundleId)}/process`,
    method: "POST",
    schema: EvidenceProcessingSchema,
    signal,
    cache: "no-store",
  });
  if (result.id !== bundleId) throw new ApiFailure("contract");
  return result;
}
/** Deletes the receipt, its files and what was read; saved transactions stay. */
export async function deleteEvidence(
  request: EvidenceRequest,
  ledgerId: string,
  bundleId: string,
  signal: AbortSignal,
) {
  await request({
    path: `${root(ledgerId)}/bundles/${id(bundleId)}`,
    method: "DELETE",
    schema: z.undefined(),
    signal,
    cache: "no-store",
  });
}
export async function reorderEvidence(
  request: EvidenceRequest,
  ledgerId: string,
  bundleId: string,
  fileIds: string[],
  signal: AbortSignal,
) {
  const body = EvidenceReorderSchema.safeParse({ file_ids: fileIds });
  if (!body.success) throw new ApiFailure("contract");
  const bundle = await request({
    path: `${root(ledgerId)}/bundles/${id(bundleId)}/order`,
    method: "PUT",
    json: body.data,
    schema: EvidenceBundleSchema,
    signal,
    cache: "no-store",
  });
  if (bundle.id !== bundleId) throw new ApiFailure("contract");
  let next = bundle.next_file_order;
  while (next !== null) {
    if (bundle.files.length >= fileIds.length) throw new ApiFailure("contract");
    const page = await getEvidenceBundle(request, ledgerId, bundleId, signal, next);
    if (page.files.length === 0) throw new ApiFailure("contract");
    bundle.files.push(...page.files);
    next = page.next_file_order;
  }
  bundle.next_file_order = null;
  if (
    bundle.files.length !== fileIds.length ||
    bundle.files.some((file, index) => file.id !== fileIds[index] || file.file_order !== index)
  )
    throw new ApiFailure("contract");
  return bundle;
}
export function uploadEvidence(
  request: EvidenceRequest,
  ledgerId: string,
  files: readonly File[],
  signal: AbortSignal,
) {
  const multipart = new FormData();
  for (const file of files) multipart.append("files", file);
  return request({
    path: `${root(ledgerId)}/bundles`,
    method: "POST",
    multipart,
    schema: EvidenceUploadSchema,
    signal,
    cache: "no-store",
  });
}
export function uploadSelectionError(files: readonly File[]): string | null {
  if (files.length === 0) return "Choose at least one file.";
  if (files.length > 20) return "Choose up to 20 files at a time.";
  if (
    files.some(
      (file) => !["image/jpeg", "image/png", "image/webp", "application/pdf"].includes(file.type),
    )
  )
    return "Choose JPEG, PNG, WEBP or PDF files.";
  if (files.some((file) => file.size === 0)) return "Choose files that are not empty.";
  if (files.some((file) => file.size > 20 * 1024 * 1024))
    return "Each file must be 20 MiB or smaller.";
  if (files.reduce((total, file) => total + file.size, 0) > 100 * 1024 * 1024)
    return "Choose up to 100 MiB at a time.";
  return null;
}
export function evidenceUploadError(error: unknown): string {
  const messages: Record<string, string> = {
    rate_limited:
      "Upload limit reached. Your files have not been uploaded. Please try again later.",
    evidence_file_count_exceeded: "Choose fewer files.",
    evidence_file_too_large: "A file exceeds the upload limit.",
    evidence_bundle_too_large: "The selected files exceed the upload limit.",
    request_body_too_large: "The selected files exceed the upload limit.",
    unsupported_media_type: "Choose JPEG, PNG, WEBP or PDF files.",
    unsupported_evidence_type: "Choose JPEG, PNG, WEBP or PDF files.",
    invalid_evidence_file: "A file could not be read. Choose another copy.",
    duplicate_evidence_file: "The same file was selected more than once.",
    validation_error: "The files could not be accepted. Check your selection.",
  };
  return error instanceof ApiFailure && error.code && messages[error.code]
    ? messages[error.code]
    : "The upload could not be accepted.";
}
